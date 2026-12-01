"""Test area 9: studio-level integration with the REAL LAMBDA3 service (Assign07).

Saves and reloads a program through the database API, builds a collection,
runs every case through LAMBDA3's lambda.interpret, and checks the per-case
pass/fail summary, including an expected value, expected syntax and type
errors, a deliberately failing case, and a transport failure that does not
stop the run.
"""
import sys
import unittest
from pathlib import Path

from tests.helpers import ApiCase
from tests.studio_flow import rpc_interpreter, run_collection

A7 = Path(__file__).resolve().parents[2].parent / "07" / "MySolution"
sys.path.insert(0, str(A7))
try:
    import lambda_service  # noqa: E402  (MySolution/lambda_service.py)
    LAMBDA_APP = lambda_service.create_app()
except Exception as e:  # pragma: no cover
    LAMBDA_APP = None
    REASON = f"Assign07 LAMBDA3 service not found next to assigns/09: {e}"

FACT = """let fact : sint -> sint =
  fix fact(n: sint): sint =>
    if n <= 1 then 1 else n * fact(n - 1)
in fact(6) end"""


@unittest.skipIf(LAMBDA_APP is None, "assigns/07/MySolution (Assign07) is required")
class TestStudioIntegration(ApiCase):
    def setUp(self):
        super().setUp()
        self.lambda_client = LAMBDA_APP.test_client()
        self.interpret = rpc_interpreter(self.lambda_client)

    def test_save_reload_and_run_collection(self):
        # save a program, reload it (a later browser session), edit and save again
        p = self.program("factorial", FACT, description="fact 6")
        again = self.ok(self.req("GET", f"/programs/{p['id']}"))["program"]
        self.assertEqual(again, p)
        out = self.interpret(again["source"])
        self.assertEqual(out["result"], {"type": "sint", "value": "720"})

        c = self.collection("smoke")
        c = self.case(c, "fact 6", FACT, {"kind": "value", "value": "720"})
        c = self.case(c, "syntax", "1 +", {"kind": "error", "category": "syntax"})
        c = self.case(c, "type", "1 + true", {"kind": "error", "category": "type"})
        c = self.case(c, "wrong on purpose", "2 + 2", {"kind": "value", "value": "5"})
        c = self.case(c, "after failure", "(1, true)", {"kind": "value", "value": "(1, true)"})
        reloaded = self.ok(self.req("GET", f"/collections/{c['id']}"))["collection"]
        self.assertEqual(reloaded, c)

        results = run_collection(reloaded, self.interpret)
        self.assertEqual([r["passed"] for r in results], [True, True, True, False, True])
        self.assertEqual([r["case_id"] for r in results], [k["id"] for k in c["cases"]])
        self.assertEqual(results[3]["outcome"], {"status": "value", "value": "4"})
        self.assertEqual(sum(r["passed"] for r in results), 4)

    def test_result_bound_to_snapshot_not_later_edit(self):
        c = self.case(self.collection("snap"), "k", "6 * 7", {"kind": "value", "value": "42"})
        snapshot = self.ok(self.req("GET", f"/collections/{c['id']}"))["collection"]
        k = snapshot["cases"][0]

        def interpret_and_edit(source):
            # an edit lands while the run is in progress
            self.ok(self.req("PUT", f"/collections/{c['id']}/cases/{k['id']}",
                             {"name": "k", "source": "1 +", "expected": {"kind": "error", "category": "syntax"}},
                             rev=snapshot["revision"]))
            return self.interpret(source)

        results = run_collection(snapshot, interpret_and_edit)
        self.assertEqual((results[0]["source"], results[0]["passed"]), ("6 * 7", True))

    def test_timeout_or_transport_failure_never_matches(self):
        c = self.collection("errs")
        c = self.case(c, "a", "1 +", {"kind": "error", "category": "syntax"})
        c = self.case(c, "b", "1 + 1", {"kind": "value", "value": "2"})
        calls = []

        def flaky(source):
            calls.append(source)
            if len(calls) == 1:
                raise ConnectionError("down")
            return {"jsonrpc": "2.0", "error": {"code": -32012, "message": "Execution timeout"}, "id": 1} \
                if source == "never" else self.interpret(source)

        results = run_collection(c, flaky)
        self.assertEqual([r["passed"] for r in results], [False, True])   # run continued
        timeout = {"jsonrpc": "2.0", "error": {"code": -32012, "message": "timeout"}, "id": 1}
        from tests.studio_flow import classify, matches
        self.assertFalse(matches({"kind": "error", "category": "syntax"}, classify(timeout)))
        self.assertFalse(matches({"kind": "error", "category": "type"}, classify(timeout)))

    def test_lambda_service_cors(self):
        r = self.lambda_client.open("/rpc", method="OPTIONS")
        self.assertEqual(r.status_code, 204)
        self.assertEqual(r.headers["Access-Control-Allow-Origin"], "*")
