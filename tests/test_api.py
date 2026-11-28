from urllib.parse import quote

import pytest

from .qa_support import assert_cited, assert_document, assert_graph, assert_grounded


def ok(response):
    assert response.is_success, (response.status_code, response.text)
    return response.json()


def rejected(response, *, code=None):
    if code is None:
        assert 400 <= response.status_code < 500, response.text
    else:
        assert response.status_code == code, response.text
    assert response.json()["detail"]


def test_health_scoped_scan_inventory_status_and_navigation(api_client, corpus):
    client = api_client
    health = ok(client.get("/api/health"))
    assert health["status"] == "ok" and health["version"]
    scoped = ok(client.post("/api/scan", json={"path": "field"}))
    expected = {path for path in corpus if path.startswith("field/")}
    assert scoped["indexed"] == len(expected) and scoped["errors"] == []
    first = ok(client.get("/api/documents"))
    assert first["total"] == len(expected) and {d["path"] for d in first["documents"]} == expected

    report = ok(client.post("/api/scan", json={"path": "."}))
    assert report["unchanged"] == len(expected) and report["indexed"] == len(corpus) - len(expected)
    assert report["errors"] == [] and report["removed"] == 0
    docs = {}
    for offset in range(0, len(corpus), 2):
        page = ok(client.get("/api/documents", params={"limit": 2, "offset": offset}))
        assert len(page["documents"]) <= 2 and page["total"] == len(corpus)
        for d in page["documents"]:
            assert_document(d)
            assert d["path"] not in docs
            docs[d["path"]] = d
    assert set(docs) == set(corpus)
    assert ok(client.get("/api/documents", params={"limit": 2, "offset": len(corpus)}))["documents"] == []
    status = ok(client.get("/api/status"))
    assert status["watch"]["enabled"] is False and status["watch"]["interval_seconds"] == 0
    counts = status["counts"]
    assert counts["documents"] == len(docs) and counts["chunks"] == sum(d["chunk_count"] for d in docs.values())
    assert counts["nodes"] >= len(docs) and counts["edges"] > 0 and counts["errors"] == 0
    assert status["activity"]
    for entry in status["activity"]:
        assert entry["path"] and entry["status"] and entry["timestamp"]

    query = "What pressure did the quartz barometer record?"
    answer = ok(client.get("/api/search", params={"q": query, "limit": 1}))
    assert_cited(answer, query, 1)
    citation = answer["citations"][0]
    assert "985.2" in answer["answer"] and citation["page"] == 2
    assert_grounded(citation, corpus, docs)
    detail = ok(client.get("/api/documents/" + quote(citation["document_id"], safe="")))
    assert detail["path"] == "survey/piers.pdf" and citation["chunk_id"] in {c["chunk_id"] for c in detail["citations"]}
    absent = ok(client.get("/api/search", params={"q": "lunisolar ephemerides"}))
    assert absent["citations"] == [] and absent["answer"].strip()

    graph = ok(client.get("/api/graph", params={"limit": 20}))
    assert_graph(graph, 20)
    root = graph["edges"][0]["source"]
    neighborhood = ok(client.get("/api/graph/nodes/" + quote(root, safe=""), params={"depth": 2, "limit": 12}))
    assert_graph(neighborhood, 12, root=root)
    assert neighborhood["documents"] and neighborhood["citations"]
    assert all(d["id"] == docs[d["path"]]["id"] for d in neighborhood["documents"])
    for c in neighborhood["citations"]:
        assert_grounded(c, corpus, docs)


def test_upload_publishes_current_bytes_and_keeps_good_version_on_rejection(api_client, workspace):
    name = "stream résumé.md"
    rel = f"uploads/{name}"
    target = workspace.vault / rel
    original = b"# Gauge register\nThe Plover Mark reached 37 cm.\n"
    corrected = b"# Revised register\nThe Avocet Mark reached 41 cm.\n"

    def send(content):
        return api_client.post("/api/upload", files={"file": (name, content, "text/markdown")})

    created = ok(send(original))
    assert_document(created)
    assert created["path"] == rel and created["status"] == "indexed"
    assert target.read_bytes() == original
    updated = ok(send(corrected))
    assert updated["path"] == rel and target.read_bytes() == corrected
    assert ok(api_client.get("/api/documents"))["total"] == 1
    assert not ok(api_client.get("/api/search", params={"q": "Plover"}))["citations"]
    rejected(send(b"x" * (16384 + 1)), code=413)
    assert target.read_bytes() == corrected and list(target.parent.iterdir()) == [target]
    result = ok(api_client.get("/api/search", params={"q": "Avocet", "limit": 1}))
    assert_cited(result, "Avocet", 1)
    assert_grounded(result["citations"][0], {rel: corrected.decode()}, {rel: updated})


@pytest.mark.parametrize("path,params", [
    ("/api/documents", {"offset": -1}), ("/api/documents", {"limit": "ten"}),
    ("/api/graph", {"limit": 0}), ("/api/graph", {"limit": 10**8}),
    ("/api/graph/nodes/missing", {"depth": 0}), ("/api/graph/nodes/missing", {"depth": 4}),
    ("/api/search", {}), ("/api/search", {"q": "  "}),
    ("/api/search", {"q": "quartz", "limit": 0}), ("/api/search", {"q": "quartz", "limit": 10**8}),
])
def test_invalid_route_parameters_have_structured_errors(api_client, path, params):
    response = api_client.get(path, params=params)
    assert response.status_code in (400, 422), (params, response.text)
    rejected(response)


def test_route_errors_do_not_create_documents(api_client, workspace):
    for path in ("/api/documents/unknown", "/api/graph/nodes/unknown"):
        rejected(api_client.get(path), code=404)
    rejected(api_client.post("/api/scan", json={"path": "missing-station"}), code=404)
    rejected(api_client.post("/api/scan", json={"path": str(workspace.vault)}))
    rejected(api_client.post("/api/scan", json={"path": "../neighbor"}))
    rejected(api_client.post("/api/upload", json={"file": "note.md"}))
    rejected(api_client.post("/api/upload", files={"other": ("note.md", b"notes")}))
    rejected(api_client.post("/api/upload", files={"file": ("sketch.png", b"image")}))
    assert ok(api_client.get("/api/documents"))["total"] == 0


def test_upload_confined_to_real_uploads_directory(api_client, workspace, tmp_path):
    neighbor = tmp_path / "other-vault"
    neighbor.mkdir()
    entry = neighbor / "keeper.txt"
    entry.write_text("Preserve my original notes.\n", encoding="utf-8")
    (workspace.vault / "uploads").symlink_to(neighbor, target_is_directory=True)
    rejected(api_client.post("/api/upload", files={"file": ("keeper.txt", b"New field entry")}))
    assert entry.read_text(encoding="utf-8") == "Preserve my original notes.\n"
    assert list(neighbor.iterdir()) == [entry]
    assert ok(api_client.get("/api/documents"))["total"] == 0


def test_loopback_service_accepts_same_origin_writes_only(api_client, workspace):
    workspace.write("quiet.txt", "The night was clear.\n")
    rejected(api_client.post("/api/scan", json={"path": "."}, headers={"Origin": "https://other.invalid"}), code=403)
    assert ok(api_client.get("/api/documents"))["total"] == 0
    rejected(api_client.get("/api/status", headers={"Host": "other.invalid"}), code=400)
    assert ok(api_client.post("/api/scan", json={"path": "."}, headers={"Origin": "http://127.0.0.1"}))["indexed"] == 1
