"""Test area 7: concurrent updates with the same revision; exactly one wins."""
import json
import threading

from tests.helpers import API, ORIGIN, ApiCase

N = 8


class TestConcurrency(ApiCase):
    def race(self, method, path, bodies, rev):
        barrier = threading.Barrier(len(bodies))
        statuses = [None] * len(bodies)

        def worker(i):
            client = self.clone_client()      # separate client per thread, same session
            barrier.wait()
            r = client.open(API + path, method=method, data=json.dumps(bodies[i]),
                            content_type="application/json", headers={"If-Match": f'"{rev}"', "Origin": ORIGIN, "X-CSRF-Token": self.token})
            statuses[i] = r.status_code

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(len(bodies))]
        for t in threads: t.start()
        for t in threads: t.join()
        return statuses

    def test_concurrent_program_updates(self):
        for _ in range(5):
            p = self.program(f"p{_}")
            st = self.race("PUT", f"/programs/{p['id']}",
                           [{"name": f"p{_}", "source": f"v{i}"} for i in range(N)], 1)
            self.assertEqual(sorted(st), [200] + [409] * (N - 1))
            got = self.ok(self.req("GET", f"/programs/{p['id']}"))["program"]
            self.assertEqual(got["revision"], 2)

    def test_concurrent_case_adds(self):
        c = self.collection()
        st = self.race("POST", f"/collections/{c['id']}/cases",
                       [{"name": f"k{i}", "source": "1", "expected": {"kind": "value", "value": "1"}}
                        for i in range(N)], 1)
        self.assertEqual(sorted(st), [201] + [409] * (N - 1))
        got = self.ok(self.req("GET", f"/collections/{c['id']}"))["collection"]
        self.assertEqual((got["revision"], len(got["cases"])), (2, 1))

    def test_concurrent_creates_same_name(self):
        statuses = []
        barrier = threading.Barrier(N)

        def worker():
            client = self.clone_client()
            barrier.wait()
            r = client.post(API + "/programs", data=json.dumps({"name": "same", "source": "1"}),
                            content_type="application/json",
                            headers={"Origin": ORIGIN, "X-CSRF-Token": self.token})
            statuses.append(r.status_code)

        ts = [threading.Thread(target=worker) for _ in range(N)]
        for t in ts: t.start()
        for t in ts: t.join()
        self.assertEqual(sorted(statuses), [201] + [409] * (N - 1))
