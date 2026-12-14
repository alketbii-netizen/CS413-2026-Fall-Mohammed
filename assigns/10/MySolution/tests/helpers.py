"""Shared test fixtures.

TEST-ONLY helpers: every test gets a fresh temporary SQLite file and sets
STUDIO_TEST_FAST_HASH=1 (cheap Argon2 parameters) unless a test opts into the
real parameters (test_integration). Accounts are created through the public
register/login API, never by writing rows directly (except fault tests that
say so).
"""
import json
import os
import shutil
import tempfile
import unittest

os.environ.setdefault("STUDIO_TEST_FAST_HASH", "1")

from server.app import create_app  # noqa: E402

API = "/api/v1"
ORIGIN = "http://127.0.0.1:8001"
PASSWORD = "correct mule staple battery 42"


class FakeClock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="studio-test-")
        self.db_path = os.path.join(self.tmp, "studio.db")
        self.clock = FakeClock()
        self.mono = FakeClock(1000.0)
        self.app = self.make_app()

    def tearDown(self):
        try:
            self.app.config["DB"].close()
        except Exception:
            pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make_app(self):
        return create_app(self.db_path, ORIGIN, clock=self.clock, mono_clock=self.mono)

    # ---- auth helpers (public API only) ------------------------------------
    def csrf(self, client):
        return client.get(API + "/auth/csrf").get_json()["csrf_token"]

    def register(self, client, username, password=PASSWORD):
        tok = self.csrf(client)
        return client.post(API + "/auth/register", json={"username": username, "password": password},
                           headers={"Origin": ORIGIN, "X-CSRF-Token": tok})

    def login(self, client, username, password=PASSWORD):
        tok = self.csrf(client)
        return client.post(API + "/auth/login", json={"username": username, "password": password},
                           headers={"Origin": ORIGIN, "X-CSRF-Token": tok})

    def signed_in(self, username="alice", password=PASSWORD):
        """Return (client, csrf_token) for a freshly registered + signed-in user."""
        c = self.app.test_client()
        self.assertEqual(self.register(c, username, password).status_code, 202)
        r = self.login(c, username, password)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return c, r.get_json()["csrf_token"]

    def session_cookie(self, client):
        ck = client.get_cookie(self.app.config["COOKIES"]["session"])
        return ck.value if ck else None


class ApiCase(Base):
    """A signed-in user; ``req`` adds Origin + CSRF on unsafe methods."""

    def setUp(self):
        super().setUp()
        self.c, self.token = self.signed_in()

    def req(self, method, path, body=None, rev=None, raw=None, ctype="application/json",
            headers=None, client=None, token=None):
        h = dict(headers or {})
        if method in ("POST", "PUT", "DELETE", "PATCH"):
            h.setdefault("Origin", ORIGIN)
            h.setdefault("X-CSRF-Token", token or self.token)
        if rev is not None:
            h["If-Match"] = f'"{rev}"'
        data = raw if raw is not None else (json.dumps(body) if body is not None else None)
        kw = {"headers": h}
        if data is not None:
            kw["data"] = data
            kw["content_type"] = ctype
        return (client or self.c).open(API + path, method=method, **kw)

    def clone_client(self):
        """A second test client sharing this user's session cookie (concurrency tests)."""
        c2 = self.app.test_client()
        name = self.app.config["COOKIES"]["session"]
        c2.set_cookie(name, self.session_cookie(self.c))
        return c2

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
