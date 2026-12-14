# AI Transcript — Assign10

## Tools

- **Claude (Anthropic), claude.ai.** It read `Assign10.md` and extended my Assign09 solution and my Assign07 LAMBDA3 service into this project.

## Significant assistance

- **Design (I asked Claude to cover every requirement in the spec)**:
  - **Database:** SQLite with WAL, `synchronous=FULL`, foreign keys and versioned migrations.
  - **Passwords:** Argon2id via `argon2-cffi` at the OWASP minimum (19 MiB, t=2, p=1), with rehash on login.
  - **Sessions:** durable 256-bit opaque sessions stored as SHA-256 verifiers, 30 min idle and 12 h absolute.
  - **CSRF:** synchronizer tokens (an anonymous context before sign-in, bound to the session afterwards) plus an exact Origin check.
  - **Throttling and ownership:** in-memory per-account and per-IP throttling with bounded exponential lockout, and per-account ownership with 404 for other users' records.
- **Code**:
  - `server/auth/*`, `server/storage/*` and `SqliteStore`
  - the owner-scoped service (adapted from Assign09)
  - `tools/dbctl.py`
  - the auth adapter, sign-in/register pages, and the re-authentication dialog that keeps unsaved edits
- **Tests and docs:** new test suites for all 11 required areas, the Assign09 suites adapted to run signed in, and `API.md`, `openapi.yaml`, `README.md` and this file.

## Problems found and fixed during testing

- Signing in again while already signed in was rejected with 403. The browser then holds a session-bound CSRF token, not an anonymous one. The pre-auth routes now accept either a valid anonymous token or the current session's token.
- Two Assign09 concurrency tests sent no CSRF header after authentication was added, so all requests got 403. They now send the session's token and Origin.
- The browser test checked the editor before the program had loaded. It now waits for the value.

## Review

- I ran the test suite locally before pushing (see `TESTING.md`).
- I checked the design choices against the spec's security requirements.
- I walked through the main flows (register, sign in, save, run collection, restart) in the browser.
