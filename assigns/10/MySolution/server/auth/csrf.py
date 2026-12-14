"""CSRF protection: synchronizer tokens plus an exact Origin check.

Before sign-in, ``GET /api/v1/auth/csrf`` creates an anonymous context: a
random context ID in an HttpOnly cookie (``studio_csrf``) and a token returned
in the JSON body. Only hashes are stored. After sign-in or a password change
the token is bound to the session row instead, so tokens from the anonymous
context (or an earlier session) no longer work. Every unsafe request must
carry ``X-CSRF-Token`` and an ``Origin`` equal to the configured origin.
"""
from __future__ import annotations

import secrets
import time

from .sessions import digest, new_token

CONTEXT_COOKIE = "studio_csrf"
CONTEXT_TTL = 60 * 60
HEADER = "X-CSRF-Token"


class CsrfManager:
    def __init__(self, db, origin: str, clock=time.time):
        self.db, self.origin, self.clock = db, origin.rstrip("/"), clock

    def origin_ok(self, origin_header) -> bool:
        return isinstance(origin_header, str) and origin_header.rstrip("/") == self.origin

    def bootstrap(self) -> tuple[str, str]:
        """New anonymous context. Returns (context_id for cookie, token for body)."""
        ctx, tok = new_token(), new_token()
        now = self.clock()
        with self.db.transaction() as c:
            c.execute("DELETE FROM csrf_contexts WHERE expires_at < ?", (now,))
            c.execute("INSERT INTO csrf_contexts (id_hash, token_hash, expires_at) VALUES (?,?,?)",
                      (digest(ctx), digest(tok), now + CONTEXT_TTL))
        return ctx, tok

    def anon_ok(self, ctx, token) -> bool:
        if not isinstance(ctx, str) or not isinstance(token, str):
            return False
        rows = self.db.query("SELECT token_hash, expires_at FROM csrf_contexts WHERE id_hash = ?",
                             (digest(ctx),))
        if not rows or rows[0]["expires_at"] < self.clock():
            return False
        return secrets.compare_digest(rows[0]["token_hash"], digest(token))

    def consume(self, ctx) -> None:
        if isinstance(ctx, str):
            with self.db.transaction() as c:
                c.execute("DELETE FROM csrf_contexts WHERE id_hash = ?", (digest(ctx),))
