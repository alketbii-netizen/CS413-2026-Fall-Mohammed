"""Area 4: missing/malformed/expired/revoked sessions -> JSON 401; no secret disclosure."""
import io
import logging

from server.auth.sessions import IDLE_SECONDS
from tests.helpers import API, ORIGIN, PASSWORD, ApiCase


class TestRejection(ApiCase):
    def assert401(self, client):
        r = client.get(API + "/programs")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.mimetype, "application/json")
        self.assertEqual(r.get_json()["error"]["code"], "authentication_required")
        self.assertNotIn("Location", r.headers)          # never redirected to HTML

    def test_missing_malformed_expired_revoked(self):
        self.assert401(self.app.test_client())
        for bad in ("x", "A" * 43, "A" * 500, "' OR 1=1 --"):
            c = self.app.test_client()
            c.set_cookie("studio_session", bad)
            self.assert401(c)
        c, tok = self.signed_in("bob")
        self.clock.t += IDLE_SECONDS + 1
        self.assert401(c)
        c, tok = self.signed_in("carl")
        c.post(API + "/auth/logout", headers={"Origin": ORIGIN, "X-CSRF-Token": tok})
        self.assert401(c)

    def test_no_secret_disclosure_in_responses_or_logs(self):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        root = logging.getLogger()
        root.addHandler(handler)
        old_level = root.level
        root.setLevel(logging.DEBUG)
        try:
            c, tok = self.signed_in("dora")
            sid = self.session_cookie(c)
            bodies = []
            for r in (c.get(API + "/auth/me"), c.get(API + "/auth/csrf"),
                      self.login(self.app.test_client(), "dora", "wrong passphrase here"),
                      c.get(API + "/programs"), c.get(API + "/health")):
                bodies.append(r.get_data(as_text=True))
            me = c.get(API + "/auth/me").get_json()
            self.assertEqual(set(me["user"]), {"id", "username"})
        finally:
            root.removeHandler(handler)
            root.setLevel(old_level)
        verifier = self.app.config["DB"].query("SELECT password_hash FROM users WHERE username='dora'")[0][0]
        logs = stream.getvalue()
        for secret in (PASSWORD, sid, tok, verifier, "$argon2"):
            for text in bodies + [logs]:
                self.assertNotIn(secret, text)
