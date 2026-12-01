# Assign09 — In-Memory Database Service for LAMBDA-studio

Mohammed Alketbi. Python 3.12+ (tested with 3.13), Flask 3.1. The optional browser test uses Playwright.

> **Data lives only in server memory and is cleared when the service stops.** No files, SQLite or browser storage are used. The studio shows this warning permanently.

## Layout

```text
MySolution/
  server/app.py         HTTP routes only (Flask), error handlers, serves the studio
  server/validation.py  request body / query / If-Match validation
  server/service.py     business rules: uniqueness, revisions, preconditions, capacity, snapshot paging
  server/store.py       Store interface + InMemoryStore (dicts + one RLock)
  server/limits.py      documented limits
  static/               studio: index.html, studio.js (UI), storage-adapter.js (all REST details),
                        lambda-client.js (LAMBDA3 JSON-RPC), style.css
  lambda_service.py     starts the real Assign07 LAMBDA3 service (../../07/MySolution) with CORS
  tests/                API, concurrency, integration (real LAMBDA3) and browser tests
  API.md  openapi.json  TESTING.md  AI-TRANSCRIPT.md
```

The integration test and the studio's Run buttons need this repository layout: `assigns/07/MySolution` (my Assign07 service) and `assigns/07/LAMBDA3`.

## Setup

```sh
cd assigns/09
python -m pip install -r MySolution/requirements.txt
# optional, for the browser test:
python -m pip install playwright && python -m playwright install chromium
```

On Windows, use `py -3.13` in place of `python`.

## Start (two terminals, from `assigns/09/`)

```sh
python MySolution/lambda_service.py      # LAMBDA3 JSON-RPC  -> http://127.0.0.1:8000/rpc
python MySolution/server/app.py          # database + studio -> http://127.0.0.1:8001/
```

Open **http://127.0.0.1:8001/**. The REST API is at `http://127.0.0.1:8001/api/v1`. The LAMBDA3 URL can be changed in the studio header.

## Test

```sh
python -m unittest discover -s MySolution/tests -t MySolution -v
```

This runs 46 tests in about 2 s. The browser test skips itself without Playwright.

## Limits

| Limit | Value |
| --- | --- |
| name | 200 characters (trimmed) |
| source / expected value | 20,000 characters |
| description | 2,000 characters |
| page size | 1–100 (default 50) |
| cases per collection | 200 |
| programs / collections | 1,000 each |
| request body | 256 KiB |
| list snapshots | 256, 10 min idle lifetime |

## Studio workflows

1. **Programs:** list, New, edit, Save, open, Reload, Delete, Run with LAMBDA3. "● Unsaved changes" marks edits, and the browser warns before you leave the page with unsaved edits.
2. **Conflicts:** if the server copy changed, Save shows a red banner with the current revision and keeps your edits. Nothing is overwritten. **Reload server copy** loads the newer version.
3. **Collections:** create; add, edit and delete cases (expected value, syntax error or type error); Reload from the service.
4. **Run collection:** cases are snapshotted (id, source, expectation), then sent one by one to LAMBDA3's `lambda.interpret`. The result is a per-case PASS/FAIL table and an "N / M passed" summary. A failure or an unreachable service marks that case FAIL and the run continues.

## curl examples

```sh
curl -s http://127.0.0.1:8001/api/v1/health
curl -si -X POST http://127.0.0.1:8001/api/v1/programs -H "Content-Type: application/json" \
  -d '{"name":"answer","source":"6 * 7"}'
curl -s "http://127.0.0.1:8001/api/v1/programs?limit=10"
curl -si -X PUT http://127.0.0.1:8001/api/v1/programs/<id> -H "Content-Type: application/json" \
  -H 'If-Match: "1"' -d '{"name":"answer","source":"6 * 8"}'
curl -si -X DELETE http://127.0.0.1:8001/api/v1/programs/<id> -H 'If-Match: "2"'
```

In PowerShell, use `curl.exe` and escape the inner quotes, or use `Invoke-RestMethod`.

## Limitations

- Single process, local, with no authentication. All data and cursors vanish on restart.
- No export/import extension.
- Execution needs the separate Assign07 LAMBDA3 service.
