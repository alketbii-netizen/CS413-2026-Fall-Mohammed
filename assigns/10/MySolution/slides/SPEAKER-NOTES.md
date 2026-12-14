# Speaker notes: CS413 Final Project (about 15 minutes)

Use these as a guide and say it in your own words. Times are approximate.

**1. Title (0:20)**
Hi, I'm Mohammed Alketbi. This is my final project for CS413: LAMBDA-studio with password authentication and crash-resilient storage. I'll go through the design, the security, the storage, the LAMBDA3 language underneath, and the tests that back all of it up.

**2. Goal (0:40)**
In Assignment 9 the studio was single-user and kept everything in memory, so a restart wiped it. This project turns it into a multi-user app. People register and sign in with a password, the server keeps track of who they are with a session, and every record belongs to one account. Data now lives in SQLite, so it survives restarts and crashes. I kept the whole Assignment 9 API as it was. LAMBDA code still only runs in the separate Assignment 7 service, never inside the database service.

**3. Architecture (0:50)**
Everything runs from one origin, so there's no CORS to worry about. The browser has three adapters. The auth adapter tracks whether I'm signed in and holds the CSRF token. The storage adapter does all the REST calls. The lambda client talks JSON-RPC to the LAMBDA3 service. On the server, every request goes through the security layer first: Origin check, CSRF check, session lookup and throttling. Then it reaches the auth service or the library service, then the store interface, and finally SQLite. The /rpc service sits to the side with no database access.

**4. Tracing Save (1:00)**
Here's one click end to end. When I press Save, the UI asks the storage adapter to update the program. The adapter sends a PUT with the If-Match revision and the CSRF token, and the browser attaches the session cookie by itself; JavaScript can't even read it. The server checks the Origin, hashes the cookie and looks up the session, which gives it my owner ID. Then it checks the CSRF token. The store opens a transaction and selects the program by ID and owner. If it's someone else's, I get a 404. If the revision is stale, a 409. Otherwise it updates and commits, and only then does the UI clear the unsaved marker.

**5. Registration and sign-in (0:50)**
Before signing in, the page gets an anonymous CSRF token. Usernames are trimmed and compared case-insensitively. Registration gives the same generic answer whether or not the name is taken, so you can't use it to find accounts. Sign-in gives exactly the same error for a wrong password, an unknown user, or even a corrupted stored hash. On success the old session is thrown away and a brand-new one is created, which stops session fixation.

**6. Passwords (0:50)**
Passwords are 15 to 256 characters, with no silly composition rules. Paste and password managers work. I NFC-normalize first so the same accented character typed two different ways still matches. Common passwords and ones containing the username are blocked with a clear message. Hashing is argon2id with 19 MiB of memory, 2 iterations and 1 lane, through the argon2-cffi library. The parameters are stored inside each hash, so I can upgrade them later. Failed logins are throttled per account and per IP, and the lockout is always capped at 15 minutes, so nobody can lock someone out forever.

**7. Sessions (0:40)**
The session ID is 256 random bits, and the database only stores its hash, so a leaked database doesn't give anyone a working cookie. Sessions expire after 30 idle minutes or 12 hours total. They rotate on login and on password change, and a password change also logs out every other session. Because they're stored durably, a restart doesn't log people out. The cookie is HttpOnly, SameSite Lax, and has no Domain.

**8. CSRF (0:40)**
Cookies are sent automatically, so another site could try to make my browser delete things. Every POST, PUT and DELETE needs two things: an Origin header that exactly matches the app, and the CSRF token tied to my session. After login the old token stops working. Secrets like passwords, session IDs and tokens are never logged and never stored in browser storage.

**9. Authorization (0:40)**
The owner ID only ever comes from the session; the API refuses an owner field in a request. Every query filters by owner. If user B asks for user A's program, B gets exactly the same 404 as for an ID that doesn't exist, so B can't even tell it exists. Names are unique per user, capacity is per user, and a pagination cursor only works for the user who created it.

**10. REST API (0:30)**
All the Assignment 9 behavior is still there: ETags, If-Match with 428 and 409, revisions going up by one, and snapshot pagination. The new error codes are 401 for authentication, 403 for CSRF, and 429 for rate limiting. The API never redirects to an HTML page.

**11. Schema (0:40)**
These are the tables. Accounts hold the username, a normalized key and the argon2 hash. Sessions hold only hashes and timestamps. Programs and collections each have an owner and a uniqueness index on owner plus name. Cases hang off a collection with a cascade delete and keep their position for ordering. Migrations are numbered and tracked in schema_version.

**12. Durability (0:50)**
Every connection turns on foreign keys, WAL mode, and synchronous FULL, so a success response means the data is really on disk. Each change is one transaction. To prove it, a test starts a child process, has it stall in the middle of a transaction, and kills it. When we reopen, the integrity check says OK and the old data is untouched. If we kill it right after the commit, the new data is fully there.

**13. Backup and restore (0:40)**
Backup uses SQLite's online backup API, so it works while the server is running, and writes to a separate file. I strip the sessions out of the copy, so a restore never brings old logins back. Verify runs the integrity checks, and restore verifies first and then swaps the file in. Backups still contain password hashes, so they need to be protected.

**14. LAMBDA3 example (1:00)**
Now the language itself, using a real run. The source `let double = lam x => x + x in double(21)` gets tokenized into keywords, names and symbols, then parsed into this AST: a let binding a lambda, then an application. The type checker figures out that `double` takes an int and returns an int, so the whole thing is `sint`. The evaluator gives 42. The compiler turns it into this Python, where each step becomes a numbered temporary. Below that you can see a syntax error and an unbound-variable type error from the same code.

**15. Inside LAMBDA3 (0:50)**
The tokenizer is one regular expression with named groups. The parser is recursive descent, with one function per precedence level, so multiplication binds tighter than addition. The type checker creates type variables and unifies them, with an occurs check. Functions can be polymorphic only over type parameters they declare explicitly. The evaluator is call-by-value with closures that capture their environment, and lazy values are memoized. The same AST also compiles to JavaScript.

**16. RPC bridge (0:40)**
The studio runs tests through the Assignment 7 JSON-RPC service. It always parses and type-checks first, returns -32010 for syntax errors and -32011 for type errors, and runs programs in a separate process with a 5-second limit, so an infinite loop can't freeze anything. Before a run, the studio snapshots each case's ID and source, so results stay tied to the right case even if I edit while it's running.

**17. Testing strategy (1:30)**
Testing was the core of this project. All tests go through the real HTTP layer with a fresh database file. Integration uses the real argon2 and the real LAMBDA3, with no mocks.
- Registration tests check normalization, the generic duplicate response, the exact 15 and 256 boundaries, the blocklist, and that NFC-equivalent passwords match.
- Login tests prove that a wrong password and an unknown user get byte-identical responses, and that a broken stored hash fails closed.
- Session tests check the cookie flags, that the ID changes at login, expiry with a fake clock, that logout really revokes, and that a password change kills the other sessions.
- Disclosure tests scan both responses and captured logs for the password, session ID, token and hash.
- CSRF tests hit every unsafe route with no token, a wrong token, an old token, and a wrong Origin.
- Isolation tests have a second user attack the first user's IDs and cursor.
- I reran the Assignment 9 tests per account, tested that throttling recovers after its window, and ran the crash and backup tests.

**18. Evidence (1:00)**
Here are some concrete results. The wrong-password and unknown-user responses match exactly. Every unsafe route rejects bad CSRF. User B gets the same 404 as for a nonexistent ID. The killed transaction leaves a clean database. And the full studio flow works: register, sign in, save and reload a program, then run one value case and one type-error case through the real LAMBDA3, and both pass. The exact counts and which tests were run are in TESTING.md. *(Read the numbers from TESTING.md here.)*

**19. Limitations (0:40)**
To be honest about the limits: there's no email verification, password reset, account recovery or MFA. A forgotten password means a lost account. Rate-limit counters and cursor snapshots live in memory, so a restart resets them. This only runs on loopback HTTP; a real deployment needs HTTPS and the `__Host-` cookie. The next thing I'd do is move throttling and snapshots into the database, so a restart can't reset them and more than one server process could share them, and after that add a second factor.

**20. Close (0:10)**
That's the project. Thanks, and I'm happy to take questions.
