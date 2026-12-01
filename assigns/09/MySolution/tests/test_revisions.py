"""Test area 6: revisions, preconditions, conflicts and no partial mutation."""
from tests.helpers import ApiCase

V = {"kind": "value", "value": "1"}


class TestRevisions(ApiCase):
    def test_increments_exactly_once(self):
        p = self.program()
        for rev in range(1, 5):
            p = self.ok(self.req("PUT", f"/programs/{p['id']}", {"name": "p", "source": str(rev)}, rev=rev))["program"]
            self.assertEqual(p["revision"], rev + 1)
        c = self.collection()
        c = self.case(c, "a")
        self.assertEqual(c["revision"], 2)

    def test_stale_update_and_delete(self):
        p = self.program()
        p2 = self.ok(self.req("PUT", f"/programs/{p['id']}", {"name": "p", "source": "2"}, rev=1))["program"]
        e = self.err(self.req("PUT", f"/programs/{p['id']}", {"name": "p", "source": "3"}, rev=1), 409, "revision_conflict")
        self.assertEqual(e["current_revision"], 2)
        e = self.err(self.req("DELETE", f"/programs/{p['id']}", rev=1), 409, "revision_conflict")
        self.assertEqual(e["current_revision"], 2)
        self.err(self.req("PUT", f"/programs/{p['id']}", {"name": "p", "source": "3"}, rev=7), 409, "revision_conflict")
        r = self.req("GET", f"/programs/{p['id']}")
        self.assertEqual(self.ok(r)["program"], p2)
        self.assertEqual(r.headers["ETag"], '"2"')

    def test_stale_collection_and_case_mutations(self):
        c = self.case(self.collection(), "a")          # revision 2
        k = c["cases"][0]["id"]
        for method, path, body in (
                ("PUT", f"/collections/{c['id']}", {"name": "x"}),
                ("DELETE", f"/collections/{c['id']}", None),
                ("POST", f"/collections/{c['id']}/cases", {"name": "b", "source": "1", "expected": V}),
                ("PUT", f"/collections/{c['id']}/cases/{k}", {"name": "b", "source": "1", "expected": V}),
                ("DELETE", f"/collections/{c['id']}/cases/{k}", None)):
            e = self.err(self.req(method, path, body, rev=1), 409, "revision_conflict")
            self.assertEqual(e["current_revision"], 2)
        self.assertEqual(self.ok(self.req("GET", f"/collections/{c['id']}"))["collection"], c)

    def test_missing_if_match_428(self):
        p = self.program()
        c = self.case(self.collection(), "a")
        k = c["cases"][0]["id"]
        for method, path, body in (
                ("PUT", f"/programs/{p['id']}", {"name": "p", "source": "2"}),
                ("DELETE", f"/programs/{p['id']}", None),
                ("PUT", f"/collections/{c['id']}", {"name": "x"}),
                ("DELETE", f"/collections/{c['id']}", None),
                ("POST", f"/collections/{c['id']}/cases", {"name": "b", "source": "1", "expected": V}),
                ("PUT", f"/collections/{c['id']}/cases/{k}", {"name": "b", "source": "1", "expected": V}),
                ("DELETE", f"/collections/{c['id']}/cases/{k}", None)):
            self.err(self.req(method, path, body), 428, "precondition_required")
        self.assertEqual(self.ok(self.req("GET", f"/programs/{p['id']}"))["program"], p)
        self.assertEqual(self.ok(self.req("GET", f"/collections/{c['id']}"))["collection"], c)

    def test_404_beats_precondition(self):
        self.err(self.req("PUT", "/programs/missing", {"name": "p", "source": "1"}), 404, "record_not_found")
        self.err(self.req("PUT", "/programs/missing", {"name": "p", "source": "1"}, rev=99), 404, "record_not_found")
        self.err(self.req("DELETE", "/collections/missing"), 404, "record_not_found")
        self.err(self.req("DELETE", "/collections/missing", rev=3), 404, "record_not_found")

    def test_invalid_update_body_is_no_op(self):
        p = self.program()
        self.err(self.req("PUT", f"/programs/{p['id']}", {"name": "p", "source": ""}, rev=1), 400, "invalid_request")
        self.err(self.req("PUT", f"/programs/{p['id']}", {"name": "p", "source": "1", "x": 1}, rev=1), 400, "invalid_request")
        self.assertEqual(self.ok(self.req("GET", f"/programs/{p['id']}"))["program"], p)

    def test_delete_does_not_create_revision(self):
        p = self.program()
        self.assertEqual(self.req("DELETE", f"/programs/{p['id']}", rev=1).status_code, 204)
        self.err(self.req("DELETE", f"/programs/{p['id']}", rev=1), 404, "record_not_found")
