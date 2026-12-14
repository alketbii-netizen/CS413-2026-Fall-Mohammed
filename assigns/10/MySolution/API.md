# LAMBDA-studio API v1 (Assign10): authenticated, durable

Base URL: `http://127.0.0.1:8001` (one origin serves the studio, the REST API and `/rpc`).
All API bodies are JSON (`Content-Type: application/json`). API errors never redirect to HTML.
Machine-readable contract: [`openapi.yaml`](openapi.yaml). LAMBDA3 JSON-RPC contract: [`Assig07/RPC.md`](Assig07/RPC.md).

## 1. Transport, cookies and CSRF

| Item | Value |
|---|---|
| Session cookie | `studio_session` on loopback HTTP; `__Host-studio_session` with `Secure` whenever the origin is `https://`. Always `HttpOnly; SameSite=Lax; Path=/`, no `Domain`. Lifetime: 30 min idle, 12 h absolute, enforced on the server. |
| Session ID | `secrets.token_urlsafe(32)` (256 random bits). The server stores only `sha256(id)`. It never appears in JSON, HTML, URLs or logs. |
| Anonymous CSRF context | `GET /api/v1/auth/csrf` without a session sets an HttpOnly `studio_csrf` cookie (random context ID, stored hashed, 1 h TTL) and returns `{"csrf_token": "...", "authenticated": false}`. |
| Session CSRF token | Returned in the JSON body of `login`, `password`, and `GET /auth/csrf` when signed in. It is bound to the session row (stored hashed). Login or password change issues a new token; older tokens are rejected. |
| Where the browser keeps it | Only in the auth adapter's memory (`static/auth-adapter.js`). It is never put in localStorage, cookies set by JS, or URLs. |
| Header | `X-CSRF-Token: <token>` on every `POST`, `PUT` and `DELETE`. |
| Origin check | Every unsafe request must send `Origin` exactly equal to `STUDIO_ORIGIN` (default `http://127.0.0.1:8001`). A missing or different Origin gets `403 csrf_failed`. |
| Plain HTTP | Allowed only for loopback origins (`127.0.0.1`, `localhost`). The app refuses to start with an `http://` non-loopback origin. |

CORS is not enabled, because the studio is same-origin. `SameSite=Lax` is defense in depth only; the token and Origin checks are the CSRF controls.

## 2. Routes

| Method and route | Access | Behavior |
|---|---|---|
| `GET /api/v1/health` | Public | `200 {"status":"ok","version":"1.0"}` |
| `GET /api/v1/auth/csrf` | Public bootstrap | Anonymous context and token, or a refreshed session-bound token when signed in |
| `POST /api/v1/auth/register` | Pre-auth; CSRF + Origin | `{"username","password"}` → `202` generic acknowledgement (always the same) |
| `POST /api/v1/auth/login` | Pre-auth; CSRF + Origin | `{"username","password"}` → `200 {"user":{"id","username"},"csrf_token"}`, sets a **new** session cookie and revokes any session the browser already had |
| `POST /api/v1/auth/logout` | Session; CSRF + Origin | Revokes the session server-side, clears the cookie → `200 {"status":"signed_out"}` |
| `GET /api/v1/auth/me` | Session | `200 {"user":{"id","username"}}` only |
| `PUT /api/v1/auth/password` | Session; CSRF + Origin | `{"current_password","new_password"}` → `200 {"status":"password_changed","csrf_token"}`. Revokes **all** the user's sessions and sets a new current session |
| `POST/GET /api/v1/programs` | Session (+ CSRF for POST) | Assign09 create / paged list, owner-scoped |
| `GET/PUT/DELETE /api/v1/programs/{id}` | Session (+ CSRF, `If-Match` for PUT/DELETE) | Assign09 semantics |
| `POST/GET /api/v1/collections` | Session | Same |
| `GET/PUT/DELETE /api/v1/collections/{id}` | Session | Same |
| `POST /api/v1/collections/{id}/cases` | Session; CSRF; collection `If-Match` | Append a case |
| `PUT/DELETE /api/v1/collections/{id}/cases/{case_id}` | Session; CSRF; collection `If-Match` | Update or delete a case in place |
| `POST /rpc` | Public, separate Assign07 service | LAMBDA3 JSON-RPC (`lambda.typecheck`, `lambda.interpret`, `lambda.compile`). It has no access to accounts or the database. Limits: 20,000-character source, 5 s interpretation deadline in a killable worker. See `Assig07/RPC.md`. |
| `GET /`, `/signin`, `/register`, `/studio/...` | Public pages and assets | `/` redirects to `/studio/`. The studio sends unauthenticated users to `/signin` |

Record schemas, validation, `ETag`/`If-Match`, revisions, `428`, stale `409`, uniqueness, case ordering and snapshot pagination are **unchanged from Assign09** (see `openapi.yaml`), except that every rule is scoped to the signed-in account.

## 3. Accounts and passwords

- **Username:** trimmed, 3–32 ASCII letters/digits/`_`/`-`, starting with a letter or digit, unique case-insensitively. The account key is an immutable opaque `id` (uuid4 hex). The username is never used as the owner key.
- **Registration response is generic:** `202 {"status":"accepted","message":"If the username is available, the account was created. Try signing in."}`, whether or not the username was taken. Format and password-policy problems return `400 invalid_request` with an actionable `message` and a `field`.
- **Password:** NFC-normalized, then 15–256 Unicode code points. Spaces and any printable characters are allowed, with no composition rules. Rejected if it is on the blocklist (`server/auth/blocklist.txt`: common and course-specific passwords) or contains the username. Inputs over the limit are rejected before hashing.
- **Verifier:** Argon2id via `argon2-cffi`, memory 19 MiB (19456 KiB), 2 iterations, 1 lane. The encoded string stores algorithm and parameters; `check_needs_rehash` upgrades weaker verifiers after a successful login. Verification fails closed on malformed or unsupported data. Benchmark on the development machine: about 18 ms per hash and 17 ms per verify.
- **Sign-in failures** (unknown user, wrong password, malformed verifier) all return the same `401 {"error":{"code":"invalid_credentials","message":"Username or password is incorrect."}}`. Unknown users still run a dummy Argon2 verify.
- **Throttling** (register, login, password change):
  - **Per account (normalized username):** 5 failures in 15 min lock it for 30 s, doubling to at most 15 min. Old failures expire, so a lockout is never permanent, and a success clears the counter.
  - **Per client IP:** at most 30 attempts per minute.
  - Throttled requests get `429 rate_limited` with `Retry-After`. Throttling state is in-memory and resets on restart.

## 4. Ownership

The owner is always `session.user_id` from the server-validated cookie. Request bodies, query strings and URLs never carry an owner, and unknown fields are rejected.

- Programs and collections each belong to one immutable user ID; cases belong to their collection.
- Another user's ID behaves exactly like an unknown ID: `404 record_not_found`, even without `If-Match`.
- Uniqueness is per account: two users may both have a program named `main`.
- Capacity limits are **per account**: 1,000 programs, 1,000 collections, 200 cases per collection.
- **Cursors:** a snapshot is taken on the first page, kept in process memory for 10 minutes of inactivity (at most 256), and **bound to the account ID**. Replaying another account's cursor, or any cursor after a restart, returns `400 invalid_request` (`parameter: cursor`).

## 5. Errors

Envelope: `{"error":{"code":"...","message":"...", ...}}` with `Content-Type: application/json`.

| Status | Code | When |
|---|---|---|
| 400 | `invalid_request` | Malformed JSON, invalid fields/params/cursor, password policy |
| 401 | `authentication_required` | Missing, malformed, expired or revoked session |
| 401 | `invalid_credentials` | Sign-in failed (generic) |
| 403 | `csrf_failed` | Missing or wrong CSRF token, or bad/missing Origin, on an unsafe method |
| 403 | `invalid_credentials` | Wrong *current* password on password change |
| 404 | `record_not_found` | Unknown record, other account's record, unknown route |
| 405 | `method_not_allowed` | Known route, wrong method (`Allow` header) |
| 409 | `revision_conflict` / `duplicate_name` / `capacity_limit` | As in Assign09 (`current_revision` included) |
| 413 / 415 / 428 | `invalid_request` / `unsupported_media_type` / `precondition_required` | As in Assign09 |
| 429 | `rate_limited` | Throttled (`retry_after`, `Retry-After`) |
| 500 | `internal_error` | Unexpected failure. No details, paths or traces; the transaction is rolled back |

Check order for an authenticated unsafe request: session (`401`), then Origin and CSRF (`403`), then record ownership/existence (`404`), then `If-Match` presence (`428`), then body validation (`400`), then revision (`409`), then uniqueness/capacity (`409`).

## 6. Durability

SQLite file (`STUDIO_DB`, default `MySolution/data/studio.db`).

- **Connection settings:** `foreign_keys=ON` on every connection, `journal_mode=WAL`, `synchronous=FULL`.
- **Transactions:** each mutation is one `BEGIN IMMEDIATE … COMMIT`. A success response is sent only after `COMMIT`, and any error rolls back. Case lists are rewritten inside the collection's transaction.
- **Sessions are durable:** they survive restart until idle or absolute expiry. Backups and restores always delete every session and CSRF context.
- **Schema:** `server/storage/migrations.py` (`schema_version` table).
- **Tools:** `tools/dbctl.py init|check|backup|restore`. See README.

## 7. Examples

Placeholders: `<PASSWORD>`, `<SESSION>`, `<TOKEN>`. Never paste real values.

**Bootstrap, register, sign in**
```http
GET /api/v1/auth/csrf
→ 200 Set-Cookie: studio_csrf=<CTX>; HttpOnly; Path=/; SameSite=Lax
  {"csrf_token": "<TOKEN0>", "authenticated": false}

POST /api/v1/auth/register
Origin: http://127.0.0.1:8001
X-CSRF-Token: <TOKEN0>
Cookie: studio_csrf=<CTX>
{"username": "alice", "password": "<PASSWORD>"}
→ 202 {"status":"accepted","message":"If the username is available, the account was created. Try signing in."}

POST /api/v1/auth/login        (same headers)
{"username": "alice", "password": "<PASSWORD>"}
→ 200 Set-Cookie: studio_session=<SESSION>; Max-Age=43200; HttpOnly; Path=/; SameSite=Lax
  {"user": {"id": "4f68…71fc", "username": "alice"}, "csrf_token": "<TOKEN>"}
```

**Authenticated database operation**
```http
POST /api/v1/programs
Cookie: studio_session=<SESSION>
Origin: http://127.0.0.1:8001
X-CSRF-Token: <TOKEN>
Content-Type: application/json
{"name": "fact", "source": "6 * 7"}
→ 201 ETag: "1"
  {"program": {"id": "f37a…f229", "name": "fact", "source": "6 * 7", "description": "",
               "created_at": "2026-12-14T03:47:00.395Z", "updated_at": "2026-12-14T03:47:00.395Z", "revision": 1}}
```

**Missing or expired session**
```http
GET /api/v1/programs           (no cookie, or an expired/revoked one)
→ 401 {"error": {"code": "authentication_required", "message": "Sign in to continue."}}
```

**Failed CSRF check**
```http
PUT /api/v1/programs/f37a…f229
Cookie: studio_session=<SESSION>
Origin: http://127.0.0.1:8001
If-Match: "1"                  (no X-CSRF-Token)
→ 403 {"error": {"code": "csrf_failed", "message": "Missing or invalid CSRF token. Reload the page and try again."}}
```

**Cross-account lookup** (bob asks for alice's program)
```http
GET /api/v1/programs/f37a…f229
Cookie: studio_session=<BOB_SESSION>
→ 404 {"error": {"code": "record_not_found", "message": "program not found"}}
```

**Stale revision**
```http
PUT /api/v1/programs/f37a…f229
If-Match: "1"                  (server copy is at revision 2)
→ 409 {"error": {"code": "revision_conflict", "message": "record is at revision 2, not 1", "current_revision": 2}}
```

**Invalid parameter**
```http
GET /api/v1/programs?limit=500
→ 400 {"error": {"code": "invalid_request", "message": "'limit' must be an integer from 1 to 100", "parameter": "limit", "limit": 100}}
```

## 8. Out of scope

Email verification, password reset, account recovery, MFA, social or external identity providers, account deletion, and production operations (TLS termination, monitoring, key management). This classroom account system provides no identity proofing.
