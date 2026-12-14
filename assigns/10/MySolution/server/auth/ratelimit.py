"""In-memory throttling for register, login and password change.

* Per account (normalized username): after 5 failures inside 15 minutes the
  account key is locked for 30 s, doubling per further failure up to 15 min.
  Failures older than the window are forgotten, so an attacker can never
  lock a victim out permanently; a success clears the counter.
* Per client address: at most 30 attempts per minute across these routes.
State is process-local and resets on restart (documented).
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

ACCOUNT_FAILURES, ACCOUNT_WINDOW = 5, 15 * 60
LOCK_BASE, LOCK_MAX = 30, 15 * 60
IP_ATTEMPTS, IP_WINDOW = 30, 60


class RateLimiter:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._fail = defaultdict(deque)
        self._lock_until = {}
        self._ip = defaultdict(deque)
        self._mutex = threading.Lock()

    def _trim(self, q, window, now):
        while q and now - q[0] > window:
            q.popleft()

    def check_ip(self, ip: str) -> int:
        """Record an attempt; return seconds to wait (0 = allowed)."""
        now = self.clock()
        with self._mutex:
            q = self._ip[ip]
            self._trim(q, IP_WINDOW, now)
            if len(q) >= IP_ATTEMPTS:
                return int(IP_WINDOW - (now - q[0])) + 1
            q.append(now)
            return 0

    def account_wait(self, key: str) -> int:
        now = self.clock()
        with self._mutex:
            until = self._lock_until.get(key, 0)
            return int(until - now) + 1 if until > now else 0

    def failure(self, key: str) -> None:
        now = self.clock()
        with self._mutex:
            q = self._fail[key]
            self._trim(q, ACCOUNT_WINDOW, now)
            q.append(now)
            if len(q) >= ACCOUNT_FAILURES:
                lock = min(LOCK_BASE * 2 ** (len(q) - ACCOUNT_FAILURES), LOCK_MAX)
                self._lock_until[key] = now + lock

    def success(self, key: str) -> None:
        with self._mutex:
            self._fail.pop(key, None)
            self._lock_until.pop(key, None)
