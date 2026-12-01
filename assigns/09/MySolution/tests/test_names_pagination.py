"""Test area 5: duplicate names, unknown ids, page and cursor boundaries."""
from server import limits
from tests.helpers import ApiCase


class TestNames(ApiCase):
    def test_duplicate_names_after_trim(self):
        self.program("fact")
        self.err(self.req("POST", "/programs", {"name": " fact ", "source": "2"}), 409, "duplicate_name")
        self.collection("fact")                                  # different kind: allowed
        self.err(self.req("POST", "/collections", {"name": "fact\t"}), 409, "duplicate_name")

    def test_duplicate_on_update_leaves_record_unchanged(self):
        a = self.program("a")
        b = self.program("b")
        self.err(self.req("PUT", f"/programs/{b['id']}", {"name": " a", "source": "9"}, rev=1), 409, "duplicate_name")
        self.assertEqual(self.ok(self.req("GET", f"/programs/{b['id']}"))["program"], b)
        same = self.ok(self.req("PUT", f"/programs/{a['id']}", {"name": "a", "source": "3"}, rev=1))["program"]
        self.assertEqual(same["revision"], 2)                   # renaming to itself is fine

    def test_case_names_scoped_per_collection(self):
        c1 = self.case(self.collection("one"), "k")
        c2 = self.case(self.collection("two"), "k")             # other collection: allowed
        self.assertEqual(c2["cases"][0]["name"], "k")
        self.err(self.req("POST", f"/collections/{c1['id']}/cases",
                          {"name": " k ", "source": "1", "expected": {"kind": "value", "value": "1"}},
                          rev=c1["revision"]), 409, "duplicate_name")
        c1 = self.case(c1, "j")
        j = c1["cases"][1]["id"]
        self.err(self.req("PUT", f"/collections/{c1['id']}/cases/{j}",
                          {"name": "k", "source": "1", "expected": {"kind": "value", "value": "1"}},
                          rev=c1["revision"]), 409, "duplicate_name")
        got = self.ok(self.req("GET", f"/collections/{c1['id']}"))["collection"]
        self.assertEqual(got, c1)

    def test_unknown_ids(self):
        for path in ("/programs/abc", "/collections/abc", "/programs/0" * 1):
            self.err(self.req("GET", path), 404, "record_not_found")
        self.err(self.req("PUT", "/programs/abc", {"name": "a", "source": "1"}), 404, "record_not_found")
        self.err(self.req("DELETE", "/collections/abc"), 404, "record_not_found")

    def test_capacity_limit(self):
        orig = limits.MAX_PROGRAMS
        limits.MAX_PROGRAMS = 2
        try:
            self.program("a"); self.program("b")
            self.err(self.req("POST", "/programs", {"name": "c", "source": "1"}), 409, "capacity_limit")
        finally:
            limits.MAX_PROGRAMS = orig
        orig = limits.MAX_CASES
        limits.MAX_CASES = 1
        try:
            c = self.case(self.collection(), "a")
            self.err(self.req("POST", f"/collections/{c['id']}/cases",
                              {"name": "b", "source": "1", "expected": {"kind": "value", "value": "1"}},
                              rev=c["revision"]), 409, "capacity_limit")
        finally:
            limits.MAX_CASES = orig


class TestPagination(ApiCase):
    def make(self, n):
        return [self.program(f"p{i:02d}") for i in range(n)]

    def walk(self, limit, first=None):
        pages, url = [], f"/programs?limit={limit}"
        while True:
            body = self.ok(self.req("GET", url))
            pages.append(body["items"])
            if body["next_cursor"] is None:
                return pages
            url = f"/programs?limit={limit}&cursor={body['next_cursor']}"

    def test_boundaries_and_order(self):
        made = self.make(5)
        self.assertEqual([len(p) for p in self.walk(2)], [2, 2, 1])
        self.assertEqual([len(p) for p in self.walk(5)], [5])     # exact fit: no extra page
        self.assertEqual([len(p) for p in self.walk(1)], [1] * 5)
        flat = [x for p in self.walk(2) for x in p]
        self.assertEqual([x["id"] for x in flat], [x["id"] for x in made])   # creation order
        self.assertEqual(self.walk(100), [made])

    def test_empty_list(self):
        self.assertEqual(self.ok(self.req("GET", "/collections")), {"items": [], "next_cursor": None})

    def test_default_and_max_page(self):
        self.make(limits.DEFAULT_PAGE + 3)
        b = self.ok(self.req("GET", "/programs"))
        self.assertEqual(len(b["items"]), limits.DEFAULT_PAGE)
        self.assertIsNotNone(b["next_cursor"])

    def test_snapshot_stable_under_changes(self):
        made = self.make(4)
        first = self.ok(self.req("GET", "/programs?limit=2"))
        cur = first["next_cursor"]
        # change the data between pages
        self.program("late")                                                   # addition
        self.ok(self.req("PUT", f"/programs/{made[2]['id']}", {"name": "p02x", "source": "9"}, rev=1))  # update
        self.assertEqual(self.req("DELETE", f"/programs/{made[3]['id']}", rev=1).status_code, 204)       # delete
        second = self.ok(self.req("GET", f"/programs?limit=2&cursor={cur}"))
        self.assertEqual(second["items"], [made[2], made[3]])     # captured representations
        self.assertIsNone(second["next_cursor"])
        # re-reading the same cursor is repeatable
        self.assertEqual(self.ok(self.req("GET", f"/programs?limit=2&cursor={cur}"))["items"], second["items"])
        # a new chain sees the current data
        fresh = [x["name"] for x in self.ok(self.req("GET", "/programs"))["items"]]
        self.assertEqual(fresh, ["p00", "p01", "p02x", "late"])

    def test_bad_cursors(self):
        self.make(3)
        cur = self.ok(self.req("GET", "/programs?limit=1"))["next_cursor"]
        for bad in ("garbage", "eyJ0IjoiYSJ9", cur[:-3] + "zzz"):
            self.err(self.req("GET", f"/programs?cursor={bad}"), 400, "invalid_request")
        # a programs cursor is not valid for collections
        self.err(self.req("GET", f"/collections?cursor={cur}"), 400, "invalid_request")

    def test_cursor_expires(self):
        self.make(3)
        clock = [0.0]
        svc = self.app.config["SERVICE"]
        svc._clock = lambda: clock[0]
        cur = self.ok(self.req("GET", "/programs?limit=1"))["next_cursor"]
        clock[0] = limits.SNAPSHOT_TTL_SECONDS + 1
        self.err(self.req("GET", f"/programs?cursor={cur}"), 400, "invalid_request")
