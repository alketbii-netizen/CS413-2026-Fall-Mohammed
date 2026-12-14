# Project Explanation — Password-Authenticated, Crash-Resilient LAMBDA-studio

Mohammed Alketbi · CS413 Fall 2026 · Assign10 (final project)

This report explains how the final LAMBDA-studio works and why it is built this way. Every claim points to code, a request, a database transaction or a test. Exact test names and observed results are in `TESTING.md`; the API contract is in `API.md` and `openapi.yaml`.

## 1. Architecture and design

### 1.1 The pieces

```text
 Browser (same origin http://127.0.0.1:8001)
 ┌───────────────────────────────────────────────────────────────┐
 │ /signin, /register forms        studio UI (/studio/...)        │
 │        │                           │            │             │
 │  auth-adapter.js            storage-adapter.js  lambda-client  │
 │  (auth status, CSRF token)  (REST, ETag/If-Match) (JSON-RPC)   │
 └────────┬───────────────────────────┬────────────────┬─────────┘
          │ cookie (HttpOnly, sent by browser) + X-CSRF-Token │
          ▼                           ▼                │
 ┌──────────────────────────────────────────────┐      │
 │ Flask app (single process)                    │      │
 │  routes  ──▶ security layer                   │      │
 │             • Origin check (unsafe methods)   │      │
 │             • CSRF token check                │      │
 │             • session lookup → owner_id       │      │
 │             • rate limiter                    │      │
 │  auth service ──▶ argon2id verifier           │      ▼
 │  library service (A9 rules, owner-scoped) │  POST /rpc  (Assign07
 │         │                                     │  JSON-RPC, no DB access)
 │         ▼                                     │         │
 │  Store interface ──▶ SqliteStore              │         ▼
 └─────────────────────┬────────────────────────┘  lambda3.py worker
                       ▼                             process (5 s deadline)
            SQLite file (WAL, synchronous=FULL,
            foreign_keys=ON): users, sessions,
            csrf_contexts, programs, collections,
            cases, schema_version
```

| Component | Responsibility | Not its job |
| --- | --- | --- |
| Auth forms and `auth-adapter.js` | Collect username and password, call the auth API, hold the current CSRF token in memory, report signed-in or signed-out | Never sees or stores the session ID |
| `storage-adapter.js` | All REST calls for programs, collections and cases; ETag and `If-Match`; typed errors (conflict, 401, 403, 429, network) | No authentication decisions |
| Routes | Parse HTTP, call the security layer and then a service, turn results into JSON | No SQL, no password logic |
| Security layer | Origin and CSRF validation, session resolution, throttling | No library rules |
| Auth service | Registration, login, logout, `me`, password change, argon2id hashing | No HTTP details |
| Library service | Assign09 rules: validation, uniqueness, revisions, pagination, scoped to `owner_id` | Never executes LAMBDA source |
| `SqliteStore` | Parameterized SQL inside transactions | No HTTP, no policy |
| `/rpc` LAMBDA3 service | Parse, type-check, interpret and compile LAMBDA3 source | No access to accounts or library data |

### 1.2 Tracing one user action: clicking "Save" on a program

1. The UI calls `storage.updateProgram(id, fields, etag)`. It never builds a URL or header itself.
2. `storage-adapter.js` sends `PUT /api/v1/programs/{id}` with `Content-Type: application/json`, `If-Match: "3"` and `X-CSRF-Token: <token from auth-adapter>`. The browser adds the HttpOnly session cookie automatically; JavaScript cannot read it.
3. **Origin check.** For any unsafe method (POST, PUT, DELETE), the `Origin` header must equal the configured application origin, `http://127.0.0.1:8001` by default. Otherwise the server returns `403 csrf_failed`.
4. **Session lookup.** The server computes SHA-256 of the cookie value and looks up that hash in `sessions`. The session must exist, not be revoked, be under the absolute expiry, and have been active within the idle window. Otherwise it returns `401 authentication_required`. On success it updates `last_seen` and yields `owner_id`.
5. **CSRF check.** The `X-CSRF-Token` value is hashed and compared in constant time with the token hash bound to this session. A mismatch returns `403`.
6. **Library service.** It validates the body (unknown fields, blank name, size limits) and calls `store.update_program(owner_id, id, if_match=3, ...)`.
7. **SqliteStore.** It runs `BEGIN IMMEDIATE`, then `SELECT ... WHERE id=? AND owner_id=?`. A missing row or another account's row both return `404`. A different revision returns `409 revision_conflict` with `current_revision`. A duplicate name within this owner returns `409 duplicate_name`. Otherwise it runs `UPDATE ... SET revision = revision + 1` and `COMMIT`. A storage exception rolls back and returns `500`, never a success.
8. The route returns `200 {"program": {...}}` with `ETag: "4"`. The UI clears its unsaved-changes marker only after this response.

If step 4 fails with `401`, the UI keeps the edited text in memory. It shows a sign-in dialog, and after re-authentication the user presses Save again; nothing is discarded.

### 1.3 Design rationale and tradeoffs

- **SQLite** is a real transactional database that ships with Python, needs no server, and gives atomic commits plus a safe online backup API. The tradeoff is a single writer. That is fine for a local single-process app, but it would not scale to many concurrent writers.
- **Durable, hashed sessions.** Sessions are stored in SQLite with only a SHA-256 hash of the 256-bit random ID, so a restart does not log users out. A database leak does not reveal usable cookies, because the hash cannot be reversed into a 256-bit random value. SHA-256 is fine here, unlike for passwords, because session IDs have full entropy and need no slow hash.
- **argon2id at 19 MiB, t=2, p=1** is the OWASP minimum recommendation. It is slow enough to make offline guessing expensive and fast enough for an interactive login on a laptop. The benchmark is in `README.md`.
- **Rate limits** are in memory: simple, but reset on restart (see Limitations).
- **Deployment:** one origin on loopback HTTP. That avoids CORS entirely, so credentialed cross-origin requests never come up.

## 2. Authentication, sessions, and authorization

### 2.1 The flows

**CSRF bootstrap.** `GET /api/v1/auth/csrf` creates an anonymous CSRF context: a random context ID goes in a short-lived HttpOnly cookie, and a random token goes back in the JSON body. Only hashes of both are stored in `csrf_contexts`. Registration and login require that token in `X-CSRF-Token`, plus a matching `Origin`.

**Registration.** `POST /api/v1/auth/register {"username", "password"}`:
1. The server checks Origin and the anonymous CSRF token, then applies the per-IP throttle.
2. It normalizes the username: trim surrounding whitespace, then compare in lowercase. It must match `^[A-Za-z0-9][A-Za-z0-9_-]{2,31}$`.
3. It validates the password: NFC-normalize, require 15 to 256 code points, check the blocklist.
4. It hashes with argon2id and inserts the account with a new opaque `user_id` (uuid4 hex) in one transaction.

The response for an accepted request and for an already-taken username is the same generic `202 {"status": "accepted", "message": "If the username is available, the account was created. Try signing in."}`. Policy violations (bad format, short or blocklisted password) return specific `400` messages, because they reveal nothing about other accounts. The UI explains this behavior next to the form.

**Sign-in.** `POST /api/v1/auth/login`:
1. Origin, anonymous CSRF and throttles are checked.
2. The server looks up the normalized username and verifies the password with `PasswordHasher.verify`. For an unknown username it still verifies against a dummy hash, so timing is similar.
3. Any failure returns the identical `401 {"error": {"code": "invalid_credentials", "message": "Username or password is incorrect."}}`. A malformed or unsupported stored verifier also counts as a failure (fail closed).
4. On success, if `check_needs_rehash` says the stored parameters are old, the hash is upgraded.
5. Any session from the incoming cookie is revoked, which defeats session fixation. A new 256-bit session ID is created, and the cookie is set.
6. A fresh CSRF token bound to the new session is returned. The anonymous token is no longer accepted.

**Current user.** `GET /api/v1/auth/me` returns only `{"user": {"id", "username"}}`, never a session ID, verifier or CSRF secret. Because the CSRF token itself lives only in page memory, the studio obtains a session-bound token after a reload by calling `GET /api/v1/auth/csrf` while signed in. It is a safe GET, protected by the same-origin policy, so other sites cannot read its response.

**Sign-out.** `POST /api/v1/auth/logout` (Origin and CSRF checked) marks the session revoked in the database and clears the cookie with `Max-Age=0`. A copied old cookie is rejected afterwards, because the server checks `revoked_at`, not the browser.

**Password change.** `PUT /api/v1/auth/password {"current_password", "new_password"}`:
1. The server checks the session, Origin, CSRF and the throttle, and verifies the current password.
2. It validates the new password and stores the new verifier.
3. In the same transaction it revokes every session of this user, then issues a new session for the caller (rotation) with a new CSRF token.

### 2.2 Password policy and hashing

- Length 15 to 256 Unicode code points, counted after NFC normalization. Longer input is rejected before hashing, so a huge password cannot be used to burn CPU. No composition rules are imposed. Spaces, any printable character, Unicode and pasting all work. Inputs use `autocomplete="username"`, `current-password` and `new-password` so password managers work.
- NFC normalization means "é" typed as one code point or as "e" plus a combining accent hashes identically. A test registers with one form and signs in with the other.
- The blocklist (`server/auth/blocklist.txt`) holds common passwords plus context words. The password must not contain the username, and must not be a variant of "lambda studio", "cs413" or "password". The message is actionable: "This password is too common or contains your username; choose a longer phrase."
- The verifier is the argon2 encoded string `$argon2id$v=19$m=19456,t=2,p=1$<salt>$<hash>`, so the algorithm and parameters are stored with each hash, which makes upgrades possible.
- Verifiers are never returned by an endpoint or written to logs. The logging filter redacts `password`, `session`, `csrf` and `verifier` fields, and tests capture the logs to check this.

### 2.3 Throttling

| Key | Limit | Effect |
| --- | --- | --- |
| Account (normalized username) | 5 failures in 15 min | Temporary lockout starting at 30 s, doubling on each further lockout, capped at 15 min; the counter clears on success or after 15 quiet minutes |
| Client IP | 30 auth attempts per minute (register, login, password change) | `429 rate_limited` with `Retry-After` |

The lockout is always bounded. An attacker can delay a victim's sign-in by at most 15 minutes at a time, never permanently. The per-IP limit stops one client from spraying many usernames. Locked and wrong-password responses use the same generic message and status, except that `429` is returned once a lockout is active, with no hint whether the account exists.

### 2.4 Sessions and cookies

| Property | Value |
| --- | --- |
| Generation | `secrets.token_urlsafe(32)` (256 bits, from the OS CSPRNG) |
| Stored | `sha256(id)`, `user_id`, `created_at`, `last_seen`, `expires_at`, `revoked_at`, `csrf_hash` |
| Idle timeout | 30 minutes since last request |
| Absolute lifetime | 12 hours from creation |
| Rotation | on login and on password change |
| Revocation | logout (this session); password change (all of the user's sessions) |
| After restart | sessions are durable and still valid until they expire; a restore from backup never brings sessions back (Section 3.4) |
| Cookie | `HttpOnly; SameSite=Lax; Path=/`; no `Domain`. Over HTTPS: name `__Host-studio_session` plus `Secure`. On loopback HTTP only: name `studio_session`, no `Secure`, enabled only when the bind host is 127.0.0.1 or localhost |

A cookie still sitting in the browser is not proof of anything: every protected request rechecks expiry and revocation in the database.

### 2.5 CSRF and Origin

Cookies are sent automatically, so every unsafe request needs two checks. First, `Origin` must exactly equal the configured origin; a missing or foreign Origin on an unsafe method returns `403`. Second, the `X-CSRF-Token` header must match the token bound to the session (or to the anonymous context, for register and login). `SameSite=Lax` is a third layer, not the main control. No state change uses GET.

**Never logged, never stored in the browser:** passwords, session IDs, CSRF tokens (the token lives only in a JavaScript variable, never in `localStorage` or `sessionStorage`), and password verifiers.

### 2.6 Authorization and ownership

- `owner_id` comes only from the validated session. The API rejects any `owner_id` or `user_id` field in bodies as an unknown field, and never reads one from a query or path.
- Every library SQL statement includes `AND owner_id = ?`. Cases are reached through their collection (`cases.collection_id` references a row checked for `owner_id`).
- Cross-account access returns the same `404 record_not_found` as a nonexistent ID, so a user cannot even confirm that another user's ID exists. A test has user B try GET, PUT, DELETE and every case route on user A's IDs and asserts byte-identical responses to an unknown ID.
- Uniqueness of names is per owner, enforced by `UNIQUE(owner_id, name_norm)` indexes. Two users can both have a program named "fact".
- Revisions, capacity limits and pagination are per owner too: capacity is 1,000 programs and 1,000 collections per account. Each cursor snapshot records the `owner_id` that created it, and another account presenting that cursor gets `400 invalid_request`.

## 3. REST API and durable storage

### 3.1 Retained Assign09 behavior

All Assign09 routes keep their schemas and semantics, now under authentication:

- Representations carry `id`, `name`, `source`, `description`, `created_at`, `updated_at` and `revision`; collections also carry ordered `cases`.
- Strong `ETag: "N"` headers; updates and deletes require `If-Match`. A missing `If-Match` returns `428`, a stale one `409` with `current_revision`, and a missing record `404` regardless of headers.
- Each successful update increments the revision by exactly 1, and case mutations bump the parent collection's revision.
- Pagination uses opaque cursors over an in-memory snapshot captured on the first page. Snapshots are bound to the owner, expire after 10 minutes idle, and are lost on restart, after which a stale cursor returns `400`.
- Errors use the JSON envelope `{"error": {"code", "message", ...}}`. New codes are `authentication_required` (401), `csrf_failed` (403), `rate_limited` (429) and `invalid_credentials` (401).

### 3.2 Schema

```text
schema_version(version INTEGER)
users(id TEXT PK, username TEXT, username_norm TEXT UNIQUE,
      password_hash TEXT, created_at TEXT)
sessions(id_hash TEXT PK, user_id TEXT FK→users ON DELETE CASCADE,
         csrf_hash TEXT, created_at REAL, last_seen REAL,
         expires_at REAL, revoked INTEGER)
csrf_contexts(id_hash TEXT PK, token_hash TEXT, expires_at REAL)
programs(id TEXT PK, owner_id FK→users ON DELETE CASCADE, name, name_norm,
         source, description, created_at, updated_at,
         revision CHECK(>=1), seq, UNIQUE(owner_id, name_norm))
collections(id TEXT PK, owner_id FK→users ON DELETE CASCADE, name, name_norm,
            description, created_at, updated_at,
            revision CHECK(>=1), seq, UNIQUE(owner_id, name_norm))
cases(id, collection_id FK→collections ON DELETE CASCADE, position,
      name, name_norm, source, expected_json, description,
      PRIMARY KEY(collection_id, id), UNIQUE(collection_id, name_norm))
```

Migrations are a numbered list of SQL scripts. On start-up the app reads `schema_version` and applies any newer scripts inside one transaction.

### 3.3 Transactions, durability, crash safety

- Every connection runs `PRAGMA foreign_keys=ON`, `journal_mode=WAL` and `synchronous=FULL`. With FULL, a commit is fsynced before the API replies, so a `2xx` response means the change is on disk.
- Each mutation is a single `BEGIN IMMEDIATE ... COMMIT`. Adding a case, for example, inserts the case row, renumbers nothing, and bumps the collection's revision and `updated_at` together. If the process dies before the commit, the WAL contains no commit record, and on restart SQLite presents the prior state.
- The crash test runs a child process that starts a multi-row mutation, stalls inside the transaction (a test-only hook), and is killed with SIGKILL. A second process opens the database, runs `PRAGMA integrity_check` (must return `ok`) and `PRAGMA foreign_key_check` (must be empty), and asserts that the collection shows exactly the old revision and cases. A second variant kills the process right after `COMMIT` returns and asserts the complete new state.

### 3.4 Backup, restore, recovery

```text
python MySolution/tools/dbctl.py backup  backups/studio-YYYYmmdd.db
python MySolution/tools/dbctl.py check   backups/studio-YYYYmmdd.db
python MySolution/tools/dbctl.py restore backups/studio-YYYYmmdd.db   # service stopped
```

- `backup` uses `sqlite3.Connection.backup`, which is safe while the service runs. It writes to a file outside the live database path, then deletes all rows from `sessions` and `csrf_contexts` in the copy and vacuums it. The backup holds accounts, verifiers and library data, but no raw or hashed sessions and no secrets.
- `check` runs `integrity_check`, `foreign_key_check` and a schema-version check.
- `restore` validates the backup first, copies it next to the live database, and atomically renames it into place. Sessions are therefore never revived by a restore: everyone signs in again.
- Backups contain password verifiers, so they must be stored with restricted permissions. The README says so.

## 4. LAMBDA3 implementation walkthrough

The studio runs test cases through the real Assign07 service (`POST /rpc`), which wraps the course's `lambda3.py`. The trace below was produced by running the actual code on

```text
let double = lam (x: sint) => x + x in double(21) end
```

### 4.1 Tokenizing

`_tokens(source)` repeatedly matches one master regular expression, `_TOKEN_PATTERN`, with named groups. It skips `space` and `comment`, turns keywords and symbols into their own kinds, and ends with `EOF`. An unmatched character raises `LambdaSyntaxError` with a line and column computed by `_syntax_error`. The real output:

```text
let  name:double  =  lam  (  name:x  :  name:sint  )  =>  name:x  +  name:x
in   name:double  (  int:21  )  end  EOF
```

### 4.2 Parsing

`_Parser` is a recursive-descent parser with one function per precedence level: `expression` (lam, fix, if, let) → `comparison` (non-associative; a chained `a < b < c` is a syntax error) → `additive` (`+ -`, left-associative) → `multiplicative` (`* / %`) → `unary` (prefix minus becomes `0 - e`) → `postfix` (calls `f(x)` and projections `.0`) → `atom`. Our program becomes this AST (the real `repr`, shortened):

```text
D0Elets([D0Cval('double', D0Elam('x', D0Eop2('+', D0Evar('x'), D0Evar('x')), ann=TSint()))],
        D0Eapp(D0Evar('double'), D0Eint(21)))
```

### 4.3 Type checking

`d0exp_typecheck` is constraint-based inference using `_TypeSolver`:
- `fresh()` creates metavariables (`TMeta`), and `unify(left, right, where)` binds them, with an occurs check to reject infinite types.
- Variables are looked up in an environment of `_Scheme`s and instantiated with fresh metas. Annotated parameters (`x: sint`) unify with their annotation.
- A `let` declaration can be polymorphic only over type parameters it declares explicitly (for example `strm_nil[T]`). Those parameters are generalized into the scheme's `quantified` set, and unannotated lets stay monomorphic.

For `double`, `x : sint` and `+ : (sint, sint) -> sint` give `double : sint -> sint`, and applying it to `21` gives **`sint`**.

Real errors from the same checker: `"1 +"` raises `LambdaSyntaxError: Expected an expression`; `"1 + true"` raises `TypeCheckError: +: expected bool, got sint`; `"x + 1"` raises `TypeCheckError: unbound variable 'x'`.

### 4.4 Evaluation

`d0exp_evaluate` is an environment-based, call-by-value interpreter:
- Environments are immutable linked lists (`ENVcns(name, value, rest)`), and variable lookup walks the list, so the innermost binding wins.
- A `lam` evaluates to a closure `D0Vlam(env, lam)` that captures its defining environment; `fix` produces `D0Vfix`, which rebinds itself on each call for recursion.
- Application evaluates the function, then the argument, then the body in the closure's environment extended with the parameter.
- `lazy_make` builds a `D0Vlazy` that is forced, and memoized, by `lazy_eval`. That is what Assign08's streams were built on.

Our program evaluates to **`42`**, formatted by `d0val_format`, which prints closures only as `<lam>` or `<fix>`.

### 4.5 Compilation

`d0exp_compile` and `d0exp_compile_js` share one compiler design that flattens expressions into numbered temporaries. The real output for our program:

```python
def _lambda_main():
    def _v1(_a1):
        _v2 = (_a1 + _a1)
        return _v2
    _v3 = 21
    _v4 = _v1(_v3)
    return _v4
```

```javascript
function _lambda_main() {
  function _v1(_a1) { let _v2 = (_a1 + _a1); return _v2; }
  let _v3 = 21; let _v4 = _v1(_v3); return _v4;
}
```

### 4.6 The JSON-RPC bridge (Assign07)

`POST /rpc` accepts JSON-RPC 2.0 for `service.health`, `lambda.typecheck`, `lambda.interpret` and `lambda.compile`:
- It validates the envelope, the `params` object and a nonempty `source` of at most 20,000 characters.
- It always parses and type-checks before running anything. Errors map to `-32010` (syntax), `-32011` (type, including unbound variables), `-32012` (timeout) and the standard `-32700`, `-32600`, `-32601`, `-32602` and `-32603`.
- Interpretation runs in a separate worker process with a 5-second wall-clock deadline, and the process is terminated on expiry.
- Compilation returns code as text and never runs it.
- The service imports only `lambda3`. It has no database handle and never sees cookies or accounts.

## 5. Integration, evidence, and limitations

### 5.1 How a collection run stays honest

When the user clicks **Run**, the studio first copies each case's `{id, source, expected}` into a run snapshot. It sends each snapshot's source to `/rpc` one at a time and compares the outcome:
- A value expectation matches only an exact formatted value.
- A `syntax` or `type` expectation matches only `-32010` or `-32011` respectively.
- Timeouts and transport errors never count as a match.

Results are keyed by case ID and display the snapshot's source, so editing a case mid-run cannot relabel a result, and one failing case does not stop the rest.

The library service stores source as data and never executes it. Running user code inside the database service would give that code a path to account data and the database file, and would let a slow program block CRUD requests. Keeping execution in the separate `/rpc` worker process with a deadline keeps those concerns apart.

### 5.2 Testing strategy

Tests use `unittest` and drive the real Flask app through its HTTP test client against a fresh temporary SQLite file per test class. Password hashing is the real argon2id, with a test-only cheaper parameter set used only in the unit layers and labelled as such in `TESTING.md`. The LAMBDA3 service is the real Assign07 code. The layers:

| Layer | What it proves |
| --- | --- |
| Registration | Username format and normalization ("  Alice " equals "alice"); duplicate registration gets the same generic response; 14- vs 15-code-point boundary; 256 accepted and 257 rejected; blocklist and username-in-password rejected; NFC-equivalent passwords sign in |
| Login | Correct password succeeds; a wrong password and an unknown user return identical status and body; a corrupted stored verifier fails closed with the same generic error |
| Sessions | Cookie flags (`HttpOnly`, `SameSite`, `Path=/`, no `Domain`); the session ID changes across login; idle and absolute expiry tested with a controllable clock; logout revokes (an old cookie gets 401); password change revokes other sessions and rotates the current one; a session survives an app restart on the same database file |
| Rejection and disclosure | Missing, malformed, unknown, expired and revoked cookies get 401 JSON, never a redirect; responses and captured logs are scanned for the password, session ID, CSRF token and verifier strings |
| CSRF and Origin | Every unsafe route (register, login, logout, password, and every library and case mutation) returns 403 without the token, with a wrong token, with a pre-login token after login, or with a foreign or missing Origin; GETs never mutate |
| Route protection | Every library route, including nested case routes, returns 401 with no session |
| Isolation | User B cannot list, get, update or delete user A's programs, collections or cases, and gets the same 404 as an unknown ID; B replaying A's cursor gets 400; both users can own the same name |
| Assign09 regressions | Validation, duplicate names, revisions, 428/409, snapshot pagination under concurrent changes, concurrent same-revision updates (exactly one wins), case ordering, program delete leaving case snapshots intact |
| Throttling | The sixth failed login is throttled; the lockout expires after its bounded window (fake clock) and the correct password works again; the per-IP limit triggers 429 |
| Durability | Restart keeps data; SIGKILL inside a transaction leaves the old state and SIGKILL after commit leaves the new state, with `integrity_check` = ok; backup contains no sessions; restore is verified before replacing the database |
| Integration | Register and sign in with real argon2, save and reload a program, create a collection with an expected value (`fact(6)` → `720`) and an expected type error, run both through the real `/rpc`, and see both pass; a 401 mid-edit keeps unsaved text until re-login |

**Observed results:** the full suite has 83 tests (82 unit/HTTP tests plus 1 Playwright browser test) and all pass in about 4.4 s on the development machine. The integration test uses real Argon2id parameters and the real Assign07 LAMBDA3 service. Argon2id measured about 18 ms per hash and 17 ms per verify. Exact test names per requirement are in `TESTING.md`.

Which checks were run versus only written, and any failures, are recorded honestly in `TESTING.md`.

### 5.3 What could go wrong without each control

| Missing control | Consequence |
| --- | --- |
| Password hashing (or a fast hash) | A database or backup leak reveals passwords, or lets them be brute-forced at GPU speed |
| Generic login and registration errors | Attackers can enumerate valid usernames |
| Throttling | Online password guessing at full speed |
| Bounded lockout | An attacker could lock a victim out forever |
| Session rotation at login | Session fixation: an attacker plants a known session ID before the victim signs in |
| Server-side revocation | A stolen cookie keeps working after logout or a password change |
| HttpOnly cookie | Any XSS can steal the session |
| CSRF token plus Origin check | Another website could make a signed-in user's browser delete programs |
| `owner_id` from the session | A user could read or overwrite others' data by sending someone else's ID |
| Same 404 for foreign records | Attackers could probe which IDs exist |
| Cursor bound to owner | A leaked cursor would page through another user's snapshot |
| Transactions plus `synchronous=FULL` | A crash could leave a case added without the revision bump, or lose an acknowledged save |
| Stripping sessions from backups | Restoring a backup could revive old logins, or a leaked backup could hold usable session material |
| Separate LAMBDA3 worker with a deadline | An infinite loop in a test case could hang the database service, or user code could reach account data |
| Type checking before evaluation | Ill-typed programs would crash the interpreter mid-run instead of returning a clear `-32011` |

### 5.4 Limitations (stated honestly)

- No email verification, password reset, account recovery, MFA, identity proofing or admin tools. A forgotten password means a lost account.
- Throttling counters and pagination snapshots live in process memory: they reset on restart and would not be shared across several server processes.
- Loopback HTTP development runs without `Secure` and without the `__Host-` prefix. Any non-loopback deployment needs HTTPS, and public deployment was not done.
- SQLite has a single writer, which suits one local process but not a multi-server deployment.
- Account deletion is not implemented. Data is kept until the database file is removed, and backups keep data and verifiers until they are deleted.

## 6. One next improvement

I would move the rate limiter and the pagination snapshots into the database, or into a shared store, with expiry columns. Today an attacker can reset login throttles by forcing a restart, and running two server processes would give each its own counters and lose cursors when a request lands on the other process. Persisting them makes the security control as durable as the data it protects, and is the first step toward running more than one process. After that I would add WebAuthn or TOTP as a second factor, since passwords are currently the only factor.
