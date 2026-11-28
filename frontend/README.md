# Fieldgraph workspace

From `frontend/`, use `npm ci` and `npm run dev`. Start the API separately (see
the repository README). Vite binds to `127.0.0.1` and proxies `/api/` to
`KG_API_URL` or `http://127.0.0.1:8000`. The browser contacts only its current
origin. `npm run build` writes the self-contained production UI to `dist/`.

## Integration hooks

Selectors below are **`data-testid`** values. Labels and keyboard navigation
are also available. Fragments are shareable: `#/graph`, `#/search?q=…`,
`#/documents`, `#/documents/:id?chunk=…&page=…&line_start=…&line_end=…`,
and `#/activity`. A page is omitted from a citation URL for plaintext.

| Flow | Selectors |
| --- | --- |
| Navigation | `nav-graph`, `nav-search`, `nav-documents`, `nav-activity`, `connection-status` |
| Overview | `graph-canvas`, `graph-svg`, `graph-node` (SVG `role=button`, names `Entity: …` / `Document: …`), `zoom-in`, `zoom-out`, `zoom-level`, `zoom-fit` |
| Accessible node list | `list-view`, `map-view`, `node-list`; input named **Filter visible nodes** |
| Selection | `node-inspector`, `selected-node`, `connected-document`, `citation`, `source-link`; select **Neighborhood depth**, button **Focus map** |
| Search | `search-input` (label **Research question**), `search-submit`, `search-results`, `answer`, `answer-citation`, `citation`, `source-link`, `no-evidence` |
| Reader | `document-list`, `document-row`, `document-detail`, `document-path`, `cited-passage`, `document-passage` |
| Long documents | `passage-pagination`, `passages-previous`, `passages-next`, `citation-unavailable` (stale anchor) |
| Ingest | `open-upload`, `upload-input`, `upload-submit`; `open-scan`, `scan-path` (label **Folder scope**), `scan-submit`; `operation-progress`, `operation-result`, `operation-error`, `operation-done` |
| Monitoring | `count-documents`, `count-nodes`, `count-edges` (Graph); `count-chunks`, `count-errors`, `activity-list` (Activity) |

The reader passes `chunk` to the document-detail endpoint, so late citations
resolve even after a reload. Ordinary detail visits have no query parameters;
paging sends `offset` and clears the chunk anchor. Passage numbers use the
server's absolute `citations_offset`. **Back to search/graph/documents** returns
to the originating view even after browsing several pages of the source.

## Browser checks

With the npm dependencies installed, use `npx playwright install chromium`
and `npm test`. Alternatively set `KG_CHROMIUM_EXECUTABLE` to an existing
Chromium binary. These UI tests use small deterministic API fixtures and an
ephemeral test browser. The root Python suite additionally runs the dashboard
against real Uvicorn/Vite processes and a temporary vault.
