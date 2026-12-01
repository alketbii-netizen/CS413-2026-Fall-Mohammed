# AI Transcript — Assign09

## Tools

Claude (Anthropic), claude.ai. Claude wrote the implementation, tests and documentation; I directed the work and reviewed it.

## Significant prompts and assistance

- "There is an assignment due, complete it and check ALL requirements." Claude read `Assign09.md` and turned every route, rule and test area into a checklist before writing code.
- Design decisions Claude proposed and implemented:
  - **Layers:** `app.py` (routes only) → `validation.py` → `service.py` (rules) → `store.py` (`Store` interface + `InMemoryStore`). Every mutation runs inside `store.transaction()`, a single `RLock`, so check-then-write is atomic and concurrent same-revision updates produce exactly one success.
  - **Check order for conditional mutations:** 404 → 428 → 400 → 409 revision → 409 name/capacity. This matches the spec's "missing record returns 404 even if If-Match is missing or stale".
  - **Snapshot pagination:** the first page deep-copies the ordered list under a random token. The cursor is base64url `{token, offset}`. Snapshots are bounded (256, 10-minute idle TTL) and live only in memory.
  - **Studio:** `storage-adapter.js` holds all REST/ETag details and throws `ConflictError` / `ApiError` / `NetworkError`. `lambda-client.js` maps LAMBDA3 codes `-32010` → syntax and `-32011` → type, and anything else → "other", which never matches. Collection runs snapshot the cases first so later edits cannot mislabel results.
  - Reuse my Assign07 LAMBDA3 service through `lambda_service.py`, which adds CORS, instead of a mock.

## Problems found during testing and fixed

- The conflict banner stayed visible after "Reload server copy": the CSS `display: flex` overrode the `hidden` attribute. Fixed with `[hidden] { display: none !important; }`, and the browser test now asserts that the banner disappears.
- The expected internal-error test logged a traceback into the test output; it is now captured with `assertLogs`.

## Review

- I ran the automated suite locally before pushing (see `TESTING.md`), and checked the studio screenshot and the requirement-to-test table against `Assign09.md`.
