# Fieldgraph

Fieldgraph turns a local research folder into a searchable, cited knowledge graph.
Drop in notes, tables, papers or source files, ask a question, then open the
evidence at its original lines or PDF page. The application, search index and
graph run on your machine. **No accounts, API keys, model downloads or external
requests at runtime.** Internet access is needed for the initial dependency install.
The same guide is published at <https://x7k6.github.io/fieldgraph/>.

## Start here

On macOS or Linux, use Python **3.11+** with SQLite **FTS5**, a current Node.js
LTS with npm, and Make. Node is a build/dev dependency; the built dashboard is
served by Python. On Windows, install those same tools inside
[WSL2](#windows) and run the commands there. Native Windows Python cannot run
the indexer.

```sh
make setup             # .venv, pinned Python/npm deps, headless browser, UI build
make demo              # generate the sample, index it, and verify the persisted DB
make run               # http://127.0.0.1:8000 — Ctrl-C to stop
```

`make setup-runtime` instead of `make setup` omits the Python test dependencies
and browser download. `make demo` works with either installation. To select a
specific interpreter, use e.g. `make setup PYTHON=python3.12`.

The demo is a fictional watershed survey: **233 interconnected files** from
eight observatories across seven monthly visits. Try searching for **Solstice
Weir** and follow a citation back to a field note or readings table. Generating
the corpus again preserves identical files and refuses to overwrite a changed
research file.

![Fieldgraph dashboard showing the sample knowledge graph and a node's source evidence](docs/dashboard.png)

The corresponding production commands without Make are:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r backend/requirements.txt
npm ci --prefix frontend --no-audit --no-fund
npm run build --prefix frontend
.venv/bin/python data/generate_sample.py --output data/sample_vault
.venv/bin/python -m scripts.verify_sample
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-proxy-headers --no-access-log
```

## Windows

The indexer opens directories with POSIX `dir_fd`, `O_DIRECTORY`, and
`O_NOFOLLOW`. CPython on native Windows does not provide those, so PowerShell,
Git Bash, and the Windows `py` launcher stop before the service can scan a
folder. Use **WSL2** with Ubuntu. After that, the commands above are unchanged,
and a normal Windows browser opens the dashboard.

In PowerShell:

```powershell
wsl --install
```

Approve the administrator prompt, restart if Windows asks, then open **Ubuntu**
and create the Linux user. `wsl --status` should report version 2. An older
WSL1 distro is not a substitute: `wsl --set-version Ubuntu 2`.

Inside Ubuntu, not PowerShell:

```sh
sudo apt update
sudo apt install -y python3 python3-venv python3-pip make git ca-certificates curl
python3 --version
python3 -c "import sqlite3; sqlite3.connect(':memory:').execute('create virtual table t using fts5(x)')"
```

Python must be **3.11 or newer**. A current `wsl --install` Ubuntu is. If
`python3 --version` is 3.10 or older, install Ubuntu 24.04
(`wsl --install -d Ubuntu-24.04`) instead of trying to run the app on that
interpreter. The one-line SQLite check must succeed. A Python build without
FTS5 cannot index.

Vite 6.4 in this repo accepts Node.js 18, 20, or 22 and newer. Ubuntu's default
`nodejs` package is often older than that, so install a current LTS inside
WSL rather than using Node installed for Windows:

```sh
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
sudo apt install -y nodejs
node --version
npm --version
```

Clone and run the app from the Linux home directory. Do not clone into
`/mnt/c/...` and do not point `KG_VAULT_ROOT` or `KG_DB_PATH` at the Windows
drive. DrvFS is a poor fit for the no-follow directory opens this indexer uses,
and SQLite is much slower there. Copy research files into the Linux filesystem
first.

```sh
cd ~
git clone https://github.com/x7k6/fieldgraph.git
cd fieldgraph
make setup
make demo
make run
```

Then open <http://127.0.0.1:8000> in Edge or Chrome on Windows. WSL2 forwards
that loopback port by default. If the browser cannot connect, check that
`%UserProfile%\.wslconfig` does not set `localhostForwarding=false`, run
`wsl --shutdown` in PowerShell, and start Ubuntu again. Leave the server on
`127.0.0.1`. It rejects any other Host.

Paths you type in the dashboard stay vault-relative and use forward slashes
(`notes/visit.md`). A path containing `\` is rejected. Keep using a separate
SQLite file for each vault.

`make verify` also runs in WSL. If Chromium cannot start, install its libraries
and the browser, then rerun:

```sh
sudo .venv/bin/python -m playwright install-deps chromium
make browser
```

An `AttributeError` for `os.O_DIRECTORY` or `os.O_NOFOLLOW` means the process is
Windows Python. Open Ubuntu and use `.venv/bin/python` from the clone above.

### Use your own vault

Point the service at one dedicated source directory and a separate index file.
Use a **different DB for each vault**. Data files and indexes under `data/` are
excluded from Git. Example (no shell activation required):

```sh
mkdir -p "$HOME/Research/field-notes" "$HOME/.local/share/fieldgraph"
KG_VAULT_ROOT="$HOME/Research/field-notes" \
KG_DB_PATH="$HOME/.local/share/fieldgraph/field-notes.sqlite3" make run
```

* **Scan a folder:** enter `.` for the whole vault or a folder relative to it.
  Drop files on disk and rescan, or let the watcher reconcile additions, edits,
  and deletions. A scoped scan leaves siblings alone.
* **Upload:** a file submitted in the dashboard is stored under `uploads/` in the
  configured vault and indexed. Uploading the same name replaces that upload.
  Paths in the API and UI are vault-relative.
* **Explore:** move around the graph and select a node to inspect connected
  sources and excerpts. The overview is deliberately bounded; it is not the
  entire database dumped into your browser.
* **Ask:** search returns passages from your indexed files. Bracketed references
  resolve to document paths, inclusive line ranges, or pages. Answers are
  extractive, not generated by an LLM. Missing evidence is a valid result.

## How it fits together

```text
vault → readers / bounded chunks → SQLite (documents, search index, graph evidence)
              ↑                         ↓                          ↓
       upload / watcher           cited retrieval            NetworkX traversal
                                        ↘                      ↙
                             FastAPI ← same-origin dashboard
```

| Directory | Purpose |
| --- | --- |
| `backend/` | Local parsers, indexing, graph/search engine, watcher and FastAPI service |
| `frontend/` | Modular dashboard and Vite build; production output in `frontend/dist/` |
| `data/` | Synthetic corpus generator; default vault and private SQLite index |
| `tests/` | API, indexing, synthetic stress and real-browser integration tests |
| `scripts/` | Live-server harness and independent on-disk sample verification |
| `docs/` | [Published guide](https://x7k6.github.io/fieldgraph/), plus [architecture](docs/architecture.md), the [API contract](docs/interface.md) and the [verification runbook](docs/verification.md) |

### API quick reference

The [interface reference](docs/interface.md) defines result fields, pagination,
traversal and citation conventions. The running service also exposes
`/openapi.json`. For example, while `make run` is active:

```sh
curl -fsS http://127.0.0.1:8000/api/health
curl -fsS -X POST http://127.0.0.1:8000/api/scan \
  -H 'Content-Type: application/json' -d '{"path":"."}'
curl -fsSG http://127.0.0.1:8000/api/search --data-urlencode 'q=water level' --data 'limit=3'
curl -fsS 'http://127.0.0.1:8000/api/graph?limit=40'
# Replace the path with a real local file:
curl -fsS http://127.0.0.1:8000/api/upload -F 'file=@/path/to/note.md'
```

## Verify or develop

```sh
make setup                 # once, if not already installed with dev dependencies
make verify                # sample/SQLite verification + pytest + frontend browser tests
.venv/bin/python -m pytest -m live    # just the real HTTP/browser checks
```

Run `make demo`/`make verify` with the default service stopped: the sample
verifier temporarily opens **the default sample database**. It checks every
indexed path, a no-change rescan, reachable graph evidence, exact citations,
on-disk FTS postings, SQLite integrity and foreign keys. Pytest uses **temporary
vaults and databases**. Its live checks build the frontend, start Uvicorn and
Vite on loopback ports, exercise them in headless Chromium and reap both
processes even on failure. For a separately installed Chromium set
`KG_CHROMIUM_EXECUTABLE=/absolute/path/to/chromium`. On minimal Linux systems,
Playwright's `python -m playwright install --with-deps chromium` can install
missing browser system libraries (may require local administrator privileges).

For frontend development, run `make dev-api` and `make dev-ui` in separate
terminals. Open the URL printed by Vite. Its `/api` proxy keeps requests on the
same origin. Use `PORT=8100` on both Make invocations to change the backend port.
For the production dashboard, rebuild after UI changes (`make build`) and run
`make run`.

### Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `KG_VAULT_ROOT` | `data/sample_vault` | Only files inside this root can be indexed. |
| `KG_DB_PATH` | `data/fieldgraph.sqlite3` | SQLite index outside the vault and public UI tree. |
| `KG_WATCH_INTERVAL` | `5` | Seconds between reconciliations; `0` selects manual sync. |
| `KG_MAX_FILE_BYTES` | `8388608` | Maximum input size per file, in bytes. |
| `KG_API_URL` | `http://127.0.0.1:8000` | Vite development proxy target; not needed for production. |

## Operation and data ownership

This deployment is designed for **one trusted local user, one Uvicorn worker,
and loopback access**. Run it as that user, not as root. The vault is the source
of truth. The DB stores readable copies of excerpts and their derived index;
protect both with ordinary OS permissions and your disk encryption policy.

* **Back up** the vault and DB together with the server stopped. Use an empty
  backup directory; copy any SQLite `-wal`/`-shm` companions too if present.
  For a DB-only online snapshot, use SQLite's backup API:
  `sqlite3 data/fieldgraph.sqlite3 ".backup '/path/to/fieldgraph-backup.sqlite3'"`.
* **Restore/rebuild:** stop the service and restore the DB and its vault at the
  original vault path. If moving the vault, build a new DB at the destination.
  To reindex without touching the old DB, point `KG_DB_PATH` at a fresh filename,
  start the service and scan `.`. Keep the old DB until the new index is verified.
* **Scope:** local PDF text extraction does not perform OCR. A scanned page with
  no text cannot supply a citation. Code is indexed as text, never imported or
  executed. Extracted relationships are deterministic hints for exploration;
  their excerpts are the evidence, not proof of a factual relationship.

### Troubleshooting

| Symptom | Action |
| --- | --- |
| Empty graph | Set the intended vault and DB together, scan `.`, then inspect status and file errors. |
| No SQLite FTS5 module | Use a Python distribution linked against SQLite with FTS5 enabled. |
| UI missing after a source checkout | Run `npm ci --prefix frontend` then `make build`, and restart the server. |
| Browser executable missing in pytest | Run `make browser` or set `KG_CHROMIUM_EXECUTABLE`. |
| Port 8000 in use | `make run PORT=8100`; open `http://127.0.0.1:8100`. |
| `os.O_DIRECTORY` or `os.O_NOFOLLOW` missing | The interpreter is Windows Python. Use the [WSL2 setup](#windows). |
| Windows browser cannot open the WSL server | Confirm `localhostForwarding` is not disabled, then `wsl --shutdown` and start Ubuntu again. |
