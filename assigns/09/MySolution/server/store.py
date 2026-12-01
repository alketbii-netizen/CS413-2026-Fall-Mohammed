"""Storage layer: a small replaceable interface and the in-memory backend.

The store holds plain dicts and knows nothing about HTTP or business rules.
``transaction()`` gives the service exclusive access so a check-then-write
sequence is atomic. Data lives only in this process.
"""
from __future__ import annotations

import copy
import threading
from abc import ABC, abstractmethod
from contextlib import contextmanager
from itertools import count


class Store(ABC):
    """Kinds are 'programs' and 'collections'; records are dicts with 'id'."""

    @abstractmethod
    @contextmanager
    def transaction(self): ...

    @abstractmethod
    def get(self, kind: str, rid: str) -> dict | None: ...

    @abstractmethod
    def put(self, kind: str, record: dict) -> None: ...

    @abstractmethod
    def delete(self, kind: str, rid: str) -> None: ...

    @abstractmethod
    def all(self, kind: str) -> list[dict]: ...

    @abstractmethod
    def count(self, kind: str) -> int: ...


class InMemoryStore(Store):
    def __init__(self):
        self._lock = threading.RLock()
        self._data: dict[str, dict[str, dict]] = {"programs": {}, "collections": {}}
        self._seq = count(1)
        self._order: dict[str, int] = {}

    @contextmanager
    def transaction(self):
        with self._lock:
            yield self

    def get(self, kind, rid):
        with self._lock:
            r = self._data[kind].get(rid)
            return copy.deepcopy(r) if r is not None else None

    def put(self, kind, record):
        with self._lock:
            rid = record["id"]
            if rid not in self._order:
                self._order[rid] = next(self._seq)
            self._data[kind][rid] = copy.deepcopy(record)

    def delete(self, kind, rid):
        with self._lock:
            self._data[kind].pop(rid, None)
            self._order.pop(rid, None)

    def all(self, kind):
        """Deep copies in creation order (stable sequence number, then id)."""
        with self._lock:
            recs = sorted(self._data[kind].values(),
                          key=lambda r: (self._order[r["id"]], r["id"]))
            return copy.deepcopy(recs)

    def count(self, kind):
        with self._lock:
            return len(self._data[kind])
