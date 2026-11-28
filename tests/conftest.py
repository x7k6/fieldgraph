import pytest

from .qa_support import Workspace, run_generator, write_corpus


@pytest.fixture
def workspace(tmp_path):
    vault = tmp_path / "field vault"
    vault.mkdir()
    return Workspace(vault, tmp_path / "fieldgraph.sqlite3")


@pytest.fixture
def engine(workspace):
    from backend.engine import Engine

    return Engine(db_path=workspace.db, vault_root=workspace.vault)


@pytest.fixture
def corpus(workspace):
    return write_corpus(workspace)


@pytest.fixture
def indexed(engine, corpus):
    engine.scan()
    return engine


@pytest.fixture
def api_client(workspace, monkeypatch):
    # Module-level `app` and the factory-created instance both belong to a
    # disposable workspace, even if the implementation initializes on import.
    monkeypatch.setenv("KG_VAULT_ROOT", str(workspace.vault))
    monkeypatch.setenv("KG_DB_PATH", str(workspace.db))
    monkeypatch.setenv("KG_WATCH_INTERVAL", "0")
    monkeypatch.setenv("KG_MAX_FILE_BYTES", "16384")
    from fastapi.testclient import TestClient

    from backend.main import create_app

    with TestClient(create_app(), base_url="http://127.0.0.1") as client:
        yield client


@pytest.fixture(scope="session")
def sample_vault(tmp_path_factory):
    output = tmp_path_factory.mktemp("meridian") / "vault"
    result = run_generator(output)
    assert result.returncode == 0, result.stderr
    return output
