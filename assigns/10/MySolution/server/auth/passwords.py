"""Password policy and Argon2id verifiers (argon2-cffi; no custom hashing).

Policy: NFC-normalized, 15..256 Unicode code points, any printable characters
or spaces, no composition rules, rejected if on the blocklist or if it
contains the username. The encoded Argon2 string stores algorithm, version and
parameters, so ``needs_rehash`` can upgrade old verifiers after a login.
"""
from __future__ import annotations

import os
import unicodedata
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MIN_LEN, MAX_LEN = 15, 256
# Production parameters: Argon2id, 19 MiB, 2 iterations, 1 lane (OWASP minimum).
TIME_COST, MEMORY_KIB, PARALLELISM = 2, 19 * 1024, 1


def _hasher() -> PasswordHasher:
    # TEST-ONLY: STUDIO_TEST_FAST_HASH=1 lowers the cost so the unit-test
    # suite runs quickly. Never set it outside tests (see README).
    if os.environ.get("STUDIO_TEST_FAST_HASH") == "1":
        return PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1)
    return PasswordHasher(time_cost=TIME_COST, memory_cost=MEMORY_KIB, parallelism=PARALLELISM)


_BLOCK = {line.strip().casefold() for line in
          (Path(__file__).with_name("blocklist.txt")).read_text(encoding="utf-8").splitlines()
          if line.strip() and not line.startswith("#")}


class PolicyError(ValueError):
    pass


def normalize(password: str) -> str:
    return unicodedata.normalize("NFC", password)


def check_policy(password, username: str = "") -> str:
    if not isinstance(password, str):
        raise PolicyError("password must be a string")
    if len(password) > MAX_LEN * 4:                   # cheap bound before normalizing
        raise PolicyError(f"password must be at most {MAX_LEN} characters")
    pw = normalize(password)
    if len(pw) > MAX_LEN:
        raise PolicyError(f"password must be at most {MAX_LEN} characters")
    if len(pw) < MIN_LEN:
        raise PolicyError(f"password must be at least {MIN_LEN} characters; a passphrase of "
                          "several words works well")
    if any(unicodedata.category(ch) == "Cc" for ch in pw):
        raise PolicyError("password may not contain control characters")
    folded = pw.casefold()
    if folded in _BLOCK or folded.strip() in _BLOCK:
        raise PolicyError("this password is too common or easy to guess; choose a different passphrase")
    if username and username.casefold() in folded:
        raise PolicyError("password must not contain your username")
    for word in ("lambda-studio", "lambdastudio", "cs413"):
        if folded.replace(" ", "") in {word * 2, word + "password", "password" + word}:
            raise PolicyError("this password is too easy to guess; choose a different passphrase")
    return pw


def hash_password(password: str) -> str:
    return _hasher().hash(normalize(password))


_DUMMY = None


def dummy_verify(password: str) -> None:
    """Spend the same effort as a real verify (unknown usernames)."""
    global _DUMMY
    if _DUMMY is None:
        _DUMMY = _hasher().hash("dummy-password-for-timing-only")
    try:
        _hasher().verify(_DUMMY, normalize(password))
    except Exception:
        pass


def verify(stored: str, password: str) -> tuple[bool, bool]:
    """Return (ok, needs_rehash). Fails closed on any malformed/unsupported data."""
    try:
        if not isinstance(stored, str) or not stored.startswith("$argon2id$"):
            return False, False
        h = _hasher()
        h.verify(stored, normalize(password))
        return True, h.check_needs_rehash(stored)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False, False
    except Exception:
        return False, False
