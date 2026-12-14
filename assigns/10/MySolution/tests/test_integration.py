"""Area 11: end-to-end with REAL Argon2 parameters and the REAL Assign07 LAMBDA3 service at /rpc.

No mocks: registration/sign-in use production password hashing, and test
cases are executed by the Assign07 JSON-RPC handler mounted at POST /rpc.
"""
import os
from unittest import mock

from tests.helpers import API, ORIGIN, ApiCase
from tests.studio_flow import rpc_interpreter, run_collection

FACT = """let fact : sint -> sint =
  fix fact(n: sint): sint =>
    if n <= 1 then 1 else n * fact(n - 1)
in fact(6) end"""


class TestStudioIntegration(ApiCase):
    def setUp(self):
        self._env = mock.patch.dict(os.environ, {"STUDIO_TEST_FAST_HASH": "0"})
        self._env.start()                    # real Argon2id parameters for this test
        super().setUp()

    def tearDown(self):
        super().tearDown()
        self._env.stop()

    def test_full_flow(self):
        stored = self.app.config["DB"].query("SELECT password_hash FROM users")[0][0]
        self.assertIn("m=19456,t=2,p=1", stored)
        p = self.program("factorial", FACT, description="fact 6")
        got = self.ok(self.req("GET", f"/programs/{p['id']}"))["program"]
        self.assertEqual(got["source"], FACT)
        coll = self.collection("smoke")
        coll = self.case(coll, "fact six", FACT, {"kind": "value", "value": "720"})
        coll = self.case(coll, "syntax", "1 +", {"kind": "error", "category": "syntax"})
        coll = self.case(coll, "type", "1 + true", {"kind": "error", "category": "type"})
        results = run_collection(coll, rpc_interpreter(self.c))
        self.assertEqual([r["passed"] for r in results], [True, True, True])
        self.assertEqual([r["case_id"] for r in results], [k["id"] for k in coll["cases"]])
        self.assertEqual(results[0]["outcome"], {"status": "value", "value": "720"})

    def test_unsaved_edit_survives_401(self):
        """Mirror of the studio's behaviour: a 401 on save keeps the local draft; re-auth then saves it."""
        p = self.program("draft", "1")
        draft = {"name": "draft", "source": "1 + 41"}            # local, unsaved
        self.app.config["SESSIONS"].revoke(self.session_cookie(self.c))   # session expires
        r = self.req("PUT", f"/programs/{p['id']}", draft, rev=1)
        self.assertEqual(r.status_code, 401)
        r = self.login(self.c, "alice")                            # sign in again
        self.token = r.get_json()["csrf_token"]
        saved = self.ok(self.req("PUT", f"/programs/{p['id']}", draft, rev=1))["program"]
        self.assertEqual((saved["source"], saved["revision"]), ("1 + 41", 2))
