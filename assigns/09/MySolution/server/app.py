"""HTTP layer: thin Flask routes for the LAMBDA-studio database service.

Run from assigns/09/:   python MySolution/server/app.py   -> http://127.0.0.1:8001/
Data is kept only in process memory and is cleared when this process stops.
"""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flask import Flask, Response, request, send_from_directory  # noqa: E402
from werkzeug.exceptions import HTTPException  # noqa: E402

from server import limits  # noqa: E402
from server.errors import ApiError, invalid  # noqa: E402
from server.service import Service  # noqa: E402
from server.store import InMemoryStore  # noqa: E402

log = logging.getLogger("studio_db")
STATIC = ROOT / "static"
API = "/api/v1"


def _json(body, status=200, etag=None):
    resp = Response(json.dumps(body), status, mimetype="application/json")
    if etag is not None:
        resp.headers["ETag"] = f'"{etag}"'
    return resp


def _error(status, code, message, **extra):
    return _json({"error": {"code": code, "message": message, **extra}}, status)


def _body():
    if request.mimetype != "application/json":
        raise ApiError(415, "unsupported_media_type", "Content-Type must be application/json")
    raw = request.get_data(cache=False)
    try:
        return json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise invalid("malformed JSON body")


def create_app(service: Service | None = None) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = limits.MAX_BODY_BYTES
    svc = service if service is not None else Service(InMemoryStore())
    app.config["SERVICE"] = svc

    # ---- errors -----------------------------------------------------------
    @app.errorhandler(ApiError)
    def api_error(e: ApiError):
        return _json(e.body(), e.status)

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
        log.exception("unexpected failure")
        return _error(500, "internal_error", "internal server error")

    # ---- routes -----------------------------------------------------------
    @app.get(f"{API}/health")
    def health():
        return _json(svc.health())

    def resource_routes(kind: str, single: str):
        @app.post(f"{API}/{kind}", endpoint=f"create_{kind}")
        def create():
            rec = svc.create(kind, _body())
            return _json({single: rec}, 201, rec["revision"])

        @app.get(f"{API}/{kind}", endpoint=f"list_{kind}")
        def list_():
            return _json(svc.list(kind, request.args))

        @app.get(f"{API}/{kind}/<rid>", endpoint=f"get_{kind}")
        def get(rid):
            rec = svc.get(kind, rid)
            return _json({single: rec}, 200, rec["revision"])

        @app.put(f"{API}/{kind}/<rid>", endpoint=f"put_{kind}")
        def put(rid):
            body = _body()
            rec = svc.update(kind, rid, body, request.headers.get("If-Match"))
            return _json({single: rec}, 200, rec["revision"])

        @app.delete(f"{API}/{kind}/<rid>", endpoint=f"delete_{kind}")
        def delete(rid):
            svc.delete(kind, rid, request.headers.get("If-Match"))
            return Response(status=204)

    resource_routes("programs", "program")
    resource_routes("collections", "collection")

    @app.post(f"{API}/collections/<cid>/cases")
    def add_case(cid):
        body = _body()
        coll = svc.add_case(cid, body, request.headers.get("If-Match"))
        return _json({"collection": coll}, 201, coll["revision"])

    @app.put(f"{API}/collections/<cid>/cases/<case_id>")
    def put_case(cid, case_id):
        body = _body()
        coll = svc.update_case(cid, case_id, body, request.headers.get("If-Match"))
        return _json({"collection": coll}, 200, coll["revision"])

    @app.delete(f"{API}/collections/<cid>/cases/<case_id>")
    def delete_case(cid, case_id):
        coll = svc.delete_case(cid, case_id, request.headers.get("If-Match"))
        return _json({"collection": coll}, 200, coll["revision"])

    # ---- studio client ----------------------------------------------------
    @app.get("/")
    def index():
        return send_from_directory(STATIC, "index.html")

    @app.get("/static/<path:name>")
    def static_file(name):
        return send_from_directory(STATIC, name)

    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8001
    print("NOTE: all data is kept in memory and is lost when this process stops.")
    create_app().run(host="127.0.0.1", port=port, threaded=True)
