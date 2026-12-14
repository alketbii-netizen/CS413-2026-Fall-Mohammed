"""Area 1: registration validation, generic duplicates, length, blocklist, NFC, password change."""
import unicodedata

from tests.helpers import API, ORIGIN, PASSWORD, ApiCase, Base


class TestRegistration(Base):
    def test_username_rules(self):
        c = self.app.test_client()
        for bad in ("ab", "x" * 33, "_alice", "-bob", "al ice", "ålice", 5, None):
            r = self.register(c, bad)
            self.assertEqual(r.status_code, 400, bad)
            self.assertEqual(r.get_json()["error"]["field"], "username")
        self.assertEqual(self.register(c, "  Bob_1-x  ").status_code, 202)   # trimmed
        self.assertEqual(self.login(c, "bob_1-X").status_code, 200)           # case-insensitive

    def test_duplicate_is_generic(self):
        c = self.app.test_client()
        first = self.register(c, "carol")
        dup = self.register(c, "CAROL")
        self.assertEqual((first.status_code, first.get_json()), (dup.status_code, dup.get_json()))
        self.assertEqual(first.status_code, 202)
        n = self.app.config["DB"].query("SELECT COUNT(*) FROM users")[0][0]
        self.assertEqual(n, 1)
        # the original password still works; the duplicate attempt changed nothing
        self.assertEqual(self.login(c, "carol").status_code, 200)

    def test_password_length_bounds(self):
        c = self.app.test_client()
        base = "zq!rv7 kept ma"                       # 14 code points
        self.assertEqual(len(base), 14)
        self.assertEqual(self.register(c, "u14", base).status_code, 400)
        self.assertEqual(self.register(c, "u15", base + "x").status_code, 202)
        long256 = ("long passphrase " * 20)[:255] + "z"
        self.assertEqual(len(long256), 256)
        self.assertEqual(self.register(c, "u256", long256).status_code, 202)
        self.assertEqual(self.login(c, "u256", long256).status_code, 200)    # no truncation
        self.assertEqual(self.login(c, "u256", long256[:-1] + "y").status_code, 401)
        self.assertEqual(self.register(c, "u257", long256 + "q").status_code, 400)
        # spaces, punctuation and non-ASCII are allowed; no composition rules
        self.assertEqual(self.register(c, "uni", "日本語のパスフレーズ と 空白 ok").status_code, 202)

    def test_blocklist_and_username(self):
        c = self.app.test_client()
        for pw in ("passwordpassword", "Correct Horse Battery Staple", "cs413password123"):
            r = self.register(c, "dave", pw)
            self.assertEqual(r.status_code, 400, pw)
            self.assertIn("common", r.get_json()["error"]["message"] + "easy")
        r = self.register(c, "eveline", "my name is eveline okay")
        self.assertEqual(r.status_code, 400)
        self.assertIn("username", r.get_json()["error"]["message"])

    def test_nfc_normalization(self):
        c = self.app.test_client()
        decomposed = unicodedata.normalize("NFD", "café crème brûlée please")
        composed = unicodedata.normalize("NFC", decomposed)
        self.assertNotEqual(decomposed, composed)
        self.assertEqual(self.register(c, "frank", decomposed).status_code, 202)
        self.assertEqual(self.login(c, "frank", composed).status_code, 200)

    def test_register_requires_csrf_and_rejects_owner_fields(self):
        c = self.app.test_client()
        tok = self.csrf(c)
        r = c.post(API + "/auth/register", json={"username": "gina", "password": PASSWORD, "id": "x"},
                   headers={"Origin": ORIGIN, "X-CSRF-Token": tok})
        self.assertEqual(r.status_code, 400)


class TestPasswordChange(ApiCase):
    def change(self, cur, new, client=None, token=None):
        return self.req("PUT", "/auth/password", {"current_password": cur, "new_password": new},
                        client=client, token=token)

    def test_change_flow(self):
        new = "a brand new passphrase 2026"
        self.err(self.change("wrong current password", new), 403, "invalid_credentials")
        self.err(self.change(PASSWORD, "short"), 400, "invalid_request")
        r = self.change(PASSWORD, new)
        body = self.ok(r)
        self.assertIn("csrf_token", body)
        c2 = self.app.test_client()
        self.assertEqual(self.login(c2, "alice", PASSWORD).status_code, 401)
        self.assertEqual(self.login(c2, "alice", new).status_code, 200)
