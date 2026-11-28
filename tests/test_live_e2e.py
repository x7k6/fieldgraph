"""Real sockets + Chromium. No endpoint or frontend module is stubbed."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import httpx2 as httpx
import pytest
from playwright.sync_api import expect, sync_playwright

from scripts.services import ROOT, free_port, service

pytestmark = pytest.mark.live


@dataclass(frozen=True)
class Stack:
    api: str
    ui: str
    vault: Path


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    workspace = tmp_path_factory.mktemp("live")
    vault = workspace / "vault"
    vault.mkdir()
    (vault / "station.md").write_text(
        "# Alder Station\n\n[[Alder Basin]] and [[Juniper Creek]] share a field station.\n"
        "The datum at Alder Station is 417 metres above sea level.\n",
        encoding="utf-8",
    )
    (vault / "survey.md").write_text(
        "# Creek Survey\n[[Juniper Creek]] is measured at [[Alder Station]].\n",
        encoding="utf-8",
    )
    node = shutil.which("node")
    npm = shutil.which("npm")
    assert node and npm, "Install Node.js and npm, then run make setup."
    frontend = ROOT / "frontend"
    vite = frontend / "node_modules/vite/bin/vite.js"
    assert vite.is_file(), "Run npm ci --prefix frontend (or make setup) before pytest."
    subprocess.run([npm, "run", "build"], cwd=frontend, check=True, timeout=90)
    with ExitStack() as processes:
        port = free_port()
        api = f"http://127.0.0.1:{port}"
        processes.enter_context(service(
            [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1",
             "--port", str(port), "--workers", "1", "--no-proxy-headers"],
            cwd=ROOT,
            env={"KG_VAULT_ROOT": str(vault), "KG_DB_PATH": str(workspace / "live.sqlite3"),
                 "KG_WATCH_INTERVAL": "0", "KG_MAX_FILE_BYTES": "8388608"},
            ready_url=api + "/api/health", log=workspace / "api.log",
        ))
        ui_port = free_port()
        ui = f"http://127.0.0.1:{ui_port}"
        processes.enter_context(service(
            [node, str(vite), "--host", "127.0.0.1", "--port", str(ui_port), "--strictPort"],
            cwd=frontend, env={"KG_API_URL": api}, ready_url=ui + "/", log=workspace / "vite.log",
        ))
        with httpx.Client(base_url=api, trust_env=False, timeout=20) as client:
            scan = client.post("/api/scan", json={"path": "."}).raise_for_status().json()
            assert scan["errors"] == []
        yield Stack(api=api, ui=ui, vault=vault)


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        instance = pw.chromium.launch(
            executable_path=os.environ.get("KG_CHROMIUM_EXECUTABLE") or None,
            headless=True,
        )
        try:
            yield instance
        finally:
            instance.close()


@pytest.fixture
def page(browser, stack):
    context = browser.new_context(viewport={"width": 1440, "height": 960}, reduced_motion="reduce")
    failures = []
    origins = {stack.api, stack.ui}

    def enforce_local(route):
        url = urlparse(route.request.url)
        if f"{url.scheme}://{url.netloc}" not in origins:
            failures.append(f"Unexpected external request: {url.netloc}")
            route.abort()
        else:
            route.continue_()

    context.route(re.compile(r"^https?://"), enforce_local)
    tab = context.new_page()
    tab.set_default_timeout(10_000)
    tab.on("pageerror", lambda error: failures.append(str(error)))
    tab.on("console", lambda msg: failures.append(msg.text) if msg.type == "error" else None)
    try:
        yield tab
    finally:
        context.close()
    assert not failures, "Browser errors:\n" + "\n".join(failures)


def test_live_api_through_both_origins(stack):
    for origin in (stack.api, stack.ui):
        with httpx.Client(base_url=origin, trust_env=False) as client:
            assert client.get("/api/health").raise_for_status().json()["status"] == "ok"
            data = client.get("/api/search", params={"q": "datum 417 metres"}).raise_for_status().json()
            assert data["citations"][0]["path"] == "station.md"
            assert "417 metres" in data["citations"][0]["text"]
            assert "[1]" in data["answer"]
            graph = client.get("/api/graph").raise_for_status().json()
            ids = {node["id"] for node in graph["nodes"]}
            assert graph["edges"] and all({e["source"], e["target"]} <= ids for e in graph["edges"])


@pytest.mark.parametrize("origin", ["api", "ui"], ids=["production-bundle", "vite-proxy"])
def test_dashboard_boots_on_desktop_and_phone(stack, page, origin):
    if origin == "api":
        page.set_viewport_size({"width": 390, "height": 844})
    assert page.goto(getattr(stack, origin), wait_until="domcontentloaded").ok
    expect(page).to_have_title(re.compile("Fieldgraph", re.I))
    expect(page.locator("main")).to_be_visible()
    expect(page.get_by_test_id("graph-node").first).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "Horizontal overflow"


def test_graph_selection_zoom_and_source_reader(stack, page):
    page.goto(stack.ui)
    nodes = page.get_by_test_id("graph-node")
    expect(nodes.first).to_be_visible()
    # Click a different shape, not the auto-selected node or an adjacent text label.
    choice = page.locator('[data-testid="graph-node"][aria-pressed="false"]').first
    name = choice.get_attribute("aria-label").split(": ", 1)[1]
    choice.locator(".node-shape").click()
    expect(page.get_by_test_id("selected-node")).to_have_text(name)
    expect(page.get_by_test_id("connected-document").first).to_be_visible()
    expect(page.get_by_test_id("citation").first).to_be_visible()
    page.get_by_test_id("zoom-in").click()
    expect(page.get_by_test_id("zoom-level")).to_have_text("125%")
    page.get_by_test_id("zoom-fit").click()
    expect(page.get_by_test_id("zoom-level")).to_have_text("100%")
    page.get_by_test_id("source-link").first.click()
    expect(page.get_by_test_id("cited-passage")).to_be_visible()
    relative = page.get_by_test_id("document-path").inner_text()
    source = (stack.vault / relative).read_text(encoding="utf-8")
    assert page.get_by_test_id("cited-passage").locator("pre").inner_text().strip() in source


def test_cited_question_reader_and_no_evidence(stack, page):
    page.goto(stack.api)
    page.get_by_test_id("nav-search").click()
    page.get_by_test_id("search-input").fill("datum 417 metres")
    page.get_by_test_id("search-submit").click()
    expect(page.get_by_test_id("answer")).to_contain_text("417 metres")
    expect(page.get_by_test_id("citation").first).to_contain_text("station.md")
    page.get_by_test_id("answer-citation").first.click()
    expect(page.get_by_test_id("document-path")).to_have_text("station.md")
    expect(page.get_by_test_id("cited-passage")).to_contain_text("417 metres")
    page.get_by_test_id("nav-search").click()
    page.get_by_test_id("search-input").fill("quasarzephyrette")
    page.get_by_test_id("search-input").press("Enter")
    expect(page.get_by_test_id("no-evidence")).to_be_visible()
    expect(page.get_by_test_id("citation")).to_have_count(0)


def test_browser_upload_scoped_sync_and_live_activity(stack, page):
    page.goto(stack.ui)
    page.get_by_test_id("nav-documents").click()
    page.get_by_test_id("open-upload").click()
    content = b"# Sample label\nThe isobarogram label reads <b>control sample</b>.\n"
    page.get_by_test_id("upload-input").set_input_files(
        {"name": "sample-label.md", "mimeType": "text/markdown", "buffer": content}
    )
    page.get_by_test_id("upload-submit").click()
    expect(page.get_by_test_id("operation-result")).to_contain_text("uploads/sample-label.md")
    page.get_by_role("link", name="Open document").click()
    expect(page.get_by_test_id("document-path")).to_have_text("uploads/sample-label.md")
    # Markup in the uploaded document stays literal in the source reader.
    expect(page.get_by_test_id("document-passage").first).to_contain_text("<b>control sample</b>")
    assert (stack.vault / "uploads/sample-label.md").read_bytes() == content

    sub = stack.vault / "field-visit"
    sub.mkdir()
    (sub / "check.txt").write_text("Survey tag: cyanplover.\n", encoding="utf-8")
    (stack.vault / "out-of-scope.txt").write_text("This record is awaiting approval.\n", encoding="utf-8")
    page.get_by_test_id("nav-documents").click()
    page.get_by_test_id("open-scan").click()
    page.get_by_test_id("scan-path").fill("field-visit")
    page.get_by_test_id("scan-submit").click()
    expect(page.get_by_test_id("operation-result")).to_contain_text("Scope: field-visit")
    page.get_by_test_id("operation-done").click()
    expect(page.get_by_test_id("document-list")).to_contain_text("field-visit/check.txt")
    expect(page.get_by_test_id("document-list")).not_to_contain_text("out-of-scope.txt")
    page.get_by_test_id("nav-activity").click()
    expect(page.get_by_test_id("activity-list")).to_contain_text("field-visit/check.txt")
    expect(page.get_by_test_id("activity-list")).to_contain_text("uploads/sample-label.md")
    page.get_by_test_id("nav-search").click()
    page.get_by_test_id("search-input").fill("cyanplover")
    page.get_by_test_id("search-submit").click()
    expect(page.get_by_test_id("citation").first).to_contain_text("field-visit/check.txt")


def test_late_source_citation_opens_in_long_document(stack, page):
    # Row-oriented CSV produces more chunks than one document-detail response.
    # A source link must still resolve exactly (including after a browser reload).
    text = "row,reading\n" + "".join(f"{n},baseline\n" for n in range(140)) + "141,midnightamber\n"
    with httpx.Client(base_url=stack.api, trust_env=False) as client:
        doc = client.post("/api/upload", files={"file": ("transect.csv", text, "text/csv")}).raise_for_status().json()
        assert doc["chunk_count"] > 100
        evidence = client.get("/api/search", params={"q": "midnightamber"}).raise_for_status().json()["citations"][0]
        assert evidence["line_start"] == evidence["line_end"] == 142
    page.goto(stack.api + "/#/search?q=midnightamber")
    page.get_by_test_id("answer-citation").first.click()
    expect(page.get_by_test_id("document-path")).to_have_text("uploads/transect.csv")
    expect(page.get_by_test_id("cited-passage")).to_contain_text("141,midnightamber")
    page.reload()
    expect(page.get_by_test_id("cited-passage")).to_contain_text("Line 142")


def test_restart_recovers_uploaded_source_and_resumes_watching(tmp_path):
    """Two independent OS processes share only a vault and its persisted database."""
    vault = tmp_path / "vault"
    vault.mkdir()
    env = {"KG_DB_PATH": str(tmp_path / "index.sqlite3"), "KG_VAULT_ROOT": str(vault)}

    def start(interval):
        port = free_port()
        url = f"http://127.0.0.1:{port}"
        server = service(
            [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1",
             "--port", str(port), "--no-proxy-headers"],
            cwd=ROOT, env={**env, "KG_WATCH_INTERVAL": str(interval)},
            ready_url=url + "/api/health", log=tmp_path / f"server-{port}.log",
        )
        return server, httpx.Client(base_url=url, trust_env=False, timeout=10)

    first, connection = start(0)
    with first, connection as client:
        payload = b"# Instrument ledger\nThe old sensor is designated thunderquartz.\n"
        doc = client.post("/api/upload", files={"file": ("ledger.md", payload, "text/markdown")}).raise_for_status().json()
        assert doc["status"] == "indexed"
        stored = vault / doc["path"]
        assert stored.read_bytes() == payload

    second, connection = start(1)
    with second, connection as client:
        assert client.get("/api/status").raise_for_status().json()["watch"]["enabled"]
        assert client.get(f"/api/documents/{doc['id']}").raise_for_status().json()["path"] == doc["path"]
        def search(q):
            return client.get("/api/search", params={"q": q}).raise_for_status().json()["citations"]

        assert search("thunderquartz")[0]["document_id"] == doc["id"]
        stored.write_text("# Instrument ledger\nThe replacement sensor is named juniperprism.\n", encoding="utf-8")
        until = time.monotonic() + 12
        while not (updated := search("juniperprism")) and time.monotonic() < until:
            time.sleep(0.1)
        assert updated and updated[0]["document_id"] == doc["id"]
        assert "juniperprism" in updated[0]["text"]
        assert not search("thunderquartz"), "Stale evidence remained after the watcher reconciled an edit"
