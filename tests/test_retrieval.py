import pytest

from .qa_support import all_documents, assert_cited, assert_document, assert_grounded


# Expected facts, documents and physical source lines are hand-labelled; the
# oracle is independent of tokenization, chunk IDs and ranking implementation.
@pytest.mark.parametrize("query,path,fact,line,page", [
    ("How high was the Solstice Weir crest?", "field/april.md", "47.6", 4, None),
    ("How far did the bronze reference plate settle?", "field/staff.csv", "12.8", 3, None),
    ("How much does Frostline calibration subtract?", "analysis/offset.py", "0.37", 1, None),
    ("What temperature does the amber contour mark?", "display/contour.js", "14.2", 1, None),
    ("How much seepage did the triplicate lysimeters measure?", "field/margin.txt", "6.8", 2, None),
    ("What pressure did the quartz barometer record?", "survey/piers.pdf", "985.2", 2, 2),
], ids=["markdown", "multiline-csv", "python", "javascript", "text", "pdf-page-two"])
def test_answer_cites_the_correct_observation(indexed, corpus, query, path, fact, line, page):
    docs = all_documents(indexed)
    result = indexed.search(query, limit=3)
    assert_cited(result, query, 3)
    assert fact in result["answer"]
    leading = result["citations"][0]
    assert (leading["path"], leading["page"]) == (path, page)
    assert fact in leading["text"] and leading["line_start"] <= line <= leading["line_end"]
    for citation in result["citations"]:
        assert_grounded(citation, corpus, docs)


def test_unrelated_plain_language_question_has_no_evidence(indexed):
    query = "Which minerals make up lunar maria?"
    result = indexed.search(query, limit=5)
    assert result["query"] == query and result["answer"].strip()
    assert result["citations"] == []
    assert "[1]" not in result["answer"]


def test_paraphrased_question_finds_the_measurement_without_shared_keywords(engine, workspace):
    sources = {
        "visits/august.txt": "Across the Sedge wetland watershed, precipitation totalled 83 millimetres.\n",
        "visits/july.txt": "The tide at Kestrel Sound rose 1.74 metres at dusk.\n",
        "visits/june.txt": "Air temperature above the terraces averaged 18.3 degrees.\n",
    }
    for path, text in sources.items():
        workspace.write(path, text)
    engine.scan()
    query = "How much rainfall in the marsh catchment?"
    answer = engine.search(query, limit=1)
    assert_cited(answer, query, 1)
    assert "83 millimetres" in answer["answer"]
    first = answer["citations"][0]
    assert first["path"] == "visits/august.txt"
    assert_grounded(first, sources, all_documents(engine))


def test_crlf_quoted_csv_preserves_embedded_quotes_and_physical_lines(engine, workspace):
    rel = "monitoring/benchmarks.csv"
    source = ('gauge,remark\r\nAlder,"A line was moved, then checked.\r\n'
              'The brass plate reads ""Oriole Datum"" at 17.3 cm."\r\n'
              'Birch,"The linnet benchmark stayed at 22.9 cm."\r\n')
    workspace.write(rel, source)
    engine.ingest(rel)
    docs = all_documents(engine)
    for query, expected_line in (("Oriole Datum", 3), ("linnet", 4)):
        first = engine.search(query, limit=1)["citations"][0]
        assert query in first["text"] and first["line_start"] <= expected_line <= first["line_end"]
        assert_grounded(first, {rel: source}, docs)


def test_all_supported_formats_have_grounded_document_excerpts(indexed, corpus):
    docs = all_documents(indexed, page_size=2)
    assert set(docs) == set(corpus)
    for doc in docs.values():
        assert_document(doc)
        assert doc["status"] == "indexed"
        detail = indexed.document(doc["id"])
        assert detail["path"] == doc["path"] and detail["id"] == doc["id"]
        assert detail["citations"]
        for citation in detail["citations"]:
            assert citation["path"] == doc["path"]
            assert_grounded(citation, corpus, docs)
    pages = indexed.document(docs["survey/piers.pdf"]["id"])["citations"]
    assert {citation["page"] for citation in pages} == {1, 2}
    counts = indexed.status()["counts"]
    assert counts["documents"] == len(corpus) and counts["errors"] == 0
    assert counts["chunks"] == sum(d["chunk_count"] for d in docs.values())


def long_log(kind):
    # A physically multiline CSV row must not shift the coordinates for every
    # subsequent row. In the code variants each entry is a valid comment.
    lines = {"csv": ["day,observation"], "py": ['"""Station calibration ledger."""'],
             "md": ["# Calibration ledger"], "js": ["// Calibration ledger"],
             "txt": ["Calibration ledger"]}[kind]
    targets = {}
    landmarks = {12: "travertine", 317: "cordierite", 713: "dolomite"}
    for day in range(720):
        text = landmarks.get(day, "baseline") + f" reading {day}: reference alignment confirmed."
        if kind == "csv":
            lines.extend([f'{day},"Checked staffs, reset ruler;', text + '"'])
        elif kind in {"py", "js"}:
            lines.append(("# " if kind == "py" else "// ") + text)
        else:
            lines.append(text)
        if day in landmarks:
            targets[landmarks[day]] = len(lines)
    return "\n".join(lines) + "\n", targets


@pytest.mark.parametrize("kind", ["md", "txt", "csv", "py", "js"])
def test_chunked_ledger_can_retrieve_early_middle_and_late_lines(engine, workspace, kind):
    source, targets = long_log(kind)
    rel = "field/ledger." + kind
    workspace.write(rel, source)
    engine.ingest(rel)
    docs = all_documents(engine)
    assert docs[rel]["chunk_count"] > 1
    found = set()
    for term, expected_line in targets.items():
        result = engine.search(term, limit=3)
        assert_cited(result, term, 3)
        hits = [c for c in result["citations"] if term in c["text"]]
        assert hits, f"{kind}: lost {term!r} at physical line {expected_line}"
        for citation in hits:
            assert_grounded(citation, {rel: source}, docs)
            assert citation["line_start"] <= expected_line <= citation["line_end"]
            found.add(citation["chunk_id"])
    assert len(found) >= 2, "a search must distinguish different parts of a long source"


def test_search_limit_bounds_even_a_high_frequency_measurement(engine, workspace):
    for i in range(11):
        workspace.write(f"round-{i:02}.md", f"# Visit {i}\nThe levelling benchmark was {18 + i} cm.\n")
    engine.scan()
    query = "levelling benchmark"
    one = engine.search(query, limit=1)
    several = engine.search(query, limit=4)
    assert_cited(one, query, 1)
    assert_cited(several, query, 4)
    assert len(several["citations"]) > 1
    assert all("levelling benchmark" in c["text"] for c in several["citations"])
