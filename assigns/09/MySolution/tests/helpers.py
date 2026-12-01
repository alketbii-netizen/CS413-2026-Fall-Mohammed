import json
import unittest

from server.app import create_app

API = "/api/v1"


class ApiCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.c = self.app.test_client()

    def req(self, method, path, body=None, rev=None, raw=None, ctype="application/json", headers=None):
        h = dict(headers or {})
        if rev is not None:
            h["If-Match"] = f'"{rev}"'
        data = raw if raw is not None else (json.dumps(body) if body is not None else None)
        kw = {"headers": h}
        if data is not None:
            kw["data"] = data
            kw["content_type"] = ctype
        r = self.c.open(API + path, method=method, **kw)
        return r

    def ok(self, r, status=200):
        self.assertEqual(r.status_code, status, r.get_data(as_text=True))
        if status != 204:
            self.assertEqual(r.mimetype, "application/json")
        return r.get_json()

    def err(self, r, status, code):
        self.assertEqual(r.status_code, status, r.get_data(as_text=True))
        self.assertEqual(r.mimetype, "application/json")
        body = r.get_json()
        self.assertEqual(set(body), {"error"})
        self.assertEqual(body["error"]["code"], code)
        self.assertIsInstance(body["error"]["message"], str)
        self.assertNotIn("Traceback", r.get_data(as_text=True))
        return body["error"]

    def program(self, name="p", source="1 + 2", **kw):
        return self.ok(self.req("POST", "/programs", {"name": name, "source": source, **kw}), 201)["program"]

    def collection(self, name="c", **kw):
        return self.ok(self.req("POST", "/collections", {"name": name, **kw}), 201)["collection"]

    def case(self, coll, name="k", source="6 * 7", expected=None, **kw):
        body = {"name": name, "source": source,
                "expected": expected or {"kind": "value", "value": "42"}, **kw}
        return self.ok(self.req("POST", f"/collections/{coll['id']}/cases", body, rev=coll["revision"]), 201)["collection"]
