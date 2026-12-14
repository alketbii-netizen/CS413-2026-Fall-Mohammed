"""Area 3: cookie flags, rotation, idle/absolute expiry, logout, password-change revocation, restart."""
from server.auth.sessions import ABSOLUTE_SECONDS, IDLE_SECONDS, digest
from tests.helpers import API, ORIGIN, PASSWORD, Base


class TestSessions(Base):
    def test_cookie_flags(self):
        c = self.app.test_client()
        self.register(c, "alice")
        r = self.login(c, "alice")
        sc = [h for h in r.headers.getlist("Set-Cookie") if h.startswith("studio_session=")][0]
        for flag in ("HttpOnly", "SameSite=Lax", "Path=/"):
            self.assertIn(flag, sc)
        self.assertNotIn("Domain", sc)
        self.assertNotIn("Secure", sc)             # loopback HTTP only (documented)
        sid = sc.split(";")[0].split("=", 1)[1]
        self.assertGreaterEqual(len(sid), 43)      # 32 random bytes, base64url
        self.assertNotIn(sid, r.get_data(as_text=True))
        # only a verifier is stored
        rows = self.app.config["DB"].query("SELECT id_hash FROM sessions")
        self.assertEqual([r_[0] for r_ in rows], [digest(sid)])

    def test_https_origin_uses_host_prefix_and_secure(self):
        from server.app import cookie_config
        cfg = cookie_config("https://studio.example.edu")
        self.assertEqual((cfg["session"], cfg["secure"]), ("__Host-studio_session", True))
        with self.assertRaises(RuntimeError):
            cookie_config("http://studio.example.edu")       # never plain HTTP off loopback

    def test_rotation_on_login(self):
        c = self.app.test_client()
        self.register(c, "alice")
        self.login(c, "alice")
        first = self.session_cookie(c)
        self.login(c, "alice")
        second = self.session_cookie(c)
        self.assertNotEqual(first, second)
        stale = self.app.test_client()
        stale.set_cookie("studio_session", first)
        self.assertEqual(stale.get(API + "/auth/me").status_code, 401)   # old one revoked
        self.assertEqual(c.get(API + "/auth/me").status_code, 200)

    def test_idle_and_absolute_expiry(self):
        c, _ = self.signed_in("alice")
        self.clock.t += IDLE_SECONDS - 5
        self.assertEqual(c.get(API + "/auth/me").status_code, 200)   # activity refreshes idle timer
        self.clock.t += IDLE_SECONDS + 1
        self.assertEqual(c.get(API + "/auth/me").status_code, 401)
        c2, _ = self.signed_in("bob")
        for _ in range(int(ABSOLUTE_SECONDS // (IDLE_SECONDS - 60)) + 1):
            self.clock.t += IDLE_SECONDS - 60
            last = c2.get(API + "/auth/me").status_code
        self.assertEqual(last, 401)                                     # absolute cap

    def test_logout_revokes(self):
        c, tok = self.signed_in("alice")
        sid = self.session_cookie(c)
        r = c.post(API + "/auth/logout", headers={"Origin": ORIGIN, "X-CSRF-Token": tok})
        self.assertEqual(r.status_code, 200)
        replay = self.app.test_client()
        replay.set_cookie("studio_session", sid)
        self.assertEqual(replay.get(API + "/auth/me").status_code, 401)

    def test_password_change_revokes_others_rotates_current(self):
        a, tok = self.signed_in("alice")
        other = self.app.test_client()
        self.login(other, "alice")
        before = self.session_cookie(a)
        r = a.put(API + "/auth/password", json={"current_password": PASSWORD,
                                               "new_password": "another long passphrase 9"},
                  headers={"Origin": ORIGIN, "X-CSRF-Token": tok})
        self.assertEqual(r.status_code, 200)
        self.assertNotEqual(self.session_cookie(a), before)
        self.assertEqual(a.get(API + "/auth/me").status_code, 200)
        self.assertEqual(other.get(API + "/auth/me").status_code, 401)
        # the old CSRF token is rejected; the new one works
        old = a.post(API + "/programs", json={"name": "p", "source": "1"},
                     headers={"Origin": ORIGIN, "X-CSRF-Token": tok})
        self.assertEqual(old.status_code, 403)
        new = a.post(API + "/programs", json={"name": "p", "source": "1"},
                     headers={"Origin": ORIGIN, "X-CSRF-Token": r.get_json()["csrf_token"]})
        self.assertEqual(new.status_code, 201)

    def test_sessions_survive_restart(self):
        c, _ = self.signed_in("alice")
        sid = self.session_cookie(c)
        self.app.config["DB"].close()
        self.app = self.make_app()                     # documented: durable sessions
        c2 = self.app.test_client()
        c2.set_cookie("studio_session", sid)
        self.assertEqual(c2.get(API + "/auth/me").get_json()["user"]["username"], "alice")
