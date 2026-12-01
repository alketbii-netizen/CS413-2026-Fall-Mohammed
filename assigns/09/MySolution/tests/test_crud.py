"""Test areas 2 and 3: CRUD for programs, collections and cases."""
import re

from tests.helpers import ApiCase

ISO = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")


class TestPrograms(ApiCase):
    def test_create_get_list_update_delete(self):
        r = self.req("POST", "/programs", {"name": "  fact  ", "source": "fact(6)"})
        p = self.ok(r, 201)["program"]
        self.assertEqual(r.headers["ETag"], '"1"')
        self.assertEqual(set(p), {"id", "name", "source", "description", "created_at", "updated_at", "revision"})
        self.assertEqual((p["name"], p["description"], p["revision"]), ("fact", "", 1))
        self.assertTrue(ISO.match(p["created_at"]) and ISO.match(p["updated_at"]))
        self.assertRegex(p["id"], r"^[0-9a-f]{32}$")

        r = self.req("GET", f"/programs/{p['id']}")
        self.assertEqual(self.ok(r)["program"], p)
        self.assertEqual(r.headers["ETag"], '"1"')

        listed = self.ok(self.req("GET", "/programs"))
        self.assertEqual(listed, {"items": [p], "next_cursor": None})

        r = self.req("PUT", f"/programs/{p['id']}",
                     {"name": "fact2", "source": "fact(7)", "description": "seven"}, rev=1)
        q = self.ok(r)["program"]
        self.assertEqual(r.headers["ETag"], '"2"')
        self.assertEqual((q["name"], q["source"], q["description"], q["revision"]), ("fact2", "fact(7)", "seven", 2))
        self.assertEqual((q["id"], q["created_at"]), (p["id"], p["created_at"]))
        self.assertGreaterEqual(q["updated_at"], p["updated_at"])

        r = self.req("DELETE", f"/programs/{p['id']}", rev=2)
        self.assertEqual(r.status_code, 204)
        self.err(self.req("GET", f"/programs/{p['id']}"), 404, "record_not_found")
        self.assertEqual(self.ok(self.req("GET", "/programs"))["items"], [])


class TestCollections(ApiCase):
    def test_create_get_list_update_delete(self):
        c = self.collection("suite", description="d")
        self.assertEqual(set(c), {"id", "name", "description", "created_at", "updated_at", "revision", "cases"})
        self.assertEqual((c["cases"], c["revision"]), ([], 1))
        c = self.case(c, "a")
        r = self.req("PUT", f"/collections/{c['id']}", {"name": "suite2"}, rev=2)
        u = self.ok(r)["collection"]
        self.assertEqual(r.headers["ETag"], '"3"')
        self.assertEqual((u["name"], u["description"], u["revision"]), ("suite2", "", 3))
        self.assertEqual(u["cases"], c["cases"])          # metadata update keeps cases
        listed = self.ok(self.req("GET", "/collections"))["items"]
        self.assertEqual(listed, [u])                      # list entries include cases
        self.assertEqual(self.req("DELETE", f"/collections/{c['id']}", rev=3).status_code, 204)
        self.err(self.req("GET", f"/collections/{c['id']}"), 404, "record_not_found")


class TestCases(ApiCase):
    def test_add_update_delete_ordered(self):
        c = self.collection()
        for n in ("one", "two", "three"):
            c = self.case(c, n, source=f"{len(n)}")
        self.assertEqual([k["name"] for k in c["cases"]], ["one", "two", "three"])
        self.assertEqual(c["revision"], 4)
        k2 = c["cases"][1]
        self.assertEqual(set(k2), {"id", "name", "source", "expected", "description"})
        r = self.req("PUT", f"/collections/{c['id']}/cases/{k2['id']}",
                     {"name": "TWO", "source": "1 +", "expected": {"kind": "error", "category": "syntax"}},
                     rev=4)
        c = self.ok(r)["collection"]
        self.assertEqual(r.headers["ETag"], '"5"')
        self.assertEqual([k["name"] for k in c["cases"]], ["one", "TWO", "three"])
        self.assertEqual(c["cases"][1]["id"], k2["id"])
        self.assertEqual(c["cases"][1]["expected"], {"kind": "error", "category": "syntax"})
        first = c["cases"][0]["id"]
        r = self.req("DELETE", f"/collections/{c['id']}/cases/{first}", rev=5)
        c = self.ok(r)["collection"]
        self.assertEqual(r.headers["ETag"], '"6"')
        self.assertEqual([k["name"] for k in c["cases"]], ["TWO", "three"])
        got = self.ok(self.req("GET", f"/collections/{c['id']}"))["collection"]
        self.assertEqual(got, c)

    def test_case_ids_unique_and_unknown_case(self):
        c = self.collection()
        c = self.case(c, "a")
        c = self.case(c, "b")
        self.assertNotEqual(c["cases"][0]["id"], c["cases"][1]["id"])
        self.err(self.req("PUT", f"/collections/{c['id']}/cases/nope",
                          {"name": "x", "source": "1", "expected": {"kind": "value", "value": "1"}}, rev=3),
                 404, "record_not_found")
        self.err(self.req("DELETE", f"/collections/{c['id']}/cases/nope", rev=3), 404, "record_not_found")
        self.err(self.req("POST", "/collections/nope/cases",
                          {"name": "x", "source": "1", "expected": {"kind": "value", "value": "1"}}, rev=1),
                 404, "record_not_found")
