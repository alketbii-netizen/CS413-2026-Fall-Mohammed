"""HTTP layer: thin Flask routes for the password-authenticated LAMBDA-studio.

Run from assigns/10/:   python MySolution/server/app.py   -> http://127.0.0.1:8001/
Routes only translate HTTP <-> service calls. Authentication, sessions and
CSRF live in server/auth/, library rules in server/service.py, storage in
server/store.py + server/storage/ (SQLite).
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flask import Flask, Response, g, redirect, request, send_from_directory  # noqa: E402
from werkzeug.exceptions import HTTPException  # noqa: E402

from server import limits  # noqa: E402
from server.auth.csrf import CONTEXT_COOKIE, HEADER, CsrfManager  # noqa: E402
from server.auth.ratelimit import RateLimiter  # noqa: E402
from server.auth.service import AuthService  # noqa: E402
from server.auth.sessions import ABSOLUTE_SECONDS, SessionManager  # noqa: E402
from server.errors import ApiError, invalid  # noqa: E402
from server.rpc_bridge import load_handler  # noqa: E402
from server.service import Service  # noqa: E402
from server.storage.db import Database  # noqa: E402
from server.store import SqliteStore  # noqa: E402

log = logging.getLogger("studio_db")
STATIC = ROOT / "static"
API = "/api/v1"
DEFAULT_ORIGIN = "http://127.0.0.1:8001"
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
PRE_AUTH = {f"{API}/auth/register", f"{API}/auth/login"}
PUBLIC_GET = {f"{API}/health", f"{API}/auth/csrf"}


def cookie_config(origin: str) -> dict:
    secure = origin.startswith("https://")
    host = origin.split("://", 1)[-1].split(":")[0]
    if not secure and host not in ("127.0.0.1", "localhost", "[::1]"):
        raise RuntimeError("Refusing to run over plain HTTP on a non-loopback origin; use HTTPS")
    prefix = "__Host-" if secure else ""
    return {"session": prefix + "studio_session", "csrf": prefix + CONTEXT_COOKIE, "secure": secure}


def _json(body, status=200, etag=None):
    resp = Response(json.dumps(body), status, mimetype="application/json")
    if etag is not None:
        resp.headers["ETag"] = f'"{etag}"'
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _error(status, code, message, **extra):
    return _json({"error": {"code": code, "message": message, **extra}}, status)


def _body():
    if request.mimetype != "application/json":
        raise ApiError(415, "unsupported_media_type", "Content-Type must be application/json")
    try:
        return json.loads(request.get_data(cache=False))
    except (ValueError, UnicodeDecodeError):
        raise invalid("malformed JSON body")


def create_app(db_path=None, origin=None, clock=None, mono_clock=None) -> Flask:
    origin = (origin or os.environ.get("STUDIO_ORIGIN") or DEFAULT_ORIGIN).rstrip("/")
    cookies = cookie_config(origin)
    clock = clock or time.time
    db = Database(db_path)
    sessions = SessionManager(db, clock)
    csrf = CsrfManager(db, origin, clock)
    limiter = RateLimiter(mono_clock or time.monotonic)
    auth = AuthService(db, sessions, limiter)
    svc = Service(SqliteStore(db))
    rpc_handler = load_handler()

    app = Flask(__name__, static_folder=None)
    app.config.update(MAX_CONTENT_LENGTH=limits.MAX_BODY_BYTES, DB=db, SERVICE=svc,
                      SESSIONS=sessions, LIMITER=limiter, COOKIES=cookies, ORIGIN=origin)

    def set_session_cookie(resp, sid):
        resp.set_cookie(cookies["session"], sid, max_age=ABSOLUTE_SECONDS, path="/",
                        httponly=True, samesite="Lax", secure=cookies["secure"])

    def clear_session_cookie(resp):
        resp.delete_cookie(cookies["session"], path="/", httponly=True, samesite="Lax",
                           secure=cookies["secure"])

    # ---- authentication / CSRF gate (runs before every API route) ----------
    @app.before_request
    def gate():
        path = request.path
        if not path.startswith(API + "/"):
            return None
        g.session = None
        if request.method == "GET" and path in PUBLIC_GET:
            g.session = sessions.resolve(request.cookies.get(cookies["session"]))
            return None
        if path in PRE_AUTH:
            if request.method in UNSAFE:
                if not csrf.origin_ok(request.headers.get("Origin")):
                    raise ApiError(403, "csrf_failed", "Request origin is not allowed.")
                token = request.headers.get(HEADER)
                current = sessions.resolve(request.cookies.get(cookies["session"]))
                # Before sign-in: the anonymous context's token. When already signed
                # in (re-login / switching account): the session-bound token.
                if not (csrf.anon_ok(request.cookies.get(cookies["csrf"]), token)
                        or (current is not None and sessions.csrf_ok(current, token))):
                    raise ApiError(403, "csrf_failed",
                                   "Missing or invalid CSRF token. Reload the page and try again.")
            return None
        # everything else requires a valid session
        row = sessions.resolve(request.cookies.get(cookies["session"]))
        if row is None:
            raise ApiError(401, "authentication_required", "Sign in to continue.")
        g.session = row
        if request.method in UNSAFE:
            if not csrf.origin_ok(request.headers.get("Origin")):
                raise ApiError(403, "csrf_failed", "Request origin is not allowed.")
            if not sessions.csrf_ok(row, request.headers.get(HEADER)):
                raise ApiError(403, "csrf_failed",
                               "Missing or invalid CSRF token. Reload the page and try again.")
        return None

    def owner():
        return g.session["user_id"]          # only ever from the validated session

    # ---- errors -------------------------------------------------------------
    @app.errorhandler(ApiError)
    def api_error(e: ApiError):
        resp = _json(e.body(), e.status)
        if e.status == 429 and "retry_after" in e.extra:
            resp.headers["Retry-After"] = str(e.extra["retry_after"])
        return resp

    @app.errorhandler(HTTPException)
    def http_error(e: HTTPException):
        codes = {404: ("record_not_found", "route not found"),
                 405: ("method_not_allowed", "method not allowed for this route"),
                 413: ("invalid_request", f"request body exceeds {limits.MAX_BODY_BYTES} bytes"),
                 400: ("invalid_request", "bad request")}
        code, msg = codes.get(e.code, ("invalid_request", e.name))
        extra = {"limit": limits.MAX_BODY_BYTES} if e.code == 413 else {}
        resp = _error(e.code, code, msg, **extra)
        if e.code == 405 and getattr(e, "valid_methods", None):
            resp.headers["Allow"] = ", ".join(e.valid_methods)
        return resp

    @app.errorhandler(Exception)
    def unexpected(e: Exception):
        log.error("unexpected failure: %s", type(e).__name__)   # no values, no tracebacks to client
        return _error(500, "internal_error", "internal server error")

    # ---- public -------------------------------------------------------------
    @app.get(f"{API}/health")
    def health():
        return _json(svc.health())

    @app.get(f"{API}/auth/csrf")
    def csrf_bootstrap():
        if g.session is not None:            # signed in: refresh the session-bound token
            from server.auth.sessions import digest, new_token
            tok = new_token()
            with db.transaction() as c:
                c.execute("UPDATE sessions SET csrf_hash = ? WHERE id_hash = ?",
                          (digest(tok), g.session["id_hash"]))
            return _json({"csrf_token": tok, "authenticated": True})
        ctx, tok = csrf.bootstrap()
        resp = _json({"csrf_token": tok, "authenticated": False})
        resp.set_cookie(cookies["csrf"], ctx, max_age=3600, path="/", httponly=True,
                        samesite="Lax", secure=cookies["secure"])
        return resp

    @app.post(f"{API}/auth/register")
    def register():
        return _json(auth.register(_body(), request.remote_addr or "?"), 202)

    @app.post(f"{API}/auth/login")
    def login():
        user, sid, tok = auth.login(_body(), request.remote_addr or "?")
        old = request.cookies.get(cookies["session"])
        if old:
            sessions.revoke(old)              # never keep a pre-login session (fixation)
        csrf.consume(request.cookies.get(cookies["csrf"]))
        resp = _json({"user": {"id": user["id"], "username": user["username"]}, "csrf_token": tok})
        set_session_cookie(resp, sid)
        resp.delete_cookie(cookies["csrf"], path="/")
        return resp

    # ---- authenticated account routes ----------------------------------------
    @app.post(f"{API}/auth/logout")
    def logout():
        sessions.revoke(request.cookies.get(cookies["session"]))
        resp = _json({"status": "signed_out"})
        clear_session_cookie(resp)
        return resp

    @app.get(f"{API}/auth/me")
    def me():
        return _json(auth.me(owner()))

    @app.put(f"{API}/auth/password")
    def password():
        sid, tok = auth.change_password(owner(), _body(), request.remote_addr or "?")
        resp = _json({"status": "password_changed", "csrf_token": tok})
        set_session_cookie(resp, sid)
        return resp

    # ---- library routes (all authenticated, all owner-scoped) -------------------
    def resource_routes(kind: str, single: str):
        @app.post(f"{API}/{kind}", endpoint=f"create_{kind}")
        def create():
            rec = svc.create(owner(), kind, _body())
            return _json({single: rec}, 201, rec["revision"])

        @app.get(f"{API}/{kind}", endpoint=f"list_{kind}")
        def list_():
            return _json(svc.list(owner(), kind, request.args))

        @app.get(f"{API}/{kind}/<rid>", endpoint=f"get_{kind}")
        def get(rid):
            rec = svc.get(owner(), kind, rid)
            return _json({single: rec}, 200, rec["revision"])

        @app.put(f"{API}/{kind}/<rid>", endpoint=f"put_{kind}")
        def put(rid):
            body = _body()
            rec = svc.update(owner(), kind, rid, body, request.headers.get("If-Match"))
            return _json({single: rec}, 200, rec["revision"])

        @app.delete(f"{API}/{kind}/<rid>", endpoint=f"delete_{kind}")
        def delete(rid):
            svc.delete(owner(), kind, rid, request.headers.get("If-Match"))
            return Response(status=204)

    resource_routes("programs", "program")
    resource_routes("collections", "collection")

    @app.post(f"{API}/collections/<cid>/cases")
    def add_case(cid):
        body = _body()
        coll = svc.add_case(owner(), cid, body, request.headers.get("If-Match"))
        return _json({"collection": coll}, 201, coll["revision"])

    @app.put(f"{API}/collections/<cid>/cases/<case_id>")
    def put_case(cid, case_id):
        body = _body()
        coll = svc.update_case(owner(), cid, case_id, body, request.headers.get("If-Match"))
        return _json({"collection": coll}, 200, coll["revision"])

    @app.delete(f"{API}/collections/<cid>/cases/<case_id>")
    def delete_case(cid, case_id):
        coll = svc.delete_case(owner(), cid, case_id, request.headers.get("If-Match"))
        return _json({"collection": coll}, 200, coll["revision"])

    # ---- separate Assign07 LAMBDA3 service --------------------------------------
    @app.post("/rpc")
    def rpc():
        if request.mimetype != "application/json":
            return Response("Content-Type must be application/json\n", 415, mimetype="text/plain")
        status, body = rpc_handler(request.get_data(as_text=True))
        if body is None:
            return Response(status=204)
        return Response(json.dumps(body), status, mimetype="application/json")

    # ---- studio pages (public; data needs a session) ---------------------------
    @app.get("/")
    def index():
        return redirect("/studio/")

    @app.get("/signin")
    def signin_page():
        return send_from_directory(STATIC, "signin.html")

    @app.get("/register")
    def register_page():
        return send_from_directory(STATIC, "register.html")

    @app.get("/studio/")
    def studio_page():
        return send_from_directory(STATIC, "index.html")

    @app.get("/studio/<path:name>")
    def studio_asset(name):
        return send_from_directory(STATIC, name)

    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8001
    application = create_app()
    print(f"LAMBDA-studio: {application.config['ORIGIN']}/  database: {application.config['DB'].path}")
    application.run(host="127.0.0.1", port=port, threaded=True)
