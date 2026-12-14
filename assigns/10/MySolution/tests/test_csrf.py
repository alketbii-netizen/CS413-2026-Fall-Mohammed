"""Area 5: CSRF token + Origin on every state change; safe reads do not mutate."""
from tests.helpers import API, ORIGIN, PASSWORD, ApiCase

V = {"kind": "value", "value": "1"}


class TestCsrf(ApiCase):
    def variants(self, token):
        return [({}, "no token, no origin"),
                ({"Origin": ORIGIN}, "no token"),
                ({"Origin": ORIGIN, "X-CSRF-Token": "forged"}, "wrong token"),
                ({"Origin": "http://evil.example", "X-CSRF-Token": token}, "wrong origin"),
                ({"X-CSRF-Token": token}, "missing origin")]

    def test_pre_auth_routes(self):
        c = self.app.test_client()
        tok = self.csrf(c)
        for path, body in (("/auth/register", {"username": "zed", "password": PASSWORD}),
                           ("/auth/login", {"username": "alice", "password": PASSWORD})):
            for headers, why in self.variants(tok):
                r = c.post(API + path, json=body, headers=headers)
                self.assertEqual(r.status_code, 403, f"{path} {why}")
                self.assertEqual(r.get_json()["error"]["code"], "csrf_failed")
        other = self.app.test_client()       # a token from another browser context
        r = other.post(API + "/auth/login", json={"username": "alice", "password": PASSWORD},
                       headers={"Origin": ORIGIN, "X-CSRF-Token": tok})
        self.assertEqual(r.status_code, 403)

    def test_every_authenticated_mutation(self):
        p = self.program()
        coll = self.case(self.collection())
        k = coll["cases"][0]["id"]
        cases = [("POST", "/programs", {"name": "q", "source": "1"}, None),
                 ("PUT", f"/programs/{p['id']}", {"name": "p", "source": "2"}, 1),
                 ("DELETE", f"/programs/{p['id']}", None, 1),
                 ("POST", "/collections", {"name": "c2"}, None),
                 ("PUT", f"/collections/{coll['id']}", {"name": "c"}, 2),
                 ("DELETE", f"/collections/{coll['id']}", None, 2),
                 ("POST", f"/collections/{coll['id']}/cases", {"name": "b", "source": "1", "expected": V}, 2),
                 ("PUT", f"/collections/{coll['id']}/cases/{k}", {"name": "b", "source": "1", "expected": V}, 2),
                 ("DELETE", f"/collections/{coll['id']}/cases/{k}", None, 2),
                 ("PUT", "/auth/password", {"current_password": PASSWORD, "new_password": "x" * 20}, None),
                 ("POST", "/auth/logout", None, None)]
        for method, path, body, rev in cases:
            for headers, why in self.variants(self.token):
                h = dict(headers)
                if rev:
                    h["If-Match"] = f'"{rev}"'
                r = self.c.open(API + path, method=method, json=body, headers=h)
                self.assertEqual(r.status_code, 403, f"{method} {path}: {why}")
        # nothing changed
        self.assertEqual(self.ok(self.req("GET", f"/programs/{p['id']}"))["program"], p)
        self.assertEqual(self.ok(self.req("GET", f"/collections/{coll['id']}"))["collection"], coll)
        self.assertEqual(self.c.get(API + "/auth/me").status_code, 200)

    def test_safe_reads_do_not_mutate(self):
        p = self.program()
        for _ in range(3):
            self.req("GET", f"/programs/{p['id']}")
            self.req("GET", "/programs")
        self.assertEqual(self.ok(self.req("GET", f"/programs/{p['id']}"))["program"]["revision"], 1)
        self.assertEqual(self.c.get(API + "/auth/logout").status_code, 405)   # no state change via GET
        self.assertEqual(self.c.get(API + "/auth/me").status_code, 200)
