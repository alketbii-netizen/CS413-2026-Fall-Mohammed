"""Business rules: uniqueness, revisions, preconditions, capacity, paging.

Every mutation runs inside ``store.transaction()`` so the existence check,
precondition check, validation of business rules and write happen as one
atomic step. Order of checks for conditional mutations (see API.md):
404 missing record -> 428 missing If-Match -> 400 malformed If-Match / body
-> 409 stale revision -> 409 duplicate name / capacity.
"""
from __future__ import annotations

import base64
import binascii
import json
import threading
import time
import uuid
from collections import OrderedDict
from datetime import datetime, timezone

from . import limits as L
from . import validation as V
from .errors import ApiError, invalid, not_found
from .store import Store

KIND_LABEL = {"programs": "program", "collections": "collection"}


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def new_id() -> str:
    return uuid.uuid4().hex


class Service:
    def __init__(self, store: Store, clock=time.monotonic):
        self.store = store
        self._clock = clock
        self._snapshots: OrderedDict[str, tuple[str, str, float, list[dict]]] = OrderedDict()
        self._snap_lock = threading.Lock()

    # ---- helpers ----------------------------------------------------------
    def _existing(self, kind, owner, rid):
        rec = self.store.get(kind, owner, rid)
        if rec is None:
            raise not_found(KIND_LABEL[kind])
        return rec

    @staticmethod
    def _precondition(rec, header):
        if header is None:
            raise ApiError(428, "precondition_required",
                           "If-Match header with the current revision is required",
                           current_revision=rec["revision"])
        rev = V.if_match(header)
        return rev

    @staticmethod
    def _check_revision(rec, rev):
        if rev != rec["revision"]:
            raise ApiError(409, "revision_conflict",
                           f"record is at revision {rec['revision']}, not {rev}",
                           current_revision=rec["revision"])

    def _unique(self, kind, owner, name, exclude=None):
        for r in self.store.all(kind, owner):
            if r["name"] == name and r["id"] != exclude:
                raise ApiError(409, "duplicate_name",
                               f"a {KIND_LABEL[kind]} named '{name}' already exists", field="name")

    @staticmethod
    def _unique_case(coll, name, exclude=None):
        for c in coll["cases"]:
            if c["name"] == name and c["id"] != exclude:
                raise ApiError(409, "duplicate_name",
                               f"a case named '{name}' already exists in this collection",
                               field="name")

    def _capacity(self, kind, owner):
        cap = L.MAX_PROGRAMS if kind == "programs" else L.MAX_COLLECTIONS
        if self.store.count(kind, owner) >= cap:      # per-account limit
            raise ApiError(409, "capacity_limit", f"at most {cap} {kind} may be stored per account",
                           limit=cap)

    @staticmethod
    def _bump(rec):
        rec["revision"] += 1
        rec["updated_at"] = now_iso()

    # ---- health -----------------------------------------------------------
    @staticmethod
    def health():
        return {"status": "ok", "version": "1.0"}

    # ---- programs / collections (shared shape) ------------------------------
    def create(self, owner, kind, body):
        fields = V.program_body(body) if kind == "programs" else V.collection_body(body)
        with self.store.transaction():
            self._capacity(kind, owner)
            self._unique(kind, owner, fields["name"])
            ts = now_iso()
            rec = {"id": new_id(), **fields, "created_at": ts, "updated_at": ts, "revision": 1}
            if kind == "collections":
                rec["cases"] = []
            self.store.put(kind, owner, rec)
            return rec

    def get(self, owner, kind, rid):
        return self._existing(kind, owner, rid)

    def update(self, owner, kind, rid, body, if_match):
        with self.store.transaction():
            rec = self._existing(kind, owner, rid)
            rev = self._precondition(rec, if_match)
            fields = V.program_body(body) if kind == "programs" else V.collection_body(body)
            self._check_revision(rec, rev)
            self._unique(kind, owner, fields["name"], exclude=rid)
            rec.update(fields)              # collections: metadata only, cases untouched
            self._bump(rec)
            self.store.put(kind, owner, rec)
            return rec

    def delete(self, owner, kind, rid, if_match):
        with self.store.transaction():
            rec = self._existing(kind, owner, rid)
            rev = self._precondition(rec, if_match)
            self._check_revision(rec, rev)
            self.store.delete(kind, owner, rid)    # a collection's cases go with it

    # ---- cases ------------------------------------------------------------
    def add_case(self, owner, cid, body, if_match):
        with self.store.transaction():
            coll = self._existing("collections", owner, cid)
            rev = self._precondition(coll, if_match)
            fields = V.case_body(body)
            self._check_revision(coll, rev)
            if len(coll["cases"]) >= L.MAX_CASES:
                raise ApiError(409, "capacity_limit",
                               f"a collection holds at most {L.MAX_CASES} cases", limit=L.MAX_CASES)
            self._unique_case(coll, fields["name"])
            coll["cases"].append({"id": new_id(), **fields})
            self._bump(coll)
            self.store.put("collections", owner, coll)
            return coll

    def _case_index(self, coll, case_id):
        for i, c in enumerate(coll["cases"]):
            if c["id"] == case_id:
                return i
        raise not_found("case")

    def update_case(self, owner, cid, case_id, body, if_match):
        with self.store.transaction():
            coll = self._existing("collections", owner, cid)
            i = self._case_index(coll, case_id)
            rev = self._precondition(coll, if_match)
            fields = V.case_body(body)
            self._check_revision(coll, rev)
            self._unique_case(coll, fields["name"], exclude=case_id)
            coll["cases"][i] = {"id": case_id, **fields}   # same id, same position
            self._bump(coll)
            self.store.put("collections", owner, coll)
            return coll

    def delete_case(self, owner, cid, case_id, if_match):
        with self.store.transaction():
            coll = self._existing("collections", owner, cid)
            i = self._case_index(coll, case_id)
            rev = self._precondition(coll, if_match)
            self._check_revision(coll, rev)
            del coll["cases"][i]
            self._bump(coll)
            self.store.put("collections", owner, coll)
            return coll

    # ---- snapshot pagination ----------------------------------------------
    def _sweep(self):
        now = self._clock()
        for tok in [t for t, (_, _, ts, _) in self._snapshots.items()
                    if now - ts > L.SNAPSHOT_TTL_SECONDS]:
            del self._snapshots[tok]

    @staticmethod
    def _encode(token, offset):
        raw = json.dumps({"t": token, "o": offset}, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    @staticmethod
    def _decode(cursor):
        try:
            pad = "=" * (-len(cursor) % 4)
            data = json.loads(base64.urlsafe_b64decode(cursor + pad))
            tok, off = data["t"], data["o"]
            if not isinstance(tok, str) or type(off) is not int or off < 0 or len(data) != 2:
                raise ValueError
            return tok, off
        except (ValueError, KeyError, TypeError, binascii.Error, UnicodeDecodeError):
            raise invalid("invalid or expired cursor", parameter="cursor")

    def list(self, owner, kind, args):
        limit, cursor = V.page_params(args)
        with self._snap_lock:
            self._sweep()
            if cursor is None:
                items = self.store.all(kind, owner)   # copied snapshot of this owner's rows
                token = uuid.uuid4().hex
                self._snapshots[token] = (owner, kind, self._clock(), items)
                while len(self._snapshots) > L.MAX_SNAPSHOTS:
                    self._snapshots.popitem(last=False)
                offset = 0
            else:
                token, offset = self._decode(cursor)
                snap = self._snapshots.get(token)
                # A cursor is bound to the account that created it; another
                # account (or a restarted process) gets the same 400.
                if snap is None or snap[0] != owner or snap[1] != kind or offset > len(snap[3]):
                    raise invalid("invalid or expired cursor", parameter="cursor")
                items = snap[3]
                self._snapshots[token] = (owner, kind, self._clock(), items)   # refresh lifetime
                self._snapshots.move_to_end(token)
            page = items[offset:offset + limit]
            end = offset + len(page)
            nxt = self._encode(token, end) if end < len(items) else None
            return {"items": page, "next_cursor": nxt}
