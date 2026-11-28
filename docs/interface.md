# Fieldgraph interface (v1)

Paths are POSIX paths relative to **one configured vault**. The default vault is
`data/sample_vault`; SQLite lives outside it at `data/fieldgraph.sqlite3`.
All operations are local. No documents are executed. The API prefix is `/api`.

| Method | Route | Result |
| --- | --- | --- |
| GET | `/health` | `{status:"ok", version, ...}` |
| GET | `/status` | `{counts:{documents,chunks,nodes,edges,errors},watch:{enabled,interval_seconds},activity:[…], ...}` |
| GET | `/documents?limit=50&offset=0` | `{documents:[Document],total}` |
| GET | `/documents/{id}?limit=100&offset=0&chunk=...` | `Document` with `citations`, `citations_offset`, `citations_limit`, `citations_truncated`. Optional `chunk` selects the page containing that exact chunk, if still present. |
| POST | `/upload` | multipart, one `file`; atomically saves to `uploads/<filename>`, returns `Document` |
| POST | `/scan` | JSON `{path:"."}` (or relative subfolder); synchronous `{indexed,unchanged,removed,errors:[{path,message}],...}` |
| GET | `/graph?limit=60` | `{nodes:[Node],edges:[Edge]}` bounded overview |
| GET | `/graph/nodes/{id}?depth=1&limit=60` | `{node, nodes,edges,documents,citations}` bounded traversal (depth 1–3) |
| GET | `/search?q=...&limit=5` | `{query,answer,citations:[Citation]}`; extractive answer cites `[1]`, etc.; no-evidence answers have no citations |

`Document`: `{id:string,path,title,kind,status,chunk_count,...}`; `kind` is the
lowercase extension without the dot, `status` is `indexed`, `empty`, or `error`.
`Node`: `{id:string,label,type}` (`type` is `entity` or `document`). `Edge`:
`{source:string,target:string,type,weight}`. `Citation`:
`{document_id,path,chunk_id,text,line_start,line_end,page,...}`. Text is a literal
excerpt of the source's indexed text. Lines are 1-based inclusive; `page` is
1-based for PDF, null for plaintext. IDs are opaque and URL-safe. Activity entries
have `path`, `status`, and `timestamp`. Errors use FastAPI's `detail` convention.

Lists of documents and graph queries allow up to 200 items; a source-reader page
allows up to 100 passages, and a search up to 20 results (512 query characters).
The source-reader `offset` is zero-based in passage order. `chunk` is resolved
only within the requested document; if stale, the fallback page starts at the
requested offset and the UI identifies the citation as unavailable. Uploads
return 201 on creation and 200 on replacement. A stored but unparseable file
has document status `error`; unsupported/oversized uploads return 415/413.

Engine in `backend/engine.py`: `Engine(db_path: Path, vault_root: Path,
max_file_bytes: int = 8*1024*1024)`, sync methods `ingest(relative_path: str)`,
`scan(relative_folder: str = '.')`, `status() -> {counts,activity,...}`,
`documents(limit,offset)`, `document(id, *, limit=100, offset=0, chunk=None)`, `graph(limit)`,
`node(id,depth,limit)`, `search(q,limit)`. Missing document/node returns `None`,
invalid input raises `ValueError`, missing scan folder raises `FileNotFoundError`.
Ingestion failures on individual files are isolated and represented in the index.
`backend/watcher.py`: `Watcher(engine, interval_seconds)`, `start()`, `stop()`,
`status() -> {enabled,interval_seconds,...}`. Interval 0 disables background sync.

App factory in `backend/main.py`: `create_app(*, vault_root=None, db_path=None,
watch_interval=None, max_file_bytes=None)`, defaults via `KG_VAULT_ROOT`,
`KG_DB_PATH`, `KG_WATCH_INTERVAL`, `KG_MAX_FILE_BYTES`. `app` is the Uvicorn target.
Development frontend uses Vite `/api` proxy (target `KG_API_URL` or
`http://127.0.0.1:8000`); production serves the built `frontend/dist` locally.
