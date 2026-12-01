"""Request and parameter validation. Pure functions; raise ApiError(400)."""
from __future__ import annotations

import re

from . import limits as L
from .errors import invalid

_ETAG = re.compile(r'^"([1-9][0-9]{0,17})"$')


def _obj(body) -> dict:
    if not isinstance(body, dict):
        raise invalid("request body must be a JSON object")
    return body


def _only(body: dict, allowed: tuple[str, ...]) -> None:
    extra = sorted(set(body) - set(allowed))
    if extra:
        raise invalid(f"unknown field '{extra[0]}'", field=extra[0])


def _required_str(body: dict, field: str, maximum: int, trim: bool = False) -> str:
    if field not in body:
        raise invalid(f"'{field}' is required", field=field)
    v = body[field]
    if not isinstance(v, str):
        raise invalid(f"'{field}' must be a string", field=field)
    if trim:
        v = v.strip()
    if not v.strip():
        raise invalid(f"'{field}' must not be blank", field=field)
    if len(v) > maximum:
        raise invalid(f"'{field}' exceeds {maximum} characters", field=field, limit=maximum)
    return v


def _description(body: dict) -> str:
    v = body.get("description", "")
    if not isinstance(v, str):
        raise invalid("'description' must be a string", field="description")
    if len(v) > L.MAX_DESCRIPTION:
        raise invalid(f"'description' exceeds {L.MAX_DESCRIPTION} characters",
                      field="description", limit=L.MAX_DESCRIPTION)
    return v


def program_body(body) -> dict:
    b = _obj(body)
    _only(b, ("name", "source", "description"))
    return {"name": _required_str(b, "name", L.MAX_NAME, trim=True),
            "source": _required_str(b, "source", L.MAX_SOURCE),
            "description": _description(b)}


def collection_body(body) -> dict:
    b = _obj(body)
    _only(b, ("name", "description"))
    return {"name": _required_str(b, "name", L.MAX_NAME, trim=True),
            "description": _description(b)}


def expected(v) -> dict:
    if not isinstance(v, dict):
        raise invalid("'expected' must be an object", field="expected")
    kind = v.get("kind")
    if kind == "value":
        extra = sorted(set(v) - {"kind", "value"})
        if extra:
            raise invalid(f"unknown field 'expected.{extra[0]}'", field=f"expected.{extra[0]}")
        val = v.get("value")
        if not isinstance(val, str):
            raise invalid("'expected.value' must be a string", field="expected.value")
        if len(val) > L.MAX_VALUE:
            raise invalid(f"'expected.value' exceeds {L.MAX_VALUE} characters", field="expected.value")
        return {"kind": "value", "value": val}
    if kind == "error":
        extra = sorted(set(v) - {"kind", "category"})
        if extra:
            raise invalid(f"unknown field 'expected.{extra[0]}'", field=f"expected.{extra[0]}")
        cat = v.get("category")
        if cat not in ("syntax", "type"):
            raise invalid("'expected.category' must be 'syntax' or 'type'", field="expected.category")
        return {"kind": "error", "category": cat}
    raise invalid("'expected.kind' must be 'value' or 'error'", field="expected.kind")


def case_body(body) -> dict:
    b = _obj(body)
    _only(b, ("name", "source", "expected", "description"))
    if "expected" not in b:
        raise invalid("'expected' is required", field="expected")
    return {"name": _required_str(b, "name", L.MAX_NAME, trim=True),
            "source": _required_str(b, "source", L.MAX_SOURCE),
            "expected": expected(b["expected"]),
            "description": _description(b)}


def page_params(args) -> tuple[int, str | None]:
    extra = sorted(set(args) - {"limit", "cursor"})
    if extra:
        raise invalid(f"unknown query parameter '{extra[0]}'", parameter=extra[0])
    raw = args.get("limit")
    if raw is None:
        limit = L.DEFAULT_PAGE
    else:
        if not re.fullmatch(r"[0-9]{1,4}", raw) or not 1 <= int(raw) <= L.MAX_PAGE:
            raise invalid(f"'limit' must be an integer from 1 to {L.MAX_PAGE}",
                          parameter="limit", limit=L.MAX_PAGE)
        limit = int(raw)
    cursor = args.get("cursor")
    if cursor is not None and (not cursor or len(cursor) > 512):
        raise invalid("invalid cursor", parameter="cursor")
    return limit, cursor


def if_match(header: str | None) -> int | None:
    """None if absent; the revision if well formed; 400 if malformed."""
    if header is None:
        return None
    m = _ETAG.match(header.strip())
    if not m:
        raise invalid('If-Match must be a quoted revision such as "3"', parameter="If-Match")
    return int(m.group(1))
