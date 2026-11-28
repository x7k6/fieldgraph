import json
import os
import sqlite3
from contextlib import closing

import pytest

from .qa_support import PDF_PAGES, all_documents, assert_document, assert_graph, text_pdf


def test_pdf_worker_deadline_does_not_block_rest_of_vault(engine, workspace, monkeypatch):
    from backend import parsers

    workspace.write("first.pdf", text_pdf(PDF_PAGES))
    workspace.write("second.txt", "The wind calibration is complete.\n")
    monkeypatch.setattr(parsers, "WALL_SECONDS", 0)
    report = engine.scan()
    assert report["indexed"] == 1 and [e["path"] for e in report["errors"]] == ["first.pdf"]
    assert "exceeded" in report["errors"][0]["message"]
    assert engine.search("calibration")["citations"][0]["path"] == "second.txt"
    assert not engine.search("quartz")["citations"]


def test_file_failures_are_isolated_repairable_and_never_evidence(workspace):
    from backend.engine import Engine

    limit = 4096
    engine = Engine(workspace.db, workspace.vault, max_file_bytes=limit)
    workspace.write("log.txt", "Turnstone notes report a quiet tide.\n")
    workspace.write("blank.md", " \n\n\t\n")
    workspace.write("blank.pdf", text_pdf(("",)))
    workspace.write("broken.pdf", b"not a text PDF, even though it has the extension")
    workspace.write("full.csv", b"station,measurement\n" + b"obsidian,27\n" * 500)
    report = engine.scan()
    expected_bad = {"broken.pdf", "full.csv"}
    assert {e["path"] for e in report["errors"]} == expected_bad
    assert all(e["message"].strip() for e in report["errors"])
    docs = all_documents(engine)
    assert {k: d["status"] for k, d in docs.items()} == {
        "log.txt": "indexed", "blank.md": "empty", "blank.pdf": "empty",
        "broken.pdf": "error", "full.csv": "error",
    }
    for path, doc in docs.items():
        assert_document(doc)
        if path != "log.txt":
            assert engine.document(doc["id"])["citations"] == []
    assert engine.status()["counts"]["errors"] == len(expected_bad)
    assert engine.search("obsidian", 5)["citations"] == []
    assert engine.search("Turnstone", 1)["citations"][0]["path"] == "log.txt"

    workspace.write("broken.pdf", text_pdf(PDF_PAGES))
    workspace.write("blank.md", "# Recovery log\nThe floodplain drained by morning.\n")
    (workspace.vault / "full.csv").unlink()
    repair = engine.scan()
    assert repair["errors"] == [] and repair["removed"] == 1
    assert engine.status()["counts"]["errors"] == 0
    current = all_documents(engine)
    assert current["broken.pdf"]["status"] == current["blank.md"]["status"] == "indexed"
    citation = engine.search("quartz barometer", 1)["citations"][0]
    assert (citation["path"], citation["page"]) == ("broken.pdf", 2)
    assert engine.document(docs["full.csv"]["id"]) is None


def test_vault_code_is_indexed_as_source_without_execution(workspace, engine):
    marker_py = workspace.vault.parent / "python-ran.marker"
    marker_js = workspace.vault.parent / "javascript-ran.marker"
    workspace.write("drainage.py", '"""Fluorite catchment workflow."""\nfrom pathlib import Path\n'
                    f"Path({str(marker_py)!r}).touch()\n")
    workspace.write("estuary.js", "// Wigeon estuary workflow.\n"
                    'const fs = require("node:fs");\n'
                    f'fs.writeFileSync({json.dumps(str(marker_js))}, "executed");\n')
    report = engine.scan()
    assert report["errors"] == [] and report["indexed"] == 2
    assert engine.search("Fluorite", 1)["citations"][0]["path"] == "drainage.py"
    assert engine.search("Wigeon", 1)["citations"][0]["path"] == "estuary.js"
    assert not marker_py.exists() and not marker_js.exists()


def test_bad_replacement_clears_old_postings_and_never_publishes_partial_rows(engine, workspace):
    path = "readings.csv"
    workspace.write(path, 'site,remark\n"Osprey Gauge","blue reference sticker"\n')
    engine.scan()
    assert engine.search("Osprey", 1)["citations"]
    # The first new row can be parsed; the quoted field on the last row is
    # incomplete. The index must represent one whole version of the source.
    workspace.write(path, 'site,remark\n"Linnet Gauge",aligned\n"Hen Harrier,missing quote\n')
    failed = engine.scan()
    assert {error["path"] for error in failed["errors"]} == {path}
    doc = all_documents(engine)[path]
    assert doc["status"] == "error" and doc["chunk_count"] == 0
    assert not engine.document(doc["id"])["citations"]
    for term in ("Osprey", "Linnet"):
        assert not engine.search(term, 1)["citations"]
    assert not any("osprey" in n["label"].casefold() for n in engine.graph(60)["nodes"])

    workspace.write(path, "")
    assert engine.scan()["errors"] == []
    assert all_documents(engine)[path]["status"] == "empty"
    assert engine.status()["counts"]["errors"] == 0
    workspace.write(path, "site,remark\nLinnet Gauge,reference alignment complete\n")
    engine.ingest(path)
    assert engine.search("Linnet", 1)["citations"][0]["path"] == path


def test_scan_is_idempotent_across_reopen_and_sqlite_is_consistent(workspace, engine, corpus):
    from backend.engine import Engine

    initial = engine.scan()
    assert initial["indexed"] == len(corpus) and not initial["errors"]
    docs = all_documents(engine)
    counts = engine.status()["counts"]
    ids = {p: d["id"] for p, d in docs.items()}
    chunk_ids = {p: [c["chunk_id"] for c in engine.document(id_)["citations"]] for p, id_ in ids.items()}
    assert workspace.db.is_file()

    reopened = Engine(db_path=workspace.db, vault_root=workspace.vault)
    assert reopened.status()["counts"] == counts
    assert {p: d["id"] for p, d in all_documents(reopened).items()} == ids
    assert "47.6" in reopened.search("Solstice Weir", 1)["answer"]
    report = reopened.scan()
    assert (report["indexed"], report["unchanged"], report["removed"], report["errors"]) == (
        0, len(corpus), 0, [])
    assert reopened.status()["counts"] == counts
    for path, id_ in ids.items():
        assert [c["chunk_id"] for c in reopened.document(id_)["citations"]] == chunk_ids[path]
    uri = workspace.db.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_equal_length_replacement_refreshes_search_and_graph(engine, workspace):
    old = "# Garnet Reach\nGarnet Reach monitors terrace seepage.\n"
    new = old.replace("Garnet", "Topaze")
    path = workspace.write("reach.md", old)
    engine.scan()
    assert engine.search("Garnet", 1)["citations"]
    prior = path.stat()
    # An archive restore can preserve a file's size and timestamps. The
    # current content must still win on an explicit synchronous reconciliation.
    workspace.write("reach.md", new)
    os.utime(path, ns=(prior.st_atime_ns, prior.st_mtime_ns))
    report = engine.scan()
    assert report["indexed"] == 1 and report["unchanged"] == 0
    assert not engine.search("Garnet", 2)["citations"]
    assert "Topaze" in engine.search("Topaze", 1)["answer"]
    overview = engine.graph(60)
    assert_graph(overview, 60)
    assert not any("garnet" in n["label"].casefold() for n in overview["nodes"])
    docs = all_documents(engine)
    assert set(docs) == {"reach.md"}
    assert all("Garnet" not in c["text"] for c in engine.document(docs["reach.md"]["id"])["citations"])


def test_scoped_reconciliation_does_not_cross_folder_boundaries(engine, workspace):
    changed = "gauges_A/active.txt"
    retired = "gauges_A/nested/retired.md"
    siblings = {"gauges_A1/border.md": "chalcedony", "gaugesXA/neighbor.md": "wollastonite"}
    workspace.write(changed, "Caldera Logger tracked pumice at dawn.\n")
    workspace.write(retired, "Fen Ridge registered obsidian at noon.\n")
    for path, term in siblings.items():
        workspace.write(path, f"The second traverse recorded {term}.\n")
    engine.scan()
    before = all_documents(engine)
    workspace.write(changed, "The Estuary Traverse recorded malachite below the berm.\n")
    for path in (retired, *siblings):
        (workspace.vault / path).unlink()

    report = engine.scan("gauges_A")
    assert (report["indexed"], report["removed"], report["errors"]) == (1, 1, [])
    assert set(all_documents(engine)) == {changed, *siblings}
    assert engine.document(before[retired]["id"]) is None
    assert engine.search("obsidian", 2)["citations"] == []
    assert engine.search("pumice", 2)["citations"] == []
    assert engine.search("malachite", 1)["citations"][0]["path"] == changed
    for path, term in siblings.items():
        assert engine.search(term, 1)["citations"][0]["path"] == path

    (workspace.vault / changed).unlink()
    assert engine.scan(".")["removed"] == 1 + len(siblings)
    counts = engine.status()["counts"]
    assert all(counts[key] == 0 for key in ("documents", "chunks", "nodes", "edges", "errors"))
    overview = engine.graph(60)
    assert overview["edges"] == overview["nodes"] == []
    assert not engine.search("malachite", 1)["citations"]


def test_missing_records_and_invalid_scan_leave_index_untouched(engine, workspace):
    workspace.write("survey/record.txt", "Scout Lake reported a clear sky.\n")
    engine.scan()
    counts = engine.status()["counts"]
    assert engine.document("absent-document") is None
    assert engine.node("absent-node", depth=1, limit=5) is None
    with pytest.raises(FileNotFoundError):
        engine.scan("no-such-folder")
    for bad in (str(workspace.vault / "survey"), "../neighbor"):
        with pytest.raises(ValueError):
            engine.scan(bad)
    assert engine.status()["counts"] == counts


def test_symlinked_file_and_directory_do_not_supply_evidence(engine, workspace, tmp_path):
    neighbor = tmp_path / "neighbor"
    neighbor.mkdir()
    outside = neighbor / "not-in-vault.txt"
    outside.write_text("Titanite terraces occupy this neighboring vault.\n", encoding="utf-8")
    workspace.write("local.md", "Granite Ridge belongs to the configured vault.\n")
    (workspace.vault / "station.txt").symlink_to(outside)
    (workspace.vault / "adjacent").symlink_to(neighbor, target_is_directory=True)
    engine.scan()
    assert engine.search("Titanite", 2)["citations"] == []
    for doc in all_documents(engine).values():
        if doc["path"] != "local.md":
            assert doc["status"] == "error" and doc["chunk_count"] == 0
    with pytest.raises(ValueError):
        engine.scan("adjacent")
    # A per-file rejection can be a validation error or an isolated error
    # record. Neither public entry point should yield the neighbor's text.
    try:
        engine.ingest("station.txt")
    except ValueError:
        pass
    assert not engine.search("Titanite", 2)["citations"]
    assert engine.search("Granite", 1)["citations"][0]["path"] == "local.md"
