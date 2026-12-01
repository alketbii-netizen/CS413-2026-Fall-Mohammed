"""Starts the real Assign07 LAMBDA3 JSON-RPC service with CORS for the studio.

Run from assigns/09/:   python MySolution/lambda_service.py   -> http://127.0.0.1:8000/rpc
The database service never imports LAMBDA3; only this launcher does.
"""
from __future__ import annotations

import sys
from pathlib import Path

A7 = Path(__file__).resolve().parent.parent.parent / "07" / "MySolution"
if str(A7) not in sys.path:
    sys.path.insert(0, str(A7))

from flask import Response, request  # noqa: E402

from app import create_app as create_lambda_app  # noqa: E402  (Assign07 app.py)


def create_app():
    app = create_lambda_app()

    @app.before_request
    def preflight():
        if request.method == "OPTIONS":
            return Response(status=204)

    @app.after_request
    def cors(resp):
        resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
        resp.headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
        return resp

    return app


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    create_app().run(host="127.0.0.1", port=port, threaded=True)
