"""SQLite connection, durability settings and transactions.

One connection per Database object, serialised by an RLock (single-process
service). Every mutation runs in ``transaction()``: BEGIN IMMEDIATE ... COMMIT,
or ROLLBACK on any exception, so callers see all of a mutation or none of it.
A successful HTTP response is only produced after COMMIT returns.
"""
from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

from .migrations import migrate

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "data" / "studio.db"


def db_path() -> Path:
    return Path(os.environ.get("STUDIO_DB") or DEFAULT_PATH)


def connect(path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), isolation_level=None, check_same_thread=False, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")      # every connection
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = FULL")     # fsync on every commit
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


class Database:
    def __init__(self, path=None):
        self.path = Path(path) if path else db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = connect(self.path)
        self.lock = threading.RLock()
        self._depth = 0
        with self.lock:
            self.version = migrate(self.conn)

    @contextmanager
    def transaction(self):
        with self.lock:
            if self._depth:                 # nested: join the outer transaction
                self._depth += 1
                try:
                    yield self.conn
                finally:
                    self._depth -= 1
                return
            self.conn.execute("BEGIN IMMEDIATE")
            self._depth = 1
            try:
                yield self.conn
                self.conn.execute("COMMIT")
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            finally:
                self._depth = 0

    def query(self, sql, params=()):
        with self.lock:
            return self.conn.execute(sql, params).fetchall()

    def close(self):
        with self.lock:
            self.conn.close()


def integrity_ok(conn) -> tuple[bool, list[str]]:
    problems = [r[0] for r in conn.execute("PRAGMA integrity_check").fetchall() if r[0] != "ok"]
    problems += [f"foreign key violation in {r[0]}" for r in conn.execute("PRAGMA foreign_key_check").fetchall()]
    return (not problems), problems
