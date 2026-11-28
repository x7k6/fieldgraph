# Verification runbook

Run `make setup` once, then `make verify` from the repository root. No service
needs to be running beforehand. Stop any service using the **default sample
DB** before running the sample check. All other tests use isolated temporary
directories. Nothing is uploaded outside the machine.

## Completed run — 2026-11-27

`make setup` installed the locked dependencies into a fresh virtual environment
and clean npm installation. `make verify` completed on macOS arm64, Python
3.12.2, SQLite 3.46.0, Node 26.8.2 and Chromium 159:

| Suite | Result |
| --- | --- |
| Pytest (including 8 real-server integration cases) | 60 passed; 0 failed or skipped |
| Additional Playwright UI scenarios with controlled API fixtures | 5 passed; 0 failed or skipped |
| Production and Vite dashboards on the full sample | Both returned valid API JSON and displayed 233 documents; no browser console errors or external HTTP requests |
| Shutdown | Both temporary servers terminated and were reaped |

The live suite includes an exact citation on physical line 142, beyond the
reader's first 100 passages. Reloading a citation and paging through the source
also retained its originating search in eight consecutive regression runs.

## Verified sample index

The initial clean scan of `data/sample_vault` produced this persistent index:

| Check | Observed |
| --- | ---: |
| Markdown / CSV / Python / JavaScript files | 65 / 56 / 56 / 56 |
| Indexed documents | 233 |
| Chunks with FTS postings and local vectors | 1,228 |
| Document / entity nodes | 233 / 45 |
| `mentions` / `co_occurs` edges | 1,859 / 332 |
| Total edges with independently verified weights | 2,191 |
| Files unchanged on immediate rescan | 233 |
| Parse errors / foreign-key violations | 0 / 0 |

The dataset consists solely of generated field observations. A vault with your
own documents will produce different counts.

## What a passing run establishes

1. **Sample corpus → disk.** The generator writes an interconnected collection
   of real, parseable research files. The sample verifier starts a temporary
   loopback Uvicorn process with polling disabled. It posts a full scan, compares
   the paginated document inventory with the actual source tree, and rescans to
   distinguish an unchanged file from a second copy.
2. **Disk → evidence.** A graph overview must have valid endpoints; traversing a
   node must reach actual sources. A query derived from the corpus must return a
   bracketed citation. For text formats, the excerpt must occur within the
   reported inclusive lines of the original file.
3. **Durability.** The sample server is stopped. A separate SQLite connection
   opens the DB read-only, runs integrity and foreign key checks, and verifies
   that actual FTS posting IDs (via `fts5vocab`) match all stored chunk IDs.
   Every sample chunk must have a sparse vector, and every edge and its weight
   must match an independent aggregation of the original chunk-level evidence.
4. **Application behavior.** Pytest exercises the engine and REST contract on
   independent vaults, including failures and subsequent updates, in addition to
   happy paths. File-watch tests have bounded deadlines; they check the resulting
   indexed state rather than assuming that a particular sleep was sufficient.
5. **Real clients.** `tests/test_live_e2e.py` builds the production bundle,
   starts separate Uvicorn and Vite processes, checks JSON through the Vite
   proxy, and drives Chromium. Both production and development dashboards must
   render. They click graph nodes, open cited passages, upload a file, run a
   scoped sync, and inspect its activity. The browser checks fail on a console error, unhandled JavaScript
   exception, or external HTTP request. A separate restart test uses two backend
   processes in sequence to check persistence and automatic sync.

To isolate a failed phase:

```sh
make demo
.venv/bin/python -m pytest -m 'not live' -x -v
.venv/bin/python -m pytest -m live -x -v
```

The live suite's server logs are stored in pytest's temporary directory (`live*/`
under the run's base temp). It does not silence browser failures or mark missing
browser binaries as skipped. To retain logs at a known path, pass
`--basetemp=artifacts/pytest-run` with a **dedicated disposable directory**;
pytest clears that directory on startup.
