"""Area 11 (browser): real studio pages in Chromium via Playwright; skipped if unavailable.

Registers through /register, signs in through /signin, saves and reloads a
program, then revokes the session server-side while the editor holds
unsaved text: Save triggers the in-page sign-in dialog, the user signs in
again, and the SAME unsaved text is saved. Also runs a collection with an
expected value and an expected LAMBDA3 error through the real /rpc service.
"""
import logging
import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

from werkzeug.serving import make_server

from server.app import create_app

try:
    from playwright.sync_api import sync_playwright
    HAVE_PW = True
except Exception:  # pragma: no cover
    HAVE_PW = False

PW = "browser test passphrase 77"


@unittest.skipUnless(HAVE_PW, "playwright not installed")
class TestBrowserFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        cls.tmp = tempfile.mkdtemp()
        cls.server = make_server("127.0.0.1", 0, None)            # find a free port
        port = cls.server.server_port
        cls.server.server_close()
        cls.origin = f"http://127.0.0.1:{port}"
        cls.env = mock.patch.dict(os.environ, {"STUDIO_TEST_FAST_HASH": "1"})
        cls.env.start()
        cls.app = create_app(os.path.join(cls.tmp, "b.db"), cls.origin)
        cls.server = make_server("127.0.0.1", port, cls.app, threaded=True)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        try:
            cls.pw = sync_playwright().start()
            cls.browser = cls.pw.chromium.launch()
        except Exception as e:  # pragma: no cover
            cls.server.shutdown()
            raise unittest.SkipTest(f"Chromium unavailable: {e}")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close(); cls.pw.stop(); cls.server.shutdown()
        cls.app.config["DB"].close(); cls.env.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_flow(self):
        page = self.browser.new_page()
        page.goto(self.origin + "/studio/")
        page.wait_for_url("**/signin")                              # not signed in -> sign-in page
        page.goto(self.origin + "/register")
        page.fill("#username", "webuser"); page.fill("#password", PW)
        page.click("button[type=submit]")
        page.wait_for_selector("#auth-ok:not([hidden])")
        page.goto(self.origin + "/signin")
        page.fill("#username", "webuser"); page.fill("#password", PW)
        page.click("button[type=submit]")
        page.wait_for_url("**/studio/")
        page.wait_for_function("document.querySelector('#who').textContent === 'webuser'")
        self.assertEqual(page.evaluate("document.cookie"), "")      # session cookie is HttpOnly
        # create + save a program, reload it from the server
        page.click("#new-program")
        page.fill("#p-name", "fact"); page.fill("#p-source", "6 * 7")
        page.click("#save-program")
        page.wait_for_function("document.querySelector('#p-status').textContent === 'Saved.'")
        page.reload(); page.wait_for_selector("#program-list li")
        page.click("#program-list li")
        page.wait_for_function("document.querySelector('#p-source').value === '6 * 7'")
        # session revoked while editing -> dialog, edits preserved, re-auth saves them
        page.fill("#p-source", "6 * 7 + 1")
        self.assertTrue(page.is_visible("#p-dirty"))
        for (h,) in self.app.config["DB"].query("SELECT id_hash FROM sessions"):
            with self.app.config["DB"].transaction() as c:
                c.execute("UPDATE sessions SET revoked = 1 WHERE id_hash = ?", (h,))
        page.click("#save-program")
        page.wait_for_selector("#reauth[open]")
        self.assertEqual(page.input_value("#p-source"), "6 * 7 + 1")
        page.fill("#re-pass", PW); page.click("#re-submit")
        page.wait_for_function("document.querySelector('#p-status').textContent === 'Saved.'")
        row = self.app.config["DB"].query("SELECT source, revision FROM programs")[0]
        self.assertEqual((row[0], row[1]), ("6 * 7 + 1", 2))
        # collection with an expected value and an expected LAMBDA3 error, run through /rpc
        page.fill("#c-new-name", "smoke"); page.click("#new-collection")
        page.wait_for_function("document.querySelector('#c-title').textContent === 'smoke'")
        page.fill("#k-name", "value"); page.fill("#k-source", "6 * 7"); page.fill("#k-value", "42")
        page.click("#k-submit"); page.wait_for_selector("#case-rows tr")
        page.fill("#k-name", "syntax"); page.fill("#k-source", "1 +")
        page.select_option("#k-kind", "syntax"); page.click("#k-submit")
        page.wait_for_function("document.querySelectorAll('#case-rows tr').length === 2")
        page.click("#run-collection")
        page.wait_for_function("document.querySelector('#run-summary').textContent.startsWith('2 / 2')")
        page.screenshot(path=os.environ.get("STUDIO_SCREENSHOT", os.path.join(self.tmp, "s.png")), full_page=True)
