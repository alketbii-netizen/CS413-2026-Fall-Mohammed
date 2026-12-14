"""Area 7: users cannot see, change, delete or infer each other's records or cursors."""
from tests.helpers import API, ORIGIN, ApiCase

V = {"kind": "value", "value": "1"}


class TestIsolation(ApiCase):
    def setUp(self):
        super().setUp()
        self.b, self.btok = self.signed_in("bob")

    def b_req(self, method, path, body=None, rev=None):
        return self.req(method, path, body, rev=rev, client=self.b, token=self.btok)

    def test_cross_account_is_not_found(self):
        p = self.program("secret")
        c = self.case(self.collection("mine"))
        k = c["cases"][0]["id"]
        unknown = "0" * 32
        for method, path, body, rev in (
                ("GET", f"/programs/{p['id']}", None, None),
                ("PUT", f"/programs/{p['id']}", {"name": "x", "source": "1"}, 1),
                ("DELETE", f"/programs/{p['id']}", None, 1),
                ("GET", f"/collections/{c['id']}", None, None),
                ("PUT", f"/collections/{c['id']}", {"name": "x"}, 2),
                ("DELETE", f"/collections/{c['id']}", None, 2),
                ("POST", f"/collections/{c['id']}/cases", {"name": "x", "source": "1", "expected": V}, 2),
                ("PUT", f"/collections/{c['id']}/cases/{k}", {"name": "x", "source": "1", "expected": V}, 2),
                ("DELETE", f"/collections/{c['id']}/cases/{k}", None, 2)):
            theirs = self.b_req(method, path, body, rev)
            missing = self.b_req(method, path.replace(p["id"], unknown).replace(c["id"], unknown), body, rev)
            self.assertEqual(theirs.status_code, 404, f"{method} {path}")
            self.assertEqual(theirs.get_json(), missing.get_json())       # cannot infer existence
            # also without If-Match: still 404, never 428
            r = self.b.open(API + path, method=method, json=body,
                            headers={"Origin": ORIGIN, "X-CSRF-Token": self.btok})
            self.assertEqual(r.status_code, 404)
        self.assertEqual(self.ok(self.b_req("GET", "/programs"))["items"], [])
        self.assertEqual(self.ok(self.b_req("GET", "/collections"))["items"], [])
        self.assertEqual(self.ok(self.req("GET", f"/programs/{p['id']}"))["program"], p)
        self.assertEqual(self.ok(self.req("GET", f"/collections/{c['id']}"))["collection"], c)

    def test_names_scoped_per_account(self):
        self.program("shared")
        self.assertEqual(self.b_req("POST", "/programs", {"name": "shared", "source": "1"}).status_code, 201)

    def test_cursor_bound_to_account(self):
        for i in range(3):
            self.program(f"p{i}")
        page = self.ok(self.req("GET", "/programs?limit=1"))
        cur = page["next_cursor"]
        self.err(self.b_req("GET", f"/programs?limit=1&cursor={cur}"), 400, "invalid_request")
        self.assertEqual(len(self.ok(self.req("GET", f"/programs?limit=1&cursor={cur}"))["items"]), 1)
