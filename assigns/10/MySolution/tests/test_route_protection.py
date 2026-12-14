"""Area 6: every library route, including nested case routes, requires a session."""
from tests.helpers import API, ORIGIN, ApiCase

ROUTES = [("POST", "/programs"), ("GET", "/programs"), ("GET", "/programs/{p}"),
          ("PUT", "/programs/{p}"), ("DELETE", "/programs/{p}"),
          ("POST", "/collections"), ("GET", "/collections"), ("GET", "/collections/{c}"),
          ("PUT", "/collections/{c}"), ("DELETE", "/collections/{c}"),
          ("POST", "/collections/{c}/cases"), ("PUT", "/collections/{c}/cases/{k}"),
          ("DELETE", "/collections/{c}/cases/{k}"),
          ("GET", "/auth/me"), ("POST", "/auth/logout"), ("PUT", "/auth/password")]


class TestProtection(ApiCase):
    def test_all_routes_401_without_session(self):
        p = self.program()
        c = self.case(self.collection())
        ids = {"p": p["id"], "c": c["id"], "k": c["cases"][0]["id"]}
        anon = self.app.test_client()
        for method, path in ROUTES:
            r = anon.open(API + path.format(**ids), method=method, json={},
                          headers={"Origin": ORIGIN, "X-CSRF-Token": self.token, "If-Match": '"1"'})
            self.assertEqual(r.status_code, 401, f"{method} {path}")
            self.assertEqual(r.get_json()["error"]["code"], "authentication_required")
        # public routes stay public
        self.assertEqual(anon.get(API + "/health").status_code, 200)
        self.assertEqual(anon.get(API + "/auth/csrf").status_code, 200)
