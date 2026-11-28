"""Index the on-disk sample vault through HTTP, then independently check SQLite.

Run from the repository root: python -m scripts.verify_sample
Uses only stdlib + the application's runtime dependencies, and stops its server.
"""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from scripts.services import ROOT, free_port, service


def require(condition, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def main() -> None:
    vault = ROOT / "data/sample_vault"
    db_path = ROOT / "data/fieldgraph.sqlite3"
    sample = sorted(p for p in vault.rglob("*") if p.is_file() and p.suffix.lower() in
                    {".md", ".txt", ".csv", ".pdf", ".py", ".js"}
                    and not any(t.startswith(".") for t in p.relative_to(vault).parts)
                    and not p.is_symlink())
    require(len(sample) >= 200, "Generate the sample first: python data/generate_sample.py")
    # A rare word from the actual notes makes the lookup independent of fixture IDs.
    notes = [p for p in sample if p.suffix == ".md"]
    words = Counter(w.casefold() for p in notes for w in set(
        re.findall(r"\b[A-Za-z]{6,24}\b", p.read_text(encoding="utf-8"))))
    require(bool(words), "Expected a Markdown corpus")
    query = min(words, key=lambda w: (words[w], -len(w), w))
    port = free_port()
    origin = f"http://127.0.0.1:{port}"
    opener = build_opener(ProxyHandler({}))

    def api(endpoint, payload=None):
        request = Request(origin + "/api/" + endpoint,
                          data=None if payload is None else json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"})
        with opener.open(request, timeout=300) as response:
            return json.load(response)

    started = monotonic()
    with TemporaryDirectory(prefix="fieldgraph-check-") as tmp, service(
        [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port",
         str(port), "--workers", "1", "--no-proxy-headers"],
        cwd=ROOT,
        env={"KG_DB_PATH": str(db_path), "KG_VAULT_ROOT": str(vault), "KG_WATCH_INTERVAL": "0"},
        ready_url=origin + "/api/health", log=Path(tmp) / "api.log",
    ):
        full = api("scan", {"path": "."})
        require(not full["errors"], f"Ingestion errors: {full['errors'][:3]}")
        counts = api("status")["counts"]
        require(counts["documents"] == len(sample), "Document count differs from files on disk")
        require(counts["chunks"] >= len(sample) and counts["errors"] == 0, "Incomplete sample index")
        require(counts["nodes"] > len(sample) and counts["edges"] > 0, "Missing graph relationships")
        second = api("scan", {"path": "."})
        require(second["indexed"] == second["removed"] == 0 and second["unchanged"] == len(sample),
                f"Unchanged scan mutated the index: {second}")
        require(counts == api("status")["counts"], "Counts changed after an idempotent scan")

        actual = set()
        for offset in range(0, len(sample), 50):
            page = api("documents?" + urlencode({"limit": 50, "offset": offset}))
            require(page["total"] == len(sample), "Document list returned inconsistent total")
            actual.update(d["path"] for d in page["documents"] if d["status"] == "indexed")
        require(actual == {p.relative_to(vault).as_posix() for p in sample}, "Incorrect indexed inventory")
        graph = api("graph?limit=60")
        ids = {n["id"] for n in graph["nodes"]}
        require(0 < len(ids) <= 60 and bool(graph["edges"]), "Invalid bounded overview")
        require(all({e["source"], e["target"]} <= ids and e["weight"] > 0 for e in graph["edges"]),
                "An edge has missing endpoints or evidence")
        traversal = api(f"graph/nodes/{graph['edges'][0]['source']}?depth=2&limit=32")
        require(bool(traversal["citations"] and traversal["documents"]), "Traversal lost its sources")
        result = api("search?" + urlencode({"q": query, "limit": 4}))
        require("[1]" in result["answer"], "Missing answer reference")
        require(any(query in c["text"].casefold() for c in result["citations"]), "Lookup missed query")
        for c in result["citations"]:
            require(c["path"] in actual, "Citation points outside the indexed inventory")
            if c["page"] is None:
                lines = (vault / c["path"]).read_text(encoding="utf-8").splitlines(keepends=True)
                require(c["text"] in "".join(lines[c["line_start"] - 1:c["line_end"]]),
                        "Returned excerpt differs from its source at the stated lines")

    # After server shutdown, reconnect independently and inspect the persisted index.
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
        require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "SQLite integrity failure")
        require(not db.execute("PRAGMA foreign_key_check").fetchall(), "Orphaned references in SQLite")
        for table in ("documents", "chunks", "nodes", "edges"):
            require(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == counts[table],
                    f"SQLite {table} count differs from the API")
        materialized = set(db.execute("SELECT source,target,type,weight FROM edges"))
        evidence = set(db.execute("SELECT source,target,type,count(*) FROM edge_evidence "
                                  "GROUP BY source,target,type"))
        require(materialized == evidence, "Edge weights differ from their actual supporting chunks")
        vectors = db.execute("SELECT count(DISTINCT chunk_pk) FROM chunk_vectors").fetchone()[0]
        require(vectors == counts["chunks"], "Missing local vectors for sample passages")
        # External-content FTS's ordinary count(*) can pass even with no postings.
        # Inspect the inverted index itself; the virtual vocabulary is temp-only.
        db.execute("CREATE VIRTUAL TABLE temp.postings USING fts5vocab(main,chunk_fts,instance)")
        fts_ids = {r[0] for r in db.execute("SELECT DISTINCT doc FROM temp.postings")}
        chunks = {r[0] for r in db.execute("SELECT pk FROM chunks")}
        matches = db.execute("SELECT count(*) FROM chunk_fts WHERE chunk_fts MATCH ?", (query,)).fetchone()[0]
        require(fts_ids == chunks and matches > 0, "FTS postings did not persist for every sample chunk")
    print(json.dumps({"vault": "data/sample_vault", "database": "data/fieldgraph.sqlite3",
                      "first_scan": full, "counts": counts, "unchanged_on_second_scan": second["unchanged"],
                      "fts_rows_with_postings": len(fts_ids), "chunks_with_vectors": vectors,
                      "verified_edge_weights": len(evidence), "integrity_check": "ok", "foreign_key_violations": 0,
                      "sample_lookup": query, "elapsed_seconds": round(monotonic() - started, 2)}, indent=2))


if __name__ == "__main__":
    main()
