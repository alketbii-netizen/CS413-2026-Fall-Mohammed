"""Test area 1: health, content types, malformed/invalid requests."""
from server import limits
from tests.helpers import ApiCase


class TestBasics(ApiCase):
    def test_health(self):
        self.assertEqual(self.ok(self.req("GET", "/health")), {"status": "ok", "version": "1.0"})

    def test_unsupported_media_type(self):
        self.err(self.req("POST", "/programs", raw='{"name":"a","source":"1"}', ctype="text/plain"),
                 415, "unsupported_media_type")
        p = self.program()
        self.err(self.req("PUT", f"/programs/{p['id']}", raw="name=a", rev=1,
                          ctype="application/x-www-form-urlencoded"), 415, "unsupported_media_type")

    def test_malformed_json(self):
        self.err(self.req("POST", "/programs", raw="{bad"), 400, "invalid_request")
        self.err(self.req("POST", "/programs", raw="[1, 2]"), 400, "invalid_request")
        self.err(self.req("POST", "/programs", raw=""), 400, "invalid_request")

    def test_unknown_route_is_json_404(self):
        self.err(self.req("GET", "/nothing"), 404, "record_not_found")
        self.err(self.c.get("/api/v2/health"), 404, "record_not_found")

    def test_known_route_wrong_method_405(self):
        r = self.req("PATCH", "/programs")
        e = self.err(r, 405, "method_not_allowed")
        self.assertIn("POST", r.headers["Allow"])
        p = self.program()
        self.err(self.req("POST", f"/programs/{p['id']}", {"name": "x", "source": "1"}), 405, "method_not_allowed")
        self.assertTrue(e["message"])

    def test_oversized_body_413(self):
        big = '{"name":"a","source":"' + "x" * (limits.MAX_BODY_BYTES + 10) + '"}'
        self.err(self.req("POST", "/programs", raw=big), 413, "invalid_request")

    def test_malformed_if_match_400(self):
        p = self.program()
        self.err(self.req("PUT", f"/programs/{p['id']}", {"name": "a", "source": "1"},
                          headers={"If-Match": "1"}), 400, "invalid_request")
        self.err(self.req("DELETE", f"/programs/{p['id']}", headers={"If-Match": 'W/"1"'}),
                 400, "invalid_request")

    def test_internal_error_hides_details(self):
        svc = self.app.config["SERVICE"]
        orig = svc.health
        svc.health = lambda: (_ for _ in ()).throw(RuntimeError("/secret/path"))
        try:
            with self.assertLogs("studio_db", "ERROR"):
                e = self.err(self.req("GET", "/health"), 500, "internal_error")
        finally:
            svc.health = orig
        self.assertNotIn("secret", str(e))

    def test_studio_served(self):
        self.assertEqual(self.c.get("/").status_code, 302)
        for path, text in (("/studio/", b"survive restarts"), ("/signin", b"current-password"),
                           ("/register", b"new-password")):
            r = self.c.get(path)
            self.assertEqual(r.status_code, 200, path)
            self.assertIn(text, r.data)
            r.close()
