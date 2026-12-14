"""Area 2: login success, generic failures, fail-closed verifiers, rehash upgrade."""
from argon2 import PasswordHasher

from tests.helpers import PASSWORD, Base


class TestLogin(Base):
    def test_success_returns_public_info_and_csrf(self):
        c = self.app.test_client()
        self.register(c, "alice")
        r = self.login(c, "alice")
        body = r.get_json()
        self.assertEqual(set(body), {"user", "csrf_token"})
        self.assertEqual(set(body["user"]), {"id", "username"})

    def test_wrong_password_and_unknown_user_identical(self):
        c = self.app.test_client()
        self.register(c, "alice")
        a = self.login(c, "alice", "not the right passphrase")
        b = self.login(c, "nobody_here", "not the right passphrase")
        self.assertEqual((a.status_code, a.get_json()), (b.status_code, b.get_json()))
        self.assertEqual(a.status_code, 401)
        self.assertEqual(a.get_json()["error"]["code"], "invalid_credentials")
        self.assertIsNone(c.get_cookie("studio_session"))

    def test_malformed_verifier_fails_closed(self):
        c = self.app.test_client()
        self.register(c, "alice")
        db = self.app.config["DB"]
        # TEST-ONLY direct corruption of the stored verifier
        for bad in ("$argon2id$garbage", "plaintext-password", "$2b$12$abcdefghijklmnopqrstuv", ""):
            with db.transaction() as conn:
                conn.execute("UPDATE users SET password_hash = ?", (bad,))
            r = self.login(c, "alice")
            self.assertEqual(r.status_code, 401, bad)
            self.assertEqual(r.get_json()["error"]["code"], "invalid_credentials")

    def test_rehash_upgrade_after_login(self):
        c = self.app.test_client()
        self.register(c, "alice")
        db = self.app.config["DB"]
        weak = PasswordHasher(time_cost=1, memory_cost=512, parallelism=1).hash(PASSWORD)
        with db.transaction() as conn:
            conn.execute("UPDATE users SET password_hash = ?", (weak,))
        self.assertEqual(self.login(c, "alice").status_code, 200)
        stored = db.query("SELECT password_hash FROM users")[0][0]
        self.assertNotEqual(stored, weak)
        self.assertTrue(stored.startswith("$argon2id$"))
        self.assertIn("m=1024", stored)      # test-only fast parameters now in force
        self.assertEqual(self.login(c, "alice").status_code, 200)
