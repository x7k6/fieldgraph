"""The reader and the search index must agree beyond the first page and after edits."""


def test_anchor_selects_a_bounded_source_page_and_never_crosses_documents(api_client, workspace):
    client = api_client
    workspace.write("observations.csv", "sample,reading\n" + "".join(f"{n},baseline\n" for n in range(150))
                    + "150,prismaline\n151,reference\n")
    workspace.write("other.txt", "Just a separate observation.\n")
    client.post("/api/scan", json={"path": "."}).raise_for_status()
    citation = client.get("/api/search", params={"q": "prismaline"}).raise_for_status().json()["citations"][0]
    detail = "/api/documents/" + citation["document_id"]
    page = client.get(detail, params={"limit": 10, "chunk": citation["chunk_id"]}).raise_for_status().json()
    assert page["citations_offset"] == 150 and page["citations_limit"] == 10
    assert page["citations_truncated"] and page["chunk_count"] == 153
    assert [c["line_start"] for c in page["citations"]] == [151, 152, 153]
    assert any(c["chunk_id"] == citation["chunk_id"] and c["text"] == "150,prismaline" for c in page["citations"])
    previous = client.get(detail, params={"limit": 10, "offset": 140}).raise_for_status().json()
    assert [c["line_end"] for c in previous["citations"]] == list(range(141, 151))
    other = client.get("/api/search", params={"q": "separate"}).raise_for_status().json()["citations"][0]
    foreign = client.get("/api/documents/" + other["document_id"], params={"chunk": citation["chunk_id"]}).json()
    assert foreign["citations_offset"] == 0 and foreign["citations"][0]["path"] == "other.txt"
    workspace.write("observations.csv", "sample,reading\n150,corrected\n")
    client.post("/api/scan", json={"path": "."}).raise_for_status()
    changed = client.get(detail, params={"chunk": citation["chunk_id"]}).raise_for_status().json()
    assert changed["citations_offset"] == 0 and not changed["citations_truncated"]
    assert citation["chunk_id"] not in {c["chunk_id"] for c in changed["citations"]}


def test_incomplete_and_oversized_streamed_uploads_preserve_previous_source(api_client, workspace):
    client = api_client
    filename = "field-log.txt"
    original = b"The original observation is intact.\n"
    client.post("/api/upload", files={"file": (filename, original, "text/plain")}).raise_for_status()
    boundary = "FieldgraphStream"
    prefix = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
              "Content-Type: text/plain\r\n\r\n").encode()
    suffix = f"\r\n--{boundary}--\r\n".encode()
    for parts, status in (([prefix, b"A partial observation"], 400),
                          ([prefix, b"x" * 8192, b"y" * 8192, b"z", suffix], 413)):
        result = client.post("/api/upload", content=iter(parts), headers={
            "Content-Type": "multipart/form-data; boundary=" + boundary})
        assert result.status_code == status and result.json()["detail"]
        assert (workspace.vault / "uploads" / filename).read_bytes() == original
        assert client.get("/api/documents").raise_for_status().json()["total"] == 1
