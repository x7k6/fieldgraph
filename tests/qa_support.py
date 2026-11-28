"""Source-grounded assertions shared by the public-engine and route tests."""

import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Workspace:
    vault: Path
    db: Path

    def write(self, relative, content):
        target = self.vault / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return target


def text_pdf(pages):
    """A genuine multi-page text PDF with Helvetica, content streams and xref.

    Keeping the small writer independent of the reader gives us known original
    page and line coordinates without an OCR tool or a PDF-generation package.
    ``pages`` is a list of ASCII strings, one per page.
    """
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(len(pages)))
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Count {len(pages)} /Kids [{kids}] >>".encode(),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, page in enumerate(pages):
        commands = ["BT", "/F1 12 Tf", "14 TL", "50 740 Td"]
        for line in page.splitlines():
            literal = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            commands.extend([f"({literal}) Tj", "T*"])
        stream = ("\n".join(commands) + "\nET\n").encode("ascii")
        objects.extend([
            ("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
             "/Resources << /Font << /F1 3 0 R >> >> "
             f"/Contents {5 + 2 * i} 0 R >>").encode(),
            f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"endstream",
        ])
    data = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(data)
    data.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        data.extend(f"{offset:010} 00000 n \n".encode())
    data.extend((f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
                 f"startxref\n{xref}\n%%EOF\n").encode())
    return bytes(data)


PDF_PAGES = ("Pier survey\nThe Kestrel Sound Observatory compares coastal wind records.",
             "Reference chamber\nThe quartz barometer recorded 985.2 hectopascals at noon.")


def write_corpus(workspace):
    # Two observations share a station but differ in topic and value. File
    # names do not give away the answer to any of the six golden questions.
    sources = {
        "field/april.md": "# Spring bulletin\n\nAlder Creek Observatory monitors Juniper Basin.\n"
                          "The Solstice Weir crest reached 47.6 centimetres on 18 April.\n",
        "field/staff.csv": "station,date,remark\n"
                           'Alder Creek Observatory,2025-04-18,"After the thaw, check the gauge;\n'
                           'the bronze reference plate settled at 12.8 millimetres."\n'
                           'Reed Marsh Observatory,2025-04-19,"No change at the culvert."\n',
        "analysis/offset.py": '"""Frostline calibration subtracts 0.37 metres from the raw stage."""\n\n'
                              "def compensate_drift(raw_stage):\n    return raw_stage - 0.37\n",
        "display/contour.js": "// The amber contour marks a temperature above 14.2 degrees.\n"
                              'export const contour = t => t > 14.2 ? "amber" : "slate";\n',
        "field/margin.txt": "Reed Marsh Observatory\n"
                            "Triplicate lysimeters measured 6.8 millimetres of seepage at Reed Marsh.\n",
        "survey/piers.pdf": PDF_PAGES,
    }
    for rel, source in sources.items():
        workspace.write(rel, text_pdf(source) if isinstance(source, tuple) else source)
    return sources


def assert_identifier(value):
    assert isinstance(value, str) and value
    assert not re.search(r"[\s/?#]", value), f"not a URL-safe identifier: {value!r}"


def assert_document(doc):
    assert_identifier(doc["id"])
    path = Path(doc["path"])
    assert not path.is_absolute() and ".." not in path.parts
    assert doc["title"].strip()
    assert doc["kind"] == path.suffix.lower()[1:]
    assert doc["status"] in {"indexed", "empty", "error"}
    assert isinstance(doc["chunk_count"], int)
    assert (doc["chunk_count"] > 0 if doc["status"] == "indexed" else doc["chunk_count"] == 0)


def assert_grounded(citation, sources, documents):
    """Cross-check the excerpt against *original* physical lines, not the DB."""
    rel = citation["path"]
    assert citation["document_id"] == documents[rel]["id"]
    assert citation["chunk_id"] is not None and str(citation["chunk_id"])
    source = sources[rel]
    if isinstance(source, tuple):
        page = citation["page"]
        assert isinstance(page, int) and 1 <= page <= len(source)
        lines = source[page - 1].splitlines(keepends=True)
    else:
        assert citation["page"] is None
        lines = source.splitlines(keepends=True)
    first, last = citation["line_start"], citation["line_end"]
    assert isinstance(first, int) and isinstance(last, int)
    assert 1 <= first <= last <= len(lines), (rel, first, last, len(lines))
    evidence = citation["text"]
    assert evidence.strip(), citation
    assert evidence in "".join(lines[first - 1:last]), (rel, first, last, evidence)


def assert_cited(result, query, limit):
    assert result["query"] == query
    citations = result["citations"]
    assert 0 < len(citations) <= limit
    markers = [int(n) for n in re.findall(r"\[(\d+)\]", result["answer"])]
    assert 1 in markers and all(1 <= n <= len(citations) for n in markers), result["answer"]
    ids = [(c["document_id"], c["chunk_id"]) for c in citations]
    assert len(set(ids)) == len(ids), "the same chunk was counted twice"


def assert_graph(graph, limit, *, root=None):
    assert len(graph["nodes"]) <= limit
    ids = {node["id"] for node in graph["nodes"]}
    assert len(ids) == len(graph["nodes"])
    for node in graph["nodes"]:
        assert_identifier(node["id"])
        assert node["type"] in {"document", "entity"} and node["label"].strip()
    if root is not None:
        assert graph["node"]["id"] == root
        ids.add(root)
    for edge in graph["edges"]:
        assert {edge["source"], edge["target"]} <= ids, ("dangling endpoint", edge)
        assert edge["type"] and edge["weight"] > 0
    return ids


def all_documents(engine, page_size=19):
    first = engine.documents(limit=page_size, offset=0)
    total = first["total"]
    docs = first["documents"][:]
    assert len(docs) == min(page_size, total)
    for offset in range(page_size, total, page_size):
        page = engine.documents(limit=page_size, offset=offset)
        assert page["total"] == total
        assert len(page["documents"]) == min(page_size, total - offset)
        docs.extend(page["documents"])
    assert engine.documents(limit=page_size, offset=total)["documents"] == []
    assert len({doc["id"] for doc in docs}) == len({doc["path"] for doc in docs}) == total
    return {doc["path"]: doc for doc in docs}


def run_generator(output):
    return subprocess.run([sys.executable, str(ROOT / "data/generate_sample.py"),
                           "--output", str(output)], cwd=output.parent,
                          capture_output=True, text=True, timeout=60)
