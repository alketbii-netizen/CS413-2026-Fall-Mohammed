# Assign10 — Password-Authenticated, Crash-Resilient LAMBDA-studio

Mohammed Alketbi · CS413 Fall 2026 · final project. This extends my Assign09 studio.

What it adds: application-managed accounts (Argon2id), server-side cookie sessions, CSRF protection, per-account data ownership, and durable SQLite storage. The Assign07 LAMBDA3 JSON-RPC service is mounted at `/rpc` on the same origin.

**Project explanation:** see [`EXPLANATION.md`](EXPLANATION.md) and the slides in `slides/`.

## Presentation

- Recording (13:15): https://drive.google.com/file/d/1n7Q27Q-t-7aSiRqtURUvLkuibvGsEOCS/view?usp=sharing
- Slides (PDF): `MySolution/slides/CS413-Final-Slides.pdf` (source: `slides/make_slides.py`; script: `slides/SPEAKER-NOTES.md`)
- Project explanation report: `MySolution/EXPLANATION.md`

## Requirements

- Python 3.12+ (developed with 3.13). On Windows use `py -3.13` in place of `python`.
- `pip install -r MySolution/requirements.txt`. This installs `flask` and `argon2-cffi`; SQLite ships with Python.
- The Assign07 solution must be next to this folder (`assigns/07/MySolution`, `assigns/07/LAMBDA3`), because `/rpc` imports it.
- Optional, for the browser test only: `pip install playwright && python -m playwright install chromium`.

## Run (from `assigns/10/`)

```sh
python -m pip install -r MySolution/requirements.txt
python MySolution/tools/dbctl.py init          # create/migrate the database (the app also does this on start)
python MySolution/server/app.py                # http://127.0.0.1:8001/
```

Open http://127.0.0.1:8001/. Register at `/register`, then sign in at `/signin`. The studio is at `/studio/`.

### End-to-end demonstration (documented test account)

1. Register `demo-user` with a passphrase of your own of 15+ characters, e.g. four random words. Don't reuse a real password.
2. Sign in.
3. Save a program and reload the page to see it come back.
4. Create a collection with two cases:
   - value case: `6 * 7`, expected `42`
   - error case: `1 +`, expected syntax error
5. Press **Run collection**. It shows `2 / 2 passed`.

You can also stop the server with Ctrl+C, start it again, and sign in: your data is still there.

## Test

```sh
python -m unittest discover -s MySolution/tests -t MySolution -v
```

This runs 83 tests in about 4–5 s here (about 15 s on a slower laptop). See `TESTING.md`.

**Test-only helpers:**
- `tests/helpers.py` sets `STUDIO_TEST_FAST_HASH=1` (cheap Argon2 parameters) and uses a temporary database per test.
- `test_integration.py` turns the flag off and uses the real 19 MiB / t=2 parameters with the real LAMBDA3 service.
- `test_browser.py` uses Playwright and skips itself if Playwright isn't installed.

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `STUDIO_ORIGIN` | `http://127.0.0.1:8001` | The one allowed `Origin`. HTTP is allowed only for loopback hosts; an `https://` origin switches to the `__Host-studio_session` cookie with `Secure`. |
| `STUDIO_DB` | `MySolution/data/studio.db` | SQLite database file. `data/` is git-ignored, and database files are never committed. |
| `STUDIO_TEST_FAST_HASH` | unset | **Test-only.** `1` lowers Argon2 cost for the unit tests. Never set it when running the app. |

No secrets, keys or `.env` files are needed or committed.

## Accounts and passwords

- **Username:** 3–32 ASCII letters, digits, `_` or `-`, starting with a letter or digit. It is trimmed and unique ignoring case. Each account has an immutable opaque ID, and that ID (not the username) owns the data.
- **Password:** 15–256 characters, counted as Unicode code points after NFC normalization. Spaces, punctuation and any language are fine, and there are no "must include a digit" rules. Common or course-specific passwords (`server/auth/blocklist.txt`) and passwords containing the username are rejected with a clear message. Paste and password managers work, because the forms use `autocomplete` attributes.
- **Hashing:** Argon2id via `argon2-cffi`, with 19 MiB memory, 2 iterations and 1 lane. Benchmarked on the development machine at **about 18 ms per hash and 17 ms per verify**. The parameters are stored in each verifier, and older or weaker verifiers are re-hashed after a successful sign-in.
- **Registration** always answers with the same message, so it never reveals whether a name is taken.
- **Sign-in failures** always return "Username or password is incorrect."
- **Throttling:**
  - 5 failed sign-ins for one username within 15 minutes cause a temporary lock of 30 s, doubling up to 15 min. It always expires.
  - Each client IP is limited to 30 register/sign-in/password attempts per minute.
  - The counters are in memory and reset on restart.

## Sessions

- **ID and storage:** a random 256-bit ID in an HttpOnly, `SameSite=Lax`, `Path=/` cookie. The server stores only its SHA-256 hash.
- **Lifetime:** 30 minutes idle and 12 hours absolute, enforced by the server.
- **Rotation and revocation:**
  - A new ID is issued at every sign-in and every password change.
  - Sign-out revokes the session on the server.
  - A password change signs out all your other sessions.
- **Restart:** sessions are stored in SQLite and survive a restart until they expire. A backup or restore removes all sessions.
- **Loopback HTTP:** the cookie omits `Secure` only on `127.0.0.1` or `localhost`. Any other host must use HTTPS, and the app refuses to start otherwise.
- **CSRF:** the page fetches a token from `GET /api/v1/auth/csrf` and keeps it in memory. It sends the token as `X-CSRF-Token` with an exact `Origin` on every change.

## Database, backup and recovery

- **Location:** `STUDIO_DB` (default `MySolution/data/studio.db`, plus the `-wal`/`-shm` files while running).
- **Settings:** WAL journal, `synchronous=FULL` (every commit is flushed to disk), foreign keys on for every connection. Each change is one transaction, and the API answers success only after the commit.
- **Schema:** versioned migrations in `server/storage/migrations.py`, recorded in the `schema_version` table and applied automatically at start or by `dbctl.py init`.

```sh
python MySolution/tools/dbctl.py check                        # integrity_check + foreign_key_check (exit 1 on failure)
python MySolution/tools/dbctl.py backup backups/studio-2026-12-13.db
python MySolution/tools/dbctl.py restore backups/studio-2026-12-13.db   # stop the server first
```

**Backup:**
- Uses SQLite's online backup API, so it is safe while the server runs.
- Removes all sessions and CSRF contexts from the copy, vacuums it, sets owner-only permissions, and verifies it.
- Refuses to write onto the live file or overwrite an existing file.
- Store backups outside `MySolution/` and treat them as sensitive: they contain password verifiers.

**Restore:**
- First validates the backup (integrity, foreign keys, schema version). A corrupt file is rejected and live data is not touched.
- Then copies the backup into the live database, deletes all sessions, and checks again.
- Everyone must sign in again afterwards.

**Recovery after a crash:**
1. Start the app again. SQLite rolls back any unfinished transaction from the WAL.
2. Run `dbctl.py check`.
3. If the check fails, stop the server and restore the newest good backup.

**Retention:** there is no account deletion in this version. Accounts and their data stay until the database is removed by the operator. The `ON DELETE CASCADE` foreign keys would remove a user's sessions, programs, collections and cases in one transaction if deletion is added.

## Endpoints

- **Pages:** `/`, `/signin`, `/register`, `/studio/`
- **API:** `/api/v1/...` (full table in `API.md`; machine-readable in `openapi.yaml`)
- **LAMBDA3:** `POST /rpc` (`Assig07/RPC.md`)

## Layout

```text
server/app.py            HTTP routes + auth/CSRF gate (thin)
server/auth/             passwords.py (Argon2id, policy) · sessions.py · csrf.py · ratelimit.py · service.py
server/service.py        library rules (Assign09: revisions, If-Match, uniqueness, paging) per owner
server/store.py          Store interface + SqliteStore (owner-scoped, parameterized SQL)
server/storage/          db.py (connection, PRAGMAs, transactions) · migrations.py
server/rpc_bridge.py     mounts the Assign07 JSON-RPC handler at /rpc (no DB access)
static/                  auth-adapter.js · storage-adapter.js · lambda-client.js · studio.js · pages
tools/dbctl.py           init / check / backup / restore
tests/                   unittest suites (see TESTING.md)
```

## Limitations

- **Not covered:**
  - email verification
  - password reset or account recovery
  - multi-factor authentication
  - external identity providers
  - account deletion
- **No identity proofing:** this classroom account system does not prove who a person is.
- **Production operations not covered:** TLS, a reverse proxy, monitoring, key and backup rotation, multi-process deployment. The rate limiter and pagination cursors are in-memory and per-process.
- **Single process:** one SQLite connection serialized by a lock, which is fine for a local single-process app but limits throughput.
