"""Test area 8: collection delete removes cases; program delete keeps snapshots."""
from tests.helpers import ApiCase


class TestDeletes(ApiCase):
    def test_collection_delete_removes_cases(self):
        c = self.case(self.case(self.collection("c"), "a"), "b")
        ids = [k["id"] for k in c["cases"]]
        self.assertEqual(self.req("DELETE", f"/collections/{c['id']}", rev=c["revision"]).status_code, 204)
        self.err(self.req("GET", f"/collections/{c['id']}"), 404, "record_not_found")
        for k in ids:
            self.err(self.req("PUT", f"/collections/{c['id']}/cases/{k}",
                              {"name": "a", "source": "1", "expected": {"kind": "value", "value": "1"}},
                              rev=c["revision"]), 404, "record_not_found")
        self.assertEqual(self.ok(self.req("GET", "/collections"))["items"], [])
        again = self.collection("c")                       # name is free again, no old cases
        self.assertEqual(again["cases"], [])

    def test_program_delete_keeps_case_snapshot(self):
        p = self.program("fact", "fact(6)")
        c = self.case(self.collection(), "from program", source=p["source"],
                      expected={"kind": "value", "value": "720"})
        self.ok(self.req("PUT", f"/programs/{p['id']}", {"name": "fact", "source": "changed"}, rev=1))
        self.assertEqual(self.req("DELETE", f"/programs/{p['id']}", rev=2).status_code, 204)
        got = self.ok(self.req("GET", f"/collections/{c['id']}"))["collection"]
        self.assertEqual(got, c)
        self.assertEqual(got["cases"][0]["source"], "fact(6)")
