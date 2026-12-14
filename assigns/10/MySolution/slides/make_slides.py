"""Build CS413-Final-Slides.pdf (16:9) with reportlab.

    python MySolution/slides/make_slides.py      (from assigns/10/)
"""
from pathlib import Path
from reportlab.lib.colors import HexColor
from reportlab.pdfgen import canvas

W, H = 960, 540
OUT = Path(__file__).resolve().parent / "CS413-Final-Slides.pdf"
INK, ACC, MUTED = HexColor("#1b1f24"), HexColor("#b42318"), HexColor("#5b616b")
CODEBG = HexColor("#f3f4f6")

# ("bullets", title, [lines])  lines starting with two spaces = sub-point
# ("code", title, [lines], optional caption)
SLIDES = [
    ("title", "Password-Authenticated, Crash-Resilient LAMBDA-studio",
     ["CS413 Final Project (Assignment 10)", "Mohammed Alketbi — Boston University, Fall 2026"]),
    ("bullets", "Goal and what changed from Assign09", [
        "Assign09: single-user, in-memory library of LAMBDA programs and test collections.",
        "Assign10 adds: accounts, password sign-in, server-side sessions, CSRF protection,",
        "  per-user data ownership, and a durable SQLite store that survives crashes.",
        "Kept: the whole Assign09 REST API (ETag, If-Match, revisions, pagination).",
        "Kept: LAMBDA3 runs only in the separate Assign07 /rpc service, never in the DB service.",
    ]),
    ("code", "Architecture", [
        "Browser (one origin: http://127.0.0.1:8001)",
        "  sign-in / register forms     studio UI",
        "  auth-adapter (CSRF token)    storage-adapter (REST)    lambda-client (JSON-RPC)",
        "        |  HttpOnly cookie + X-CSRF-Token  |                    |",
        "        v                                  v                    v",
        "  Flask routes -> security layer: Origin, CSRF, session->owner_id, throttle",
        "        |-> auth service ---> argon2id verifier                POST /rpc",
        "        |-> library service (Assign09 rules, owner-scoped)     (no DB access)",
        "              -> Store interface -> SqliteStore                 lambda3.py worker",
        "                    -> SQLite (WAL, synchronous=FULL, FKs on)   (5 s deadline)",
    ]),
    ("bullets", "Tracing one click: Save program", [
        "UI -> storage-adapter: PUT /api/v1/programs/{id}, If-Match: \"3\", X-CSRF-Token.",
        "Browser attaches the HttpOnly session cookie by itself (JS cannot read it).",
        "Server: Origin must equal app origin -> else 403.",
        "sha256(cookie) looked up in sessions: not revoked, not idle/absolute-expired -> owner_id.",
        "CSRF token compared (constant time) with the session's token hash -> else 403.",
        "SqliteStore: BEGIN IMMEDIATE; SELECT ... WHERE id=? AND owner_id=?",
        "  missing or other user's -> 404; stale revision -> 409; else UPDATE, COMMIT.",
        "200 + ETag: \"4\"; the UI clears its 'unsaved' marker only now.",
    ]),
    ("bullets", "Registration and sign-in", [
        "GET /api/v1/auth/csrf -> anonymous CSRF context + short-lived token.",
        "Register: username trimmed, compared case-insensitively, 3-32 of [A-Za-z0-9_-].",
        "  Taken or new -> same generic 202 'If available, the account was created'.",
        "Login: argon2 verify (dummy hash for unknown users -> similar timing).",
        "  Wrong password = unknown user = broken verifier -> identical 401 invalid_credentials.",
        "On success: old session revoked, new 256-bit session, new session-bound CSRF token.",
        "Logout revokes server-side; me returns only {id, username}.",
    ]),
    ("bullets", "Password policy and argon2id", [
        "15 to 256 Unicode code points after NFC normalization; no composition rules.",
        "Spaces, Unicode, paste and password managers all allowed (autocomplete attributes).",
        "Blocklist of common/context passwords + must not contain the username.",
        "argon2-cffi PasswordHasher: argon2id, m = 19 MiB, t = 2, p = 1 (OWASP minimum).",
        "Stored as $argon2id$v=19$m=19456,t=2,p=1$salt$hash -> parameters travel with hash.",
        "check_needs_rehash after login upgrades old hashes. Never returned, never logged.",
        "Throttle: 5 failures/15 min per account -> lockout 30 s doubling to max 15 min;",
        "  30 attempts/min per IP -> 429. Always bounded: no permanent lockout.",
    ]),
    ("bullets", "Sessions and cookies", [
        "ID = secrets.token_urlsafe(32): 256 bits from the OS random source.",
        "DB stores only sha256(ID), user_id, created, last_seen, expires, revoked, csrf_hash.",
        "Idle timeout 30 min; absolute lifetime 12 h; checked on every request.",
        "Rotated at login and password change; password change revokes all other sessions.",
        "Durable: sessions survive a restart until they expire.",
        "Cookie: HttpOnly; SameSite=Lax; Path=/; no Domain.",
        "  HTTPS: __Host-studio_session + Secure. Loopback HTTP dev: studio_session only.",
    ]),
    ("bullets", "CSRF and Origin validation", [
        "Cookies are ambient, so every POST/PUT/DELETE needs two checks:",
        "  1. Origin header must exactly equal the configured app origin.",
        "  2. X-CSRF-Token must match the token bound to the session (or anon context).",
        "Pre-login token stops working after login; a fresh token is issued.",
        "SameSite=Lax is defense in depth, not the main control. No GET changes state.",
        "Never logged / never in browser storage: passwords, session IDs, CSRF tokens, verifiers.",
        "CSRF token lives only in a JavaScript variable inside auth-adapter.",
    ]),
    ("bullets", "Authorization: every record has one owner", [
        "owner_id comes only from the validated session, never from body/query/path.",
        "Every library query has AND owner_id = ?; cases are reached through their collection.",
        "User B asking for user A's record -> the same 404 as an unknown ID.",
        "Names unique per owner: UNIQUE(owner_id, name_key).",
        "Capacity is per account (1,000 programs, 1,000 collections).",
        "Cursor snapshots remember their owner; replaying another user's cursor -> 400.",
    ]),
    ("bullets", "REST API retained from Assign09", [
        "Same routes and schemas under /api/v1: programs, collections, nested cases.",
        "Strong ETag \"N\"; If-Match required: missing 428, stale 409 + current_revision.",
        "Revision +1 per successful update; case changes bump the collection.",
        "Opaque cursors over a snapshot taken on page 1; in memory, 10 min idle, lost on restart.",
        "JSON error envelope; new codes: authentication_required 401, csrf_failed 403,",
        "  rate_limited 429, invalid_credentials 401. API never redirects to HTML.",
    ]),
    ("code", "SQLite schema", [
        "users(id PK, username, username_key UNIQUE, password_hash, created_at, updated_at)",
        "sessions(id_hash PK, user_id FK, csrf_hash, created_at, last_seen_at,",
        "         expires_at, revoked_at)",
        "csrf_contexts(id_hash PK, token_hash, expires_at)",
        "programs(id PK, owner_id FK, name, name_key, source, description,",
        "         created_at, updated_at, revision, UNIQUE(owner_id, name_key))",
        "collections(id PK, owner_id FK, name, name_key, description, ... revision)",
        "cases(collection_id FK ON DELETE CASCADE, id, position, name, source,",
        "      expected_json, description, PRIMARY KEY(collection_id, id))",
        "schema_version(version) + numbered migrations applied at start-up",
    ]),
    ("bullets", "Transactions, durability and the crash test", [
        "Every connection: foreign_keys=ON, journal_mode=WAL, synchronous=FULL.",
        "Each mutation = one BEGIN IMMEDIATE ... COMMIT; a 2xx means it is on disk.",
        "Errors roll back and return 500, never a fake success.",
        "Crash test: child process stalls inside a transaction and is SIGKILLed.",
        "  Reopen: integrity_check = ok, foreign_key_check empty, old state intact.",
        "Kill right after COMMIT -> complete new state is present.",
    ]),
    ("code", "Backup and restore", [
        "python MySolution/tools/dbctl.py backup  backups/studio-YYYYmmdd.db",
        "python MySolution/tools/dbctl.py check   backups/studio-YYYYmmdd.db",
        "python MySolution/tools/dbctl.py restore backups/studio-YYYYmmdd.db",
        "",
        "backup : SQLite online backup API -> file outside the live DB path",
        "         sessions + csrf_contexts deleted from the copy, then VACUUM",
        "verify : integrity_check, foreign_key_check, schema version",
        "restore: verify first, then atomic rename; no session is ever revived",
    ]),
    ("code", "LAMBDA3 pipeline on a real example", [
        "source : let double = lam (x: sint) => x + x in double(21) end",
        "tokens : let name:double = lam ( name:x : name:sint ) => name:x + name:x",
        "         in name:double ( int:21 ) end EOF",
        "AST    : D0Elets([D0Cval('double', D0Elam('x', D0Eop2('+', x, x), ann=sint))],",
        "                 D0Eapp(D0Evar('double'), D0Eint(21)))",
        "type   : sint      (double : sint -> sint by unification)",
        "value  : 42        (call-by-value, closures over ENVcns environments)",
        "python : def _v1(_a1): _v2 = (_a1 + _a1); return _v2  ...  _v4 = _v1(21)",
        "errors : '1 +' -> LambdaSyntaxError     'x + 1' -> TypeCheckError unbound x",
    ]),
    ("bullets", "Inside LAMBDA3", [
        "Tokenizer: one regex with named groups; keywords/symbols become their own kinds.",
        "Parser: recursive descent, one level per precedence:",
        "  expression -> comparison -> additive -> multiplicative -> unary -> postfix -> atom.",
        "Type checker: metavariables + unify with occurs check; explicit type parameters",
        "  generalized at let; errors raise TypeCheckError.",
        "Evaluator: call-by-value; D0Vlam/D0Vfix closures; memoized lazy values.",
        "Compilers: same AST flattened into temporaries for Python and JavaScript.",
    ]),
    ("bullets", "The JSON-RPC bridge (Assign07)", [
        "POST /rpc: service.health, lambda.typecheck, lambda.interpret, lambda.compile.",
        "Source limit 20,000 characters; always parse + type-check first.",
        "Errors: -32010 syntax, -32011 type (incl. unbound), -32012 timeout, + standard codes.",
        "Interpret runs in a worker process with a 5 s deadline, terminated on expiry.",
        "Compile returns code as text; never runs it. No database, cookies or accounts.",
        "Collection run: snapshot {id, source, expected} first; results stay tied to the case.",
    ]),
    ("bullets", "Testing strategy", [
        "unittest through Flask's HTTP test client, fresh temporary SQLite file per class.",
        "Real argon2id and real LAMBDA3 in the integration flow (no mocks there).",
        "Layers: registration, login, sessions, rejection/disclosure, CSRF/Origin,",
        "  route protection, cross-user isolation, Assign09 regressions, throttling,",
        "  durability (restart, SIGKILL mid-transaction, backup/restore), integration.",
        "Disclosure tests scan responses AND captured logs for secrets.",
        "Fake clock for idle/absolute expiry and lockout windows.",
    ]),
    ("bullets", "Test evidence", [
        "Wrong password vs unknown user: identical status and body.",
        "Every unsafe route: 403 without token, wrong token, old token, foreign Origin.",
        "User B on user A's IDs: same 404 bytes as an unknown ID; cursor replay -> 400.",
        "SIGKILL mid-transaction: integrity ok, old revision and cases intact.",
        "Studio flow: register, sign in, save/reload program, run value + type-error cases",
        "  through real /rpc -> both pass; 401 mid-edit keeps unsaved text.",
        "Results: 83 tests, all pass (~4.4 s); real Argon2id + real LAMBDA3 in integration.",
    ]),
    ("bullets", "Limitations and next improvement", [
        "No email verification, password reset, recovery, MFA or identity proofing.",
        "Throttle counters and cursor snapshots are in memory: reset on restart.",
        "Loopback HTTP only; public deployment would need HTTPS + __Host- cookie.",
        "SQLite has one writer; account deletion not implemented.",
        "Next: move throttling + snapshots into the database so a restart cannot",
        "  reset them and several processes can share them; then add WebAuthn/TOTP.",
    ]),
    ("title", "Thank you", ["Questions?", "Code, tests and docs: assigns/10/MySolution"]),
]


def main():
    c = canvas.Canvas(str(OUT), pagesize=(W, H))
    c.setTitle("CS413 Final — LAMBDA-studio")
    for i, slide in enumerate(SLIDES, 1):
        c.setFillColor(HexColor("#ffffff")); c.rect(0, 0, W, H, stroke=0, fill=1)
        kind = slide[0]
        if kind == "title":
            _, title, subs = slide
            c.setFillColor(ACC); c.rect(60, 330, 80, 6, stroke=0, fill=1)
            c.setFont("Helvetica-Bold", 34); c.setFillColor(INK)
            words, line, lines = title.split(), "", []
            for w in words:
                if c.stringWidth((line + " " + w).strip(), "Helvetica-Bold", 34) > 820:
                    lines.append(line); line = w
                else:
                    line = (line + " " + w).strip()
            lines.append(line)
            y = 280
            for l in lines:
                c.drawString(60, y, l); y -= 44
            c.setFont("Helvetica", 18); c.setFillColor(MUTED)
            for s in subs:
                y -= 8; c.drawString(60, y, s); y -= 20
        else:
            title, lines = slide[1], slide[2]
            c.setFillColor(ACC); c.rect(60, H - 72, 50, 5, stroke=0, fill=1)
            c.setFont("Helvetica-Bold", 28); c.setFillColor(INK)
            c.drawString(60, H - 108, title)
            if kind == "code":
                size = 13 if max(len(l) for l in lines) > 86 else 14
                box_h = len(lines) * (size + 9) + 24
                c.setFillColor(CODEBG)
                c.roundRect(48, H - 140 - box_h, W - 96, box_h, 8, stroke=0, fill=1)
                y = H - 140 - 26
                for line in lines:
                    c.setFont("Courier", size); c.setFillColor(INK)
                    c.drawString(64, y, line)
                    y -= size + 9
            else:
                y = H - 162
                for line in lines:
                    sub = line.startswith("  ")
                    text = line.strip()
                    size = 17
                    while c.stringWidth(text, "Helvetica", size) > (790 if sub else 810) and size > 12:
                        size -= 1
                    c.setFont("Helvetica", size)
                    if sub:
                        c.setFillColor(MUTED); c.drawString(100, y, text)
                    else:
                        c.setFillColor(ACC); c.circle(68, y + 6, 3, stroke=0, fill=1)
                        c.setFillColor(INK); c.drawString(82, y, text)
                    y -= 37
        c.setFont("Helvetica", 10); c.setFillColor(MUTED)
        c.drawRightString(W - 40, 24, f"{i} / {len(SLIDES)}")
        c.drawString(60, 24, "CS413 Final Project — Mohammed Alketbi")
        c.showPage()
    c.save()
    print(OUT)


if __name__ == "__main__":
    main()
