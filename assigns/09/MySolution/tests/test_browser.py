"""Browser test of the studio UI with both real services (Playwright).

Skipped when Playwright/Chromium or Assign07 is unavailable.
    pip install playwright && python -m playwright install chromium
"""
import json
import logging
import sys
import threading
import unittest
import urllib.request
from pathlib import Path

from werkzeug.serving import make_server

from server.app import create_app

logging.getLogger("werkzeug").setLevel(logging.ERROR)
A7 = Path(__file__).resolve().parents[2].parent / "07" / "MySolution"
sys.path.insert(0, str(A7))
try:
    import lambda_service
    from playwright.sync_api import sync_playwright
    _pw = sync_playwright().start()
    _browser = _pw.chromium.launch()
except Exception:  # pragma: no cover
    _browser = None

FACT = "let fact : sint -> sint = fix fact(n: sint): sint => if n <= 1 then 1 else n * fact(n - 1) in fact(6) end"


def tearDownModule():
    if _browser is not None:
        _browser.close()
        _pw.stop()


def _serve(app):
    srv = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@unittest.skipIf(_browser is None, "Playwright/Chromium or Assign07 not available")
class StudioBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = _serve(create_app())
        cls.lam = _serve(lambda_service.create_app())
        cls.base = f"http://127.0.0.1:{cls.db.server_port}"
        cls.rpc = f"http://127.0.0.1:{cls.lam.server_port}/rpc"

    @classmethod
    def tearDownClass(cls):
        cls.db.shutdown(); cls.lam.shutdown()

    def api(self, method, path, body=None, rev=None):
        req = urllib.request.Request(self.base + "/api/v1" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None)
        req.add_header("Content-Type", "application/json")
        if rev is not None:
            req.add_header("If-Match", f'"{rev}"')
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read() or b"null")

    def test_program_conflict_and_collection_run(self):
        p = _browser.new_page()
        p.goto(self.base + "/")
        self.assertIn("cleared when the service stops", p.inner_text(".memory-banner"))
        p.fill("#lambda-url", self.rpc)
        p.dispatch_event("#lambda-url", "change")

        # create + save a program; unsaved marker appears then clears
        p.click("#new-program")
        p.fill("#p-name", "factorial")
        p.fill("#p-source", FACT)
        self.assertTrue(p.is_visible("#p-dirty"))
        p.click("#save-program")
        p.wait_for_selector("#program-list li:has-text('factorial')")
        self.assertFalse(p.is_visible("#p-dirty"))
        p.click("#run-program")
        p.wait_for_function("document.querySelector('#p-output').textContent.includes('720')")

        # reload in a fresh page (later browser session)
        p2 = _browser.new_page()
        p2.goto(self.base + "/")
        p2.click("#program-list li:has-text('factorial')")
        p2.wait_for_function("document.querySelector('#p-source').value.includes('fact(6)')")
        p2.close()

        # someone else saves revision 2; our edit must not overwrite it
        pid = self.api("GET", "/programs")["items"][0]["id"]
        self.api("PUT", f"/programs/{pid}", {"name": "factorial", "source": "100"}, rev=1)
        p.fill("#p-source", "999")
        p.click("#save-program")
        p.wait_for_selector("#conflict:not([hidden])")
        self.assertIn("revision 2", p.inner_text("#conflict"))
        self.assertEqual(p.input_value("#p-source"), "999")           # local edits kept
        self.assertEqual(self.api("GET", f"/programs/{pid}")["program"]["source"], "100")
        p.click("#reload-server")
        p.wait_for_function("document.querySelector('#p-source').value === '100'")
        p.wait_for_selector("#conflict", state="hidden")
        self.assertFalse(p.is_visible("#p-dirty"))

        # collection with two cases, edit one, run
        p.fill("#c-new-name", "smoke")
        p.click("#new-collection")
        p.wait_for_function("document.querySelector('#c-title').textContent === 'smoke'")
        p.fill("#k-name", "fact")
        p.fill("#k-source", FACT)
        p.fill("#k-value", "720")
        p.click("#k-submit")
        p.wait_for_selector("#case-rows tr")
        p.fill("#k-name", "bad syntax")
        p.fill("#k-source", "1 +")
        p.select_option("#k-kind", "syntax")
        p.click("#k-submit")
        p.wait_for_function("document.querySelectorAll('#case-rows tr').length === 2")
        p.click("#run-collection")
        p.wait_for_function("document.querySelector('#run-summary').textContent.includes('2 / 2 passed')")
        self.assertEqual(p.locator("#result-rows .pass").count(), 2)
        p.screenshot(path=str(Path(__file__).resolve().parent.parent / "studio-screenshot.png"), full_page=True)
        p.close()


if __name__ == "__main__":
    unittest.main()
