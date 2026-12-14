"""Area 8 (plus the Assign09 suites run per account): a failure mid-transaction leaves no partial state."""
from unittest import mock

from tests.helpers import ApiCase

V = {"kind": "value", "value": "1"}


class TestAtomicity(ApiCase):
    def test_failing_case_mutation_rolls_back(self):
        c = self.collection()
        for n in "abc":
            c = self.case(c, n)
        db = self.app.config["DB"]
        real_exec = db.conn.execute
        calls = {"n": 0}

        class Boom(Exception):
            pass

        def flaky(sql, *a):
            # fail after the case rows were deleted but before they are re-inserted
            if sql.startswith("INSERT INTO cases"):
                calls["n"] += 1
                if calls["n"] == 2:
                    raise Boom()
            return real_exec(sql, *a)

        conn = db.conn
        with mock.patch.object(db, "conn", mock.Mock(wraps=conn, execute=flaky)):
            r = self.req("PUT", f"/collections/{c['id']}/cases/{c['cases'][0]['id']}",
                         {"name": "a2", "source": "9", "expected": V}, rev=c["revision"])
        self.assertEqual(r.status_code, 500)
        self.assertEqual(r.get_json()["error"]["code"], "internal_error")
        got = self.ok(self.req("GET", f"/collections/{c['id']}"))["collection"]
        self.assertEqual(got, c)                         # same revision, same 3 cases, same order

    def test_case_snapshot_unaffected_by_program_delete(self):
        p = self.program("src", "6 * 7")
        c = self.case(self.collection(), "k", source=p["source"])
        self.ok(self.req("DELETE", f"/programs/{p['id']}", rev=1), 204)
        got = self.ok(self.req("GET", f"/collections/{c['id']}"))["collection"]
        self.assertEqual(got["cases"][0]["source"], "6 * 7")

    def test_collection_delete_removes_case_rows(self):
        c = self.case(self.case(self.collection(), "a"), "b")
        self.ok(self.req("DELETE", f"/collections/{c['id']}", rev=c["revision"]), 204)
        n = self.app.config["DB"].query("SELECT COUNT(*) FROM cases")[0][0]
        self.assertEqual(n, 0)
