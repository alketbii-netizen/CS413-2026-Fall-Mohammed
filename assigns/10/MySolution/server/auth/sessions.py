"""Server-side sessions: opaque 256-bit IDs, only SHA-256 verifiers stored.

Session IDs come from ``secrets.token_urlsafe(32)``; the database keeps
sha256(id) plus account ID, CSRF-token hash, creation/last-activity/expiry
times and a revoked flag. Sessions are durable and survive a restart until
their idle (30 min) or absolute (12 h) lifetime ends.
"""
from __future__ import annotations

import hashlib
import secrets
import time

IDLE_SECONDS = 30 * 60
ABSOLUTE_SECONDS = 12 * 60 * 60


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


class SessionManager:
    def __init__(self, db, clock=time.time):
        self.db, self.clock = db, clock

    def create(self, user_id: str) -> tuple[str, str]:
        """New session (rotation = always a fresh ID). Returns (session_id, csrf_token)."""
        sid, csrf = new_token(), new_token()
        now = self.clock()
        with self.db.transaction() as c:
            c.execute("DELETE FROM sessions WHERE expires_at < ? OR revoked = 1", (now,))
            c.execute("INSERT INTO sessions (id_hash, user_id, csrf_hash, created_at, last_seen, "
                      "expires_at, revoked) VALUES (?,?,?,?,?,?,0)",
                      (digest(sid), user_id, digest(csrf), now, now, now + ABSOLUTE_SECONDS))
        return sid, csrf

    def resolve(self, sid: str | None):
        """Return the session row for a valid session, else None (and touch it)."""
        if not sid or not isinstance(sid, str) or len(sid) > 128:
            return None
        h = digest(sid)
        now = self.clock()
        with self.db.transaction() as c:
            row = c.execute("SELECT * FROM sessions WHERE id_hash = ?", (h,)).fetchone()
            if row is None or row["revoked"]:
                return None
            if now >= row["expires_at"] or now - row["last_seen"] >= IDLE_SECONDS:
                c.execute("UPDATE sessions SET revoked = 1 WHERE id_hash = ?", (h,))
                return None
            c.execute("UPDATE sessions SET last_seen = ? WHERE id_hash = ?", (now, h))
            return dict(row)

    def revoke(self, sid: str) -> None:
        with self.db.transaction() as c:
            c.execute("UPDATE sessions SET revoked = 1 WHERE id_hash = ?", (digest(sid),))

    def revoke_all(self, user_id: str) -> None:
        with self.db.transaction() as c:
            c.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (user_id,))

    def csrf_ok(self, session_row, token) -> bool:
        return isinstance(token, str) and secrets.compare_digest(session_row["csrf_hash"], digest(token))
