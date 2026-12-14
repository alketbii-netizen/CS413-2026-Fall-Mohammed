"""Account operations: register, login, logout, me, password change.

Kept separate from HTTP routes and from the library store. Errors are
ApiError values with generic messages: registration never says whether a
username exists, and every sign-in failure (unknown user, wrong password,
malformed verifier) returns the same 401 body.
"""
from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timezone

from ..errors import ApiError, invalid
from . import passwords as P

log = logging.getLogger("studio_auth")
USERNAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{2,31}")
GENERIC_REGISTER = {"status": "accepted",
                    "message": "If the username is available, the account was created. Try signing in."}


def bad_credentials():
    return ApiError(401, "invalid_credentials", "Username or password is incorrect.")


def rate_limited(wait):
    return ApiError(429, "rate_limited", "Too many attempts. Wait and try again.", retry_after=wait)


def norm_username(raw) -> str:
    if not isinstance(raw, str):
        raise invalid("username must be a string", field="username")
    name = raw.strip()
    if not USERNAME_RE.fullmatch(name):
        raise invalid("username must be 3-32 letters, digits, '_' or '-', starting with a letter or digit",
                      field="username")
    return name


def _fields(body, allowed):
    if not isinstance(body, dict):
        raise invalid("request body must be a JSON object")
    extra = set(body) - set(allowed)
    if extra:
        raise invalid(f"unknown field: {sorted(extra)[0]}", field=sorted(extra)[0])
    return body


class AuthService:
    def __init__(self, db, sessions, limiter):
        self.db, self.sessions, self.limiter = db, sessions, limiter

    def _throttle_ip(self, ip):
        wait = self.limiter.check_ip(ip)
        if wait:
            raise rate_limited(wait)

    def register(self, body, ip):
        self._throttle_ip(ip)
        body = _fields(body, ("username", "password"))
        name = norm_username(body.get("username"))
        try:
            pw = P.check_policy(body.get("password"), name)
        except P.PolicyError as e:
            raise invalid(str(e), field="password")
        verifier = P.hash_password(pw)
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self.db.transaction() as c:
            exists = c.execute("SELECT 1 FROM users WHERE username_norm = ?",
                               (name.casefold(),)).fetchone()
            if not exists:
                c.execute("INSERT INTO users (id, username, username_norm, password_hash, created_at) "
                          "VALUES (?,?,?,?,?)", (uuid.uuid4().hex, name, name.casefold(), verifier, ts))
        log.info("registration request processed")       # no username/password in logs
        return GENERIC_REGISTER

    def login(self, body, ip):
        self._throttle_ip(ip)
        body = _fields(body, ("username", "password"))
        raw_name, pw = body.get("username"), body.get("password")
        if not isinstance(raw_name, str) or not isinstance(pw, str) or len(pw) > P.MAX_LEN * 4:
            raise bad_credentials()
        key = raw_name.strip().casefold()
        wait = self.limiter.account_wait(key)
        if wait:
            raise rate_limited(wait)
        rows = self.db.query("SELECT * FROM users WHERE username_norm = ?", (key,))
        if not rows:
            P.dummy_verify(pw)                             # equalize timing
            self.limiter.failure(key)
            raise bad_credentials()
        user = rows[0]
        ok, rehash = P.verify(user["password_hash"], pw)
        if not ok:
            self.limiter.failure(key)
            raise bad_credentials()
        self.limiter.success(key)
        if rehash:                                         # upgrade old parameters
            with self.db.transaction() as c:
                c.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                          (P.hash_password(pw), user["id"]))
        sid, csrf = self.sessions.create(user["id"])       # always a fresh ID
        return user, sid, csrf

    def me(self, user_id):
        row = self.db.query("SELECT id, username FROM users WHERE id = ?", (user_id,))[0]
        return {"user": {"id": row["id"], "username": row["username"]}}

    def change_password(self, user_id, body, ip):
        self._throttle_ip(ip)
        body = _fields(body, ("current_password", "new_password"))
        row = self.db.query("SELECT * FROM users WHERE id = ?", (user_id,))[0]
        key = row["username_norm"]
        wait = self.limiter.account_wait(key)
        if wait:
            raise rate_limited(wait)
        cur = body.get("current_password")
        if not isinstance(cur, str) or not P.verify(row["password_hash"], cur)[0]:
            self.limiter.failure(key)
            raise ApiError(403, "invalid_credentials", "Current password is incorrect.")
        try:
            new = P.check_policy(body.get("new_password"), row["username"])
        except P.PolicyError as e:
            raise invalid(str(e), field="new_password")
        verifier = P.hash_password(new)
        with self.db.transaction() as c:
            c.execute("UPDATE users SET password_hash = ? WHERE id = ?", (verifier, user_id))
            c.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (user_id,))  # all sessions
        self.limiter.success(key)
        return self.sessions.create(user_id)              # rotated current session + CSRF token
