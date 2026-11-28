import ast
import csv
import hashlib
import re
from decimal import Decimal
from pathlib import Path
from statistics import median

import pytest

from .qa_support import (all_documents, assert_cited, assert_document, assert_graph,
                         assert_grounded, run_generator)


def manifest(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


def test_generator_is_reproducible_and_preserves_user_work(sample_vault, tmp_path):
    root = tmp_path / "mixed vault"
    root.mkdir()
    user_note = root / "my-unpublished-observations.md"
    user_note.write_text("Original measurements.\n", encoding="utf-8")
    different_cwd = run_generator(root)
    assert different_cwd.returncode == 0, different_cwd.stderr
    entries = manifest(root)
    assert entries.pop(user_note.name) == hashlib.sha256(b"Original measurements.\n").hexdigest()
    assert entries == manifest(sample_vault)
    assert len(entries) > 200
    assert {Path(name).suffix for name in entries} == {".md", ".csv", ".py", ".js"}

    mtimes = {p: p.stat().st_mtime_ns for p in root.rglob("*") if p.is_file()}
    second = run_generator(root)
    assert second.returncode == 0, second.stderr
    assert mtimes == {p: p.stat().st_mtime_ns for p in root.rglob("*") if p.is_file()}

    # Removing a generated file while editing another should not silently
    # regenerate the former before discovering the conflicting user edit.
    (root / "atlas.md").unlink()
    edited = root / "stations/reed-marsh/profile.md"
    edited.write_text("My annotations belong to me.\n", encoding="utf-8")
    before = manifest(root)
    conflict = run_generator(root)
    assert conflict.returncode != 0 and str(edited) in conflict.stderr
    assert manifest(root) == before


@pytest.mark.parametrize("symlink", ["atlas.md", "stations", "."])
def test_generator_does_not_follow_output_symlinks(tmp_path, symlink):
    root = tmp_path / "source"
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir()
    owner = unrelated / "ledger.md"
    owner.write_text("Neighboring data.\n", encoding="utf-8")
    if symlink == ".":
        root.symlink_to(unrelated, target_is_directory=True)
    else:
        root.mkdir()
        if symlink == "stations":
            (root / symlink).symlink_to(unrelated, target_is_directory=True)
        else:
            (root / symlink).symlink_to(owner)
    before = manifest(unrelated)
    assert run_generator(root).returncode != 0
    assert manifest(unrelated) == before
    if symlink != ".":
        assert {p.name for p in root.iterdir()} == {symlink}


def test_sample_evidence_trails_are_connected_and_numbers_match_measurements(sample_vault):
    files = {p.resolve() for p in sample_vault.rglob("*") if p.is_file()}
    # Independently follow ordinary Markdown links starting from the atlas,
    # requiring all CSV/Python/JS assets to be reachable, not just present.
    stack = [(sample_vault / "atlas.md").resolve()]
    reached = set()
    while stack:
        path = stack.pop()
        if path in reached:
            continue
        reached.add(path)
        assert path in files, f"broken or external sample link: {path}"
        if path.suffix == ".md":
            targets = re.findall(r"\[[^\]]+\]\(([^)]+)\)", path.read_text(encoding="utf-8"))
            stack.extend((path.parent / target).resolve() for target in targets)
    assert reached == files

    for table in sample_vault.rglob("*.csv"):
        with table.open(encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream)
            rows = list(reader)
        columns = set(reader.fieldnames) - {"station", "basin", "date_utc", "instrument", "unit", "quality", "field_remark"}
        assert len(columns) == 1
        column = columns.pop()
        assert len({row["date_utc"] for row in rows}) == len(rows) >= 3
        assert {r["quality"] for r in rows} == {"accepted", "review"}
        assert any("\n" in r["field_remark"] for r in rows)
        expected = median([Decimal(row[column]) for row in rows if row["quality"] == "accepted"])
        note = next(table.parent.glob("*.md")).read_text(encoding="utf-8")
        assert f"**{expected:.2f} {rows[0]['unit']}**" in note
        assert rows[0]["instrument"] in note and rows[0]["station"] in note
        script = next(table.parent.glob("*.py")).read_text(encoding="utf-8")
        ast.parse(script)  # never import or execute a document from the vault
        assert table.name in script and column in script
        js = next(table.parent.glob("*.js")).read_text(encoding="utf-8")
        assert table.name in js and column in js


def test_full_synthetic_index_has_consistent_documents_graph_and_search(sample_vault, tmp_path):
    from backend.engine import Engine

    db = tmp_path / "network.sqlite3"
    engine = Engine(db_path=db, vault_root=sample_vault)
    sources = {p.relative_to(sample_vault).as_posix(): p.read_text(encoding="utf-8")
               for p in sample_vault.rglob("*") if p.is_file()}
    assert len(sources) > 200
    report = engine.scan()
    assert report["indexed"] == len(sources) and report["errors"] == []
    docs = all_documents(engine, page_size=17)
    counts = engine.status()["counts"]
    assert set(docs) == set(sources)
    assert counts["documents"] == len(sources) and counts["errors"] == 0
    assert counts["chunks"] == sum(doc["chunk_count"] for doc in docs.values())
    assert counts["nodes"] > len(docs) and counts["edges"] > len(docs)
    for doc in docs.values():
        assert_document(doc)
        assert doc["status"] == "indexed"
        detail = engine.document(doc["id"])
        assert detail["citations"]
        for citation in detail["citations"]:
            assert_grounded(citation, sources, docs)

    graph = engine.graph(limit=40)
    ids = assert_graph(graph, 40)
    assert len(ids) > 1 and graph["edges"]
    root = graph["edges"][0]["source"]
    neighborhood = engine.node(root, depth=3, limit=7)
    assert_graph(neighborhood, 7, root=root)
    for citation in neighborhood["citations"]:
        assert_grounded(citation, sources, docs)

    query = "Solstice Weir"
    result = engine.search(query, limit=3)
    assert_cited(result, query, 3)
    leading = result["citations"][0]
    assert leading["path"].startswith("stations/alder-creek/") and query in leading["text"]
    for citation in result["citations"]:
        assert_grounded(citation, sources, docs)

    fresh = Engine(db_path=db, vault_root=sample_vault)
    assert fresh.status()["counts"] == counts
    second = fresh.scan()
    assert (second["indexed"], second["unchanged"], second["removed"], second["errors"]) == (0, len(docs), 0, [])
    assert fresh.status()["counts"] == counts
    assert fresh.search("lunisolar ephemerides", limit=3)["citations"] == []
