"""Test area 4: missing, wrongly typed, blank, oversized and unknown fields."""
from server import limits
from tests.helpers import ApiCase

V = {"kind": "value", "value": "1"}


class TestValidation(ApiCase):
    def check(self, path, body, field, rev=None, method="POST"):
        e = self.err(self.req(method, path, body, rev=rev), 400, "invalid_request")
        self.assertEqual(e.get("field"), field, e)

    def test_program_fields(self):
        P = "/programs"
        self.check(P, {"source": "1"}, "name")
        self.check(P, {"name": "a"}, "source")
        self.check(P, {"name": 5, "source": "1"}, "name")
        self.check(P, {"name": "a", "source": ["1"]}, "source")
        self.check(P, {"name": "a", "source": "1", "description": 3}, "description")
        self.check(P, {"name": "   ", "source": "1"}, "name")
        self.check(P, {"name": "a", "source": "  \n "}, "source")
        self.check(P, {"name": "a", "source": "1", "id": "x"}, "id")
        self.check(P, {"name": "a", "source": "1", "revision": 1}, "revision")
        self.check(P, {"name": "n" * (limits.MAX_NAME + 1), "source": "1"}, "name")
        self.check(P, {"name": "a", "source": "x" * (limits.MAX_SOURCE + 1)}, "source")
        self.check(P, {"name": "a", "source": "1", "description": "d" * (limits.MAX_DESCRIPTION + 1)}, "description")
        self.assertEqual(self.ok(self.req("GET", P))["items"], [])        # nothing stored

    def test_limits_at_boundary_accepted(self):
        p = self.program("n" * limits.MAX_NAME, "x" * limits.MAX_SOURCE,
                         description="d" * limits.MAX_DESCRIPTION)
        self.assertEqual(len(p["source"]), limits.MAX_SOURCE)

    def test_collection_fields(self):
        C = "/collections"
        self.check(C, {}, "name")
        self.check(C, {"name": ""}, "name")
        self.check(C, {"name": "a", "cases": []}, "cases")
        c = self.collection()
        self.check(f"/collections/{c['id']}", {"name": "b", "source": "1"}, "source", rev=1, method="PUT")

    def test_case_fields_and_expected(self):
        c = self.collection()
        P = f"/collections/{c['id']}/cases"
        self.check(P, {"name": "a", "source": "1"}, "expected", rev=1)
        self.check(P, {"name": "a", "source": "1", "expected": "720"}, "expected", rev=1)
        self.check(P, {"name": "a", "source": "1", "expected": {"kind": "maybe"}}, "expected.kind", rev=1)
        self.check(P, {"name": "a", "source": "1", "expected": {"kind": "value"}}, "expected.value", rev=1)
        self.check(P, {"name": "a", "source": "1", "expected": {"kind": "value", "value": 720}}, "expected.value", rev=1)
        self.check(P, {"name": "a", "source": "1", "expected": {"kind": "error", "category": "timeout"}},
                   "expected.category", rev=1)
        self.check(P, {"name": "a", "source": "1", "expected": {"kind": "value", "value": "1", "extra": 1}},
                   "expected.extra", rev=1)
        self.check(P, {"name": "a", "source": "1", "expected": {"kind": "error", "category": "type", "value": "1"}},
                   "expected.value", rev=1)
        self.check(P, {"name": "a", "source": "1", "expected": V, "id": "mine"}, "id", rev=1)
        self.check(P, {"name": " ", "source": "1", "expected": V}, "name", rev=1)
        got = self.ok(self.req("GET", f"/collections/{c['id']}"))["collection"]
        self.assertEqual((got["revision"], got["cases"]), (1, []))      # unchanged

    def test_query_parameters(self):
        for q in ("limit=0", "limit=101", "limit=abc", "limit=-1", "limit=1.5", "limit=", "foo=1", "cursor="):
            e = self.err(self.req("GET", f"/programs?{q}"), 400, "invalid_request")
            self.assertIn("parameter", e)
