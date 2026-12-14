# Testing — Assign10

Command, run from `assigns/10/`:

```sh
python -m unittest discover -s MySolution/tests -t MySolution -v
```

**Observed result:** 83 tests, all passing, in about 4.4 s on the development machine (Python 3.13, Flask 3.1, argon2-cffi 25.1, Playwright Chromium). Without Playwright, 82 run and the browser test skips.

**What each test uses:**
- **Test-only fixtures** (`tests/helpers.py`): a fresh temporary SQLite file per test; `STUDIO_TEST_FAST_HASH=1` (cheap Argon2); injectable clocks for session expiry and throttling.
- **Accounts:** created only through the public register/login API, except fault-injection tests that say so.
- **No mocks for success paths:** `test_integration.py` uses the real Argon2id parameters and the real Assign07 LAMBDA3 service through `POST /rpc`. `test_browser.py` drives the real pages in Chromium.

## Requirement → tests

| # | Requirement | Tests (file :: test) | Observed |
|---|---|---|---|
| 1 | Registration validation, duplicates, length, blocklist, NFC, password change | `test_registration` :: `test_username_rules`, `test_duplicate_is_generic`, `test_password_length_bounds` (14 rejected, 15 and 256 accepted, 257 rejected, no truncation), `test_blocklist_and_username`, `test_nfc_normalization` (NFD register, NFC login), `test_register_requires_csrf_and_rejects_owner_fields`, `TestPasswordChange.test_change_flow` | pass |
| 2 | Correct/wrong password, unknown user identical, fail-closed verifier | `test_login` :: `test_success_returns_public_info_and_csrf`, `test_wrong_password_and_unknown_user_identical`, `test_malformed_verifier_fails_closed` (4 corrupt values), `test_rehash_upgrade_after_login` | pass |
| 3 | Cookie flags, rotation, expiry, logout, password-change revocation, restart | `test_sessions` :: `test_cookie_flags` (HttpOnly, SameSite=Lax, Path=/, no Domain, only hash stored), `test_https_origin_uses_host_prefix_and_secure`, `test_rotation_on_login`, `test_idle_and_absolute_expiry`, `test_logout_revokes`, `test_password_change_revokes_others_rotates_current`, `test_sessions_survive_restart` | pass |
| 4 | Missing/malformed/expired/revoked sessions; no secret disclosure | `test_session_rejection` :: `test_missing_malformed_expired_revoked`, `test_no_secret_disclosure_in_responses_or_logs` (scans bodies and captured logs for password, session ID, CSRF token, verifier, `$argon2`) | pass |
| 5 | CSRF and Origin on every state change; GET does not mutate | `test_csrf` :: `test_pre_auth_routes`, `test_every_authenticated_mutation` (11 routes × 5 bad variants each → 403, state unchanged), `test_safe_reads_do_not_mutate` | pass |
| 6 | All database routes require a session | `test_route_protection` :: `test_all_routes_401_without_session` (16 routes, including nested cases) | pass |
| 7 | Cross-account isolation, cursors | `test_isolation` :: `test_cross_account_is_not_found` (9 operations; response identical to an unknown ID, 404 even without If-Match), `test_names_scoped_per_account`, `test_cursor_bound_to_account` | pass |
| 8 | Assign09 behavior per account | The Assign09 suites rerun signed in: `test_api_basics`, `test_crud`, `test_validation`, `test_names_pagination`, `test_revisions`, `test_concurrency` (8-thread races, exactly one winner), `test_deletes`; plus `test_atomicity` :: `test_failing_case_mutation_rolls_back` (failure injected between DELETE and INSERT of case rows → 500, collection unchanged), `test_case_snapshot_unaffected_by_program_delete`, `test_collection_delete_removes_case_rows` | pass |
| 9 | Throttling, never permanent | `test_throttling` :: `test_account_lockout_is_temporary`, `test_attacker_cannot_lock_forever`, `test_unknown_username_also_throttled_identically`, `test_per_ip_limit` | pass |
| 10 | Restart, crash, integrity, backup/restore | `test_durability` :: `test_data_survives_restart`, `test_crash_inside_transaction_leaves_prior_state` (subprocess deletes case rows mid-transaction then `os._exit(9)`; `dbctl check` ok, prior state intact), `test_backup_restore_roundtrip` (backup has 0 sessions and 0 CSRF rows, raw session ID absent from file bytes, restore round-trip, old session not revived), `test_restore_rejects_corrupt_backup`, `test_backup_refuses_live_file` | pass |
| 11 | Studio flow with real Argon2 and real LAMBDA3; edits survive 401 | `test_integration` :: `test_full_flow` (verifier has `m=19456,t=2,p=1`; fact 6 → `720`, `1 +` → syntax, `1 + true` → type, all PASS, results keyed by case ID), `test_unsaved_edit_survives_401`; `test_browser` :: `test_flow` (Chromium: /studio redirects to /signin, register, sign in, `document.cookie` empty, save and reload a program, session revoked while editing → sign-in dialog, edited text still in the editor, re-auth saves it as revision 2, collection with a value case and a syntax-error case → "2 / 2 passed") | pass |

Additional observed values:
- Argon2id (19 MiB, t=2, p=1): about 18 ms per hash and 17 ms per verify on the development machine.
- The full 8×8 suite above took 4.4 s.

**What was not tested automatically:** HTTPS deployment (only `cookie_config` is unit-tested for the `__Host-`/`Secure` choice), a real power loss (simulated by `os._exit` inside an open transaction), and multi-process deployment.

## Architecture

```text
 Browser
 ├─ /signin, /register forms ──► auth-adapter.js ─────────► /api/v1/auth/*   (CSRF token kept in memory only)
 │                                                             │
 ├─ studio.js (UI) ─► storage-adapter.js ─► /api/v1/programs|collections|cases
 │        │              (X-CSRF-Token, If-Match, typed errors, 401 → re-auth dialog)
 │        └─► lambda-client.js ─► POST /rpc
 │
 Flask app (one origin, 127.0.0.1:8001)
 ├─ gate (before_request): session cookie ─► sessions.py (sha256 lookup, idle/absolute expiry)
 │                         unsafe method  ─► csrf.py (exact Origin + X-CSRF-Token)
 ├─ auth/service.py ─► passwords.py (NFC, policy, blocklist, Argon2id verifier) · ratelimit.py
 ├─ routes ─► service.py (Assign09 rules, owner = session.user_id) ─► Store interface ─► SqliteStore
 │                                                                              │ BEGIN IMMEDIATE … COMMIT
 │                                                              SQLite (WAL, synchronous=FULL, FKs on)
 │                                                              users · sessions · csrf_contexts ·
 │                                                              programs · collections · cases (per owner)
 └─ rpc_bridge.py ─► Assign07 rpc.handle_payload ─► LAMBDA3 (parse → type-check → evaluate in worker)
                     (no database access)
 tools/dbctl.py: init · check · backup (online, sessions stripped) · restore (validated first)
```
