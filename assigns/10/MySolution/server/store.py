"""Storage layer: a small replaceable interface and the durable SQLite backend.

Every method takes the verified ``owner`` (account ID from the session) and
only ever touches that owner's rows. Kinds are 'programs' and 'collections';
records are plain dicts with the Assign09 representation. Writes must run
inside ``transaction()``; all SQL is parameterized.
"""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from contextlib import contextmanager

from .storage.db import Database

KINDS = ("programs", "collections")


class Store(ABC):
    @abstractmethod
    @contextmanager
    def transaction(self): ...

    @abstractmethod
    def get(self, kind: str, owner: str, rid: str) -> dict | None: ...

    @abstractmethod
    def put(self, kind: str, owner: str, record: dict) -> None: ...

    @abstractmethod
    def delete(self, kind: str, owner: str, rid: str) -> None: ...

    @abstractmethod
    def all(self, kind: str, owner: str) -> list[dict]: ...

    @abstractmethod
    def count(self, kind: str, owner: str) -> int: ...


class SqliteStore(Store):
    def __init__(self, db: Database):
        self.db = db

    @contextmanager
    def transaction(self):
        with self.db.transaction() as conn:
            yield conn

    # ---- reading -----------------------------------------------------------
    def _cases(self, cid):
        rows = self.db.query(
            "SELECT id, name, source, expected_json, description FROM cases "
            "WHERE collection_id = ? ORDER BY position", (cid,))
        return [{"id": r["id"], "name": r["name"], "source": r["source"],
                 "expected": json.loads(r["expected_json"]), "description": r["description"]}
                for r in rows]

    def _rec(self, kind, r):
        rec = {"id": r["id"], "name": r["name"]}
        if kind == "programs":
            rec["source"] = r["source"]
        rec.update(description=r["description"], created_at=r["created_at"],
                   updated_at=r["updated_at"], revision=r["revision"])
        if kind == "collections":
            rec["cases"] = self._cases(r["id"])
        return rec

    def get(self, kind, owner, rid):
        assert kind in KINDS
        rows = self.db.query(f"SELECT * FROM {kind} WHERE id = ? AND owner_id = ?", (rid, owner))
        return self._rec(kind, rows[0]) if rows else None

    def all(self, kind, owner):
        assert kind in KINDS
        with self.db.lock:
            rows = self.db.query(f"SELECT * FROM {kind} WHERE owner_id = ? ORDER BY seq, id", (owner,))
            return [self._rec(kind, r) for r in rows]

    def count(self, kind, owner):
        assert kind in KINDS
        return self.db.query(f"SELECT COUNT(*) FROM {kind} WHERE owner_id = ?", (owner,))[0][0]

    # ---- writing (inside transaction) ----------------------------------------
    def put(self, kind, owner, record):
        assert kind in KINDS
        with self.db.transaction() as c:
            exists = c.execute(f"SELECT 1 FROM {kind} WHERE id = ? AND owner_id = ?",
                               (record["id"], owner)).fetchone()
            name_norm = record["name"]
            if kind == "programs":
                vals = (record["name"], name_norm, record["source"], record["description"],
                        record["updated_at"], record["revision"])
                if exists:
                    c.execute("UPDATE programs SET name=?, name_norm=?, source=?, description=?, "
                              "updated_at=?, revision=? WHERE id=? AND owner_id=?",
                              vals + (record["id"], owner))
                else:
                    seq = c.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM programs").fetchone()[0]
                    c.execute("INSERT INTO programs (id, owner_id, name, name_norm, source, description, "
                              "created_at, updated_at, revision, seq) VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (record["id"], owner, record["name"], name_norm, record["source"],
                               record["description"], record["created_at"], record["updated_at"],
                               record["revision"], seq))
                return
            vals = (record["name"], name_norm, record["description"], record["updated_at"], record["revision"])
            if exists:
                c.execute("UPDATE collections SET name=?, name_norm=?, description=?, updated_at=?, "
                          "revision=? WHERE id=? AND owner_id=?", vals + (record["id"], owner))
            else:
                seq = c.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM collections").fetchone()[0]
                c.execute("INSERT INTO collections (id, owner_id, name, name_norm, description, "
                          "created_at, updated_at, revision, seq) VALUES (?,?,?,?,?,?,?,?,?)",
                          (record["id"], owner, record["name"], name_norm, record["description"],
                           record["created_at"], record["updated_at"], record["revision"], seq))
            # Replace the ordered case list as part of the same transaction.
            c.execute("DELETE FROM cases WHERE collection_id = ?", (record["id"],))
            for pos, k in enumerate(record.get("cases", [])):
                c.execute("INSERT INTO cases (id, collection_id, position, name, name_norm, source, "
                          "expected_json, description) VALUES (?,?,?,?,?,?,?,?)",
                          (k["id"], record["id"], pos, k["name"], k["name"], k["source"],
                           json.dumps(k["expected"], separators=(",", ":")), k["description"]))

    def delete(self, kind, owner, rid):
        assert kind in KINDS
        with self.db.transaction() as c:
            # ON DELETE CASCADE removes a collection's cases in the same transaction.
            c.execute(f"DELETE FROM {kind} WHERE id = ? AND owner_id = ?", (rid, owner))
