# Testing

Run from `assigns/09/` (needs `assigns/07/MySolution` and `assigns/07/LAMBDA3` next to it):

```sh
python -m unittest discover -s MySolution/tests -t MySolution -v
```

**Observed result:** 46 tests, all OK, in about 2 s (Python 3.13, Flask 3.1, Playwright Chromium). Without Playwright, the browser test is skipped and the other 45 still run.

API tests go through Flask's HTTP test client and create all their data through the public API. The integration and browser tests use the **real** LAMBDA3 service from Assign07, not a mock. `studio-screenshot.png` is the screenshot the browser test saved at the end of its run.

## Architecture

```text
 Browser: LAMBDA-studio (static/)
 ┌───────────────────────────────────────┐
 │ studio.js  UI, dirty state, conflicts │
 │   │                         │         │
 │   ▼                         ▼         │
 │ storage-adapter.js     lambda-client.js│
 └───┬─────────────────────────┬─────────┘
     │ REST /api/v1 (JSON,      │ JSON-RPC lambda.interpret
     │ ETag / If-Match)         │
     ▼                          ▼
 ┌───────────────────────┐   ┌──────────────────────────────┐
 │ DB service :8001       │   │ LAMBDA3 service :8000         │
 │ app.py      routes     │   │ lambda_service.py (CORS)      │
 │ validation.py          │   │  └─ Assign07 app.py/rpc.py    │
 │ service.py  rules      │   │       └─ service.py           │
 │ store.py    Store ABC  │   │            └─ LAMBDA3/lambda3 │
 │  └─ InMemoryStore      │   └──────────────────────────────┘
 │     (dicts + RLock)    │
 └───────────────────────┘
```

The database service never imports LAMBDA3, and only `storage-adapter.js` contains routes, HTTP methods and headers.

## Requirement → test

| # | Behavior | Tests (module.Class.method) |
| --- | --- | --- |
| 1 | Health, content types, malformed/invalid requests | `test_api_basics.TestBasics.test_health`, `test_unsupported_media_type`, `test_malformed_json`, `test_unknown_route_is_json_404`, `test_known_route_wrong_method_405`, `test_oversized_body_413`, `test_malformed_if_match_400`, `test_internal_error_hides_details`, `test_studio_served` |
| 2 | Program and collection CRUD | `test_crud.TestPrograms.test_create_get_list_update_delete`, `test_crud.TestCollections.test_create_get_list_update_delete` |
| 3 | Case add/update/delete and order | `test_crud.TestCases.test_add_update_delete_ordered`, `test_case_ids_unique_and_unknown_case` |
| 4 | Missing, wrong-type, blank, oversized, unknown fields | `test_validation.TestValidation.test_program_fields`, `test_collection_fields`, `test_case_fields_and_expected`, `test_query_parameters`, `test_limits_at_boundary_accepted` |
| 5 | Duplicate names, unknown IDs, page/cursor boundaries | `test_names_pagination.TestNames.*` (trimmed duplicates, per-collection case scope, unknown IDs, capacity), `TestPagination.test_boundaries_and_order`, `test_default_and_max_page`, `test_empty_list`, `test_snapshot_stable_under_changes`, `test_bad_cursors`, `test_cursor_expires` |
| 6 | Revision increments, stale conflicts, no partial mutation | `test_revisions.TestRevisions.test_increments_exactly_once`, `test_stale_update_and_delete`, `test_stale_collection_and_case_mutations`, `test_missing_if_match_428`, `test_404_beats_precondition`, `test_invalid_update_body_is_no_op`, `test_delete_does_not_create_revision`, `TestNames.test_duplicate_on_update_leaves_record_unchanged` |
| 7 | Concurrent same-revision updates: exactly one wins | `test_concurrency.TestConcurrency.test_concurrent_program_updates` (8 threads × 5 rounds), `test_concurrent_case_adds`, `test_concurrent_creates_same_name` |
| 8 | Collection delete removes cases; program delete keeps snapshots | `test_deletes.TestDeletes.test_collection_delete_removes_cases`, `test_program_delete_keeps_case_snapshot` |
| 9 | Studio-level integration with real LAMBDA3 | `test_integration.TestStudioIntegration.test_save_reload_and_run_collection`, `test_result_bound_to_snapshot_not_later_edit`, `test_timeout_or_transport_failure_never_matches`, `test_lambda_service_cors`; browser: `test_browser.StudioBrowserTest.test_program_conflict_and_collection_run` |

## Observed values

- **Integration run:** `fact 6` → value `720` PASS; `1 +` → syntax error PASS; `1 + true` → type error PASS; `2 + 2` expecting `5` → actual `4` FAIL; `(1, true)` PASS. Summary 4 / 5, and the run continued past the failure.
- **Concurrency:** for every race of 8 threads, the statuses were `[200, 409×7]` (`[201, 409×7]` for case adds and same-name creates), and the final revision was 2.
- **Snapshot paging:** after an add, an update and a delete between pages, page 2 still returned the captured representations, and a new chain showed the current data.
- **Browser:** save → reload in a new page → external update → Save shows the "revision 2" conflict banner while the local edits stay visible and the server copy is unchanged → "Reload server copy" clears the banner → a 2-case collection runs as "2 / 2 passed".

## Manual check (if Playwright is not installed)

1. Start both services (see README) and open http://127.0.0.1:8001/. The yellow banner says data is cleared when the service stops.
2. Click New, type a name and source. "● Unsaved changes" appears. Click Save: the program shows up in the list, and Run with LAMBDA3 shows the output.
3. Open the same program in a second tab, edit it there and save. Edit it in the first tab and save: a red conflict banner appears and your text stays. Click Reload server copy.
4. Create a collection, add a value case and a syntax-error case, edit one, delete one, Reload, then Run collection and check the PASS/FAIL table.
5. Stop the LAMBDA3 service and Run collection: every case shows FAIL ("unreachable") and the run still finishes.
