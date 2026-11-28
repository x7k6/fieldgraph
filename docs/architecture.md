# Architecture and limits

## Evidence model

One SQLite database owns one canonical vault path; opening it with a different
vault fails instead of exposing stale results. Documents have stable,
path-derived IDs. A chunk ID includes the document, position, page and content:
an old citation does not silently become a reference to a different passage.
Copying or renaming a file makes a new document at its new path.

* `documents` records the hash/signature, path, parse status, and metadata.
  `chunks` stores exact text, order, inclusive line bounds, and optional page.
* `chunk_fts` is an external-content SQLite FTS5 index with Unicode tokenization
  and Porter stemming. Triggers keep its postings in step with chunk inserts and
  deletes. `chunk_vectors` is an inverted sparse vector index on local word and
  concept features; no model server or SQLite extension download is required.
* `nodes` holds documents and entities. `edge_evidence` attaches each `mentions`
  or `co_occurs` relationship to a specific chunk. `edges` aggregates the number
  of live supporting chunks. Deleting the final supporting passage deletes the
  edge. Unreferenced entities are pruned.
* SQLite WAL, per-operation connections, atomic per-file transactions and read
  snapshots let a query see a coherent document even during a scan. One writer
  serializes scans/ingestion. A vault-wide scan is incremental **per file**, not
  a single blocking transaction for the entire vault.

## Retrieval and graph traversal

Search combines BM25 keyword relevance with cosine similarity over normalized
log-frequency word and concept vectors. A small, explicit vocabulary connects
terms such as *rainfall* and *precipitation*. Candidates are ranked locally,
with stable path/ordinal tie-breaking. Each `[n]` in an answer quotes text from
the corresponding returned passage. Because these are lightweight features,
unseen synonyms and questions requiring inference may have no useful result.

Explicit `[[wiki links]]`, tags, inline symbols, declarations, names and a
bounded fallback of literal subject terms generate entities. Sharing a chunk
means **co-occurrence**, not a claim of causation. The process uses no external
NER system. NetworkX caches the topology by committed index revision and
performs bounded breadth-first traversal. Overview queries seed multiple
documents; the UI provides a node inspector and depth-limited neighborhood
views. Both node and edge response sizes are bounded by the requested limit.

## Ingest and reconcile

| Input | Interpretation and source location |
| --- | --- |
| `.md`, `.txt` | Text blocks; Markdown headings and fenced sections inform chunk boundaries. |
| `.csv` | Strict CSV parsing, including quoted fields containing physical newlines; excerpts are the source rows, not reformatted values. |
| `.py`, `.js` | Text and declaration boundaries only. Files are never run. |
| `.pdf` | `pypdf` text per page. Lines refer to the extracted page text, not visual page coordinates. Encrypted PDFs report an error; image-only PDFs can be empty. |

Text inputs accept UTF-8 (with or without a BOM) and BOM-marked UTF-16. Invalid
encoding and non-text control bytes produce a per-file error. Passages are at
most 900 characters, even for a single very long line. Extraction is further
bounded to 32,768 chunks per file, 2,000 PDF pages and 16 Mi characters of
extracted PDF text. The default input-size limit is 8 MiB. PDF extraction runs
in a separate interpreter with a 20-second wall-clock deadline, a 15-second CPU
budget, and on Linux a 1 GiB address-space cap. Timeouts become a per-document
error so one slow paper cannot indefinitely block the watcher.

Polling and manual scans reconcile content hashes, so equal-sized edits with
unchanged timestamps are detectable. Hidden entries, symlinks, build products
and common dependency directories are excluded. Traversal uses POSIX directory
descriptors and no-follow file opens. Inaccessible subtrees are not taken as
proof their documents were deleted. Same-name HTTP uploads replace the previous
file in `uploads/` by atomic rename. Keep external backups if historical
versions are required. The app does not modify documents discovered by scanning.

## Deployment boundary

Native Windows Python cannot host this process. Vault reads require POSIX
`dir_fd`, `O_DIRECTORY`, and `O_NOFOLLOW`, which CPython does not expose on
Win32. Windows setup uses WSL2; see the guide. Production serves only
`frontend/dist`, with API routes registered first. API
responses are not cached. Loopback host validation, same-origin browser writes,
bounded request bodies and a same-origin development proxy protect the local
deployment; there are no user accounts or tenant boundaries. Bind to loopback
and leave Uvicorn proxy headers disabled. The complete graph topology fits in
process memory; the target is a personal research vault on local storage, not a
distributed or multi-user graph service.
