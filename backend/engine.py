"""One-vault local index: atomic per-file replacement and snapshot-consistent reads."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path, PurePosixPath

from . import engine_queries as queries
from .engine_schema import SCHEMA, SCHEMA_VERSION
from .engine_text import canonical, embedding, entity_labels
from .parsers import ParseError, Parsed, ScanCancelled, fallback_title, parse_document
from .vault import FileRead, UnsafePath, Vault, relative_path as checked_path


def _key(prefix: str, *parts: str) -> str:
    digest = hashlib.blake2b("\0".join(parts).encode("utf-8"), digest_size=16)
    return f"{prefix}_{digest.hexdigest()}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _number(value: int, name: str, minimum: int, maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}.")
    if maximum is not None and value > maximum:
        raise ValueError(f"{name} must be <= {maximum}.")
    return value


@contextmanager
def _transaction(db: sqlite3.Connection, *, write: bool = False):
    db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


class Engine:
    def __init__(self, db_path: Path, vault_root: Path, max_file_bytes: int = 8 * 1024 * 1024):
        self.max_file_bytes = _number(max_file_bytes, "max_file_bytes", 1, 1024**3)
        root, db_path = Path(vault_root).expanduser(), Path(db_path).expanduser()
        if root.is_symlink() or db_path.is_symlink():
            raise UnsafePath("Vault and database must not be symbolic links.")
        self.db_path, self.vault_root = db_path.resolve(), root.resolve()
        if self.db_path.is_relative_to(self.vault_root):
            raise ValueError("The index database must be outside the vault.")
        self._vault = Vault(root, self.max_file_bytes)
        self._writer = threading.Lock()
        self._graphs = queries.GraphIndex()
        self.db_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # SQLite's default creation mode can be group/world-readable. Reserve a
        # new DB privately without changing the process umask or an existing DB.
        try:
            fd = os.open(self.db_path, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            if self.db_path.is_symlink() or not self.db_path.is_file():
                raise ValueError("The database must be a regular file.")
        else:
            os.close(fd)
        with self._connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, SCHEMA_VERSION):
                raise ValueError("Unsupported index schema; use a new database path to rebuild.")
            try:
                db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
                db.execute("INSERT OR IGNORE INTO metadata VALUES ('vault_root',?)", (str(self.vault_root),))
                stored = db.execute("SELECT value FROM metadata WHERE key='vault_root'").fetchone()[0]
                if stored != str(self.vault_root):
                    raise ValueError("This database belongs to a different vault; choose a separate database.")
                db.execute("INSERT OR IGNORE INTO metadata VALUES ('revision','0')")
                db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                db.commit()
            except BaseException:
                db.rollback()
                raise

    @contextmanager
    def _connection(self, *, snapshot: bool = False) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.db_path, isolation_level=None, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=NORMAL")
            if snapshot:
                db.execute("PRAGMA query_only=ON")
                with _transaction(db):
                    yield db
            else:
                yield db
        finally:
            db.close()

    @staticmethod
    def _event(db, path: str, status: str, timestamp: str, message: str | None = None) -> None:
        db.execute("INSERT INTO activity(path,status,timestamp,message) VALUES (?,?,?,?)",
                   (path, status, timestamp, message))
        db.execute("DELETE FROM activity WHERE seq <= (SELECT max(seq)-100 FROM activity)")

    @staticmethod
    def _finish_change(db, *, prune: bool = True) -> None:
        if prune:
            db.execute("""DELETE FROM nodes WHERE type='entity' AND NOT EXISTS
                (SELECT 1 FROM edges WHERE target=nodes.id AND type='mentions')""")
        db.execute("UPDATE metadata SET value=CAST(value AS INTEGER)+1 WHERE key='revision'")

    def _remove(self, db, paths: list[str], stopped: Callable[[], bool] | None = None) -> int:
        if not paths:
            return 0
        removed = 0
        with _transaction(db, write=True):
            stamp = _now()
            for path in paths:
                if stopped and stopped():
                    raise ScanCancelled
                if db.execute("DELETE FROM documents WHERE path=?", (path,)).rowcount:
                    self._event(db, path, "removed", stamp)
                    removed += 1
            if removed:
                self._finish_change(db)
        return removed

    def _index(self, db, path: str, stopped: Callable[[], bool] | None = None) -> tuple[dict, bool]:
        try:
            source = self._vault.read(path)
        except FileNotFoundError:
            raise
        except OSError as exc:
            source = FileRead(f"io:{exc.errno}", None, None, None, exc.strerror or "Could not read source.")

        doc_id = _key("doc", path)
        old = db.execute("SELECT signature,mtime_ns FROM documents WHERE id=?", (doc_id,)).fetchone()
        if old is not None and old["signature"] == source.signature:
            if old["mtime_ns"] != source.mtime_ns:
                db.execute("UPDATE documents SET mtime_ns=? WHERE id=?", (source.mtime_ns, doc_id))
            return queries.document(db, doc_id), False

        parsed = Parsed(fallback_title(path), [])
        error = source.error
        if source.data is not None:
            try:
                parsed = parse_document(path, source.data, stopped=stopped)
            except ParseError as exc:
                error = str(exc)
        status = "error" if error else "indexed" if parsed.chunks else "empty"
        kind = PurePosixPath(path).suffix[1:].lower()
        updated_at = _now()
        with _transaction(db, write=True):
            db.execute("""INSERT INTO documents
                (id,path,title,kind,status,signature,size_bytes,mtime_ns,page_count,error,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                title=excluded.title,status=excluded.status,signature=excluded.signature,
                size_bytes=excluded.size_bytes,mtime_ns=excluded.mtime_ns,page_count=excluded.page_count,
                error=excluded.error,updated_at=excluded.updated_at""",
                       (doc_id, path, parsed.title, kind, status, source.signature, source.size,
                        source.mtime_ns, parsed.page_count, error, updated_at))
            db.execute("DELETE FROM chunks WHERE document_id=?", (doc_id,))
            if status == "indexed":
                db.execute("""INSERT INTO nodes(id,label,type,document_id) VALUES(?,?,'document',?)
                    ON CONFLICT(id) DO UPDATE SET label=excluded.label""", (doc_id, parsed.title, doc_id))
            else:
                db.execute("DELETE FROM nodes WHERE document_id=?", (doc_id,))

            for n, chunk in enumerate(parsed.chunks):
                if stopped and stopped():
                    raise ScanCancelled
                chunk_id = _key("chk", doc_id, str(n), str(chunk.page), str(chunk.line_start), chunk.text)
                pk = db.execute("""INSERT INTO chunks(id,document_id,ordinal,text,line_start,line_end,page)
                                   VALUES(?,?,?,?,?,?,?)""", (chunk_id, doc_id, n, chunk.text,
                                                              chunk.line_start, chunk.line_end, chunk.page)).lastrowid
                weights = embedding(chunk.text)
                db.executemany("INSERT INTO chunk_vectors VALUES(?,?,?)",
                               ((pk, feature, weight) for feature, weight in weights.items()))
                labels = {_key("ent", canonical(label)): label for label in entity_labels(chunk.text, kind)}
                db.executemany("""INSERT INTO nodes(id,label,type) VALUES(?,?,'entity')
                    ON CONFLICT(id) DO UPDATE SET label=excluded.label WHERE excluded.label<label""", labels.items())
                evidence = [(pk, doc_id, key, "mentions") for key in labels]
                evidence += [(pk, a, b, "co_occurs") for a, b in combinations(sorted(labels), 2)]
                db.executemany("INSERT INTO edge_evidence(chunk_pk,source,target,type) VALUES(?,?,?,?)", evidence)
            self._finish_change(db, prune=old is not None)
            self._event(db, path, status, updated_at, error)
        return queries.document(db, doc_id), True

    def ingest(self, relative_path: str) -> dict:
        path = checked_path(relative_path)
        with self._writer, self._connection() as db:
            try:
                path = self._vault.spelling(path)
                doc, _ = self._index(db, path)
            except (UnsafePath, FileNotFoundError):
                self._remove(db, [path])
                raise
            return doc

    def scan(self, relative_folder: str = ".") -> dict:
        return self._scan(checked_path(relative_folder, folder=True), None)

    def scan_for_watcher(self, stop: threading.Event) -> dict:
        return self._scan(".", stop)

    def _scan(self, folder: str, stop: threading.Event | None) -> dict:
        result = {"path": folder, "indexed": 0, "empty": 0, "unchanged": 0, "removed": 0, "errors": []}
        if stop is None:
            self._writer.acquire()
        else:
            while not stop.is_set():
                if self._writer.acquire(timeout=0.1):
                    break
            else:
                return {**result, "cancelled": True}
        try:
            stopped = stop.is_set if stop is not None else None
            folder = self._vault.spelling(folder)
            result["path"] = folder
            with self._connection() as db:
                seen: set[str] = set()
                uncertain: list[str] = []
                for path, problem in self._vault.walk(folder, stopped):
                    if stop is not None and stop.is_set():
                        return {**result, "cancelled": True}
                    if problem:
                        result["errors"].append({"path": path, "message": problem})
                        uncertain.append(path)
                        continue
                    try:
                        doc, changed = self._index(db, path, stopped)
                    except (UnsafePath, FileNotFoundError):
                        # Disappeared/replaced after enumeration: absent from this scan.
                        continue
                    seen.add(path)
                    if not changed:
                        result["unchanged"] += 1
                    elif doc["status"] != "error":
                        result[doc["status"]] += 1
                    if doc["status"] == "error":
                        result["errors"].append({"path": path, "message": doc["error"]})
                if stop is not None and stop.is_set():
                    return {**result, "cancelled": True}
                # Literal prefix matching, including folders containing %, _ or quotes.
                prefix = "" if folder == "." else folder + "/"
                old = db.execute("SELECT path FROM documents WHERE substr(path,1,?)=? ORDER BY path",
                                 (len(prefix), prefix))
                stale = [path for (path,) in old if path not in seen and not any(
                    p == "." or path == p or path.startswith(p + "/") for p in uncertain)]
                result["removed"] = self._remove(db, stale, stopped)
            return result
        except ScanCancelled:
            return {**result, "cancelled": True}
        finally:
            self._writer.release()

    def status(self) -> dict:
        with self._connection(snapshot=True) as db:
            counts = dict(db.execute("""SELECT (SELECT count(*) FROM documents) AS documents,
                (SELECT count(*) FROM chunks) AS chunks,(SELECT count(*) FROM nodes) AS nodes,
                (SELECT count(*) FROM edges) AS edges,
                (SELECT count(*) FROM documents WHERE status='error') AS errors""").fetchone())
            activity = [dict(row) for row in db.execute("""SELECT path,status,timestamp,message FROM activity
                                                          ORDER BY seq DESC LIMIT 30""")]
            return {"counts": counts, "activity": activity}

    def documents(self, limit: int = 50, offset: int = 0) -> dict:
        limit = _number(limit, "limit", 1, 200)
        offset = _number(offset, "offset", 0, 2**63 - 1)
        with self._connection(snapshot=True) as db:
            total = db.execute("SELECT count(*) FROM documents").fetchone()[0]
            rows = db.execute(queries.DOCUMENTS + " ORDER BY d.path LIMIT ? OFFSET ?", (limit, offset))
            return {"documents": [dict(row) for row in rows], "total": total}

    def document(self, id: str, *, limit: int = 100, offset: int = 0, chunk: str | None = None) -> dict | None:
        if not isinstance(id, str):
            raise ValueError("Expected a document ID.")
        limit, offset = _number(limit, "limit", 1, 100), _number(offset, "offset", 0, 2**63 - 1)
        if chunk is not None and (not isinstance(chunk, str) or not 1 <= len(chunk) <= 256):
            raise ValueError("Expected a chunk ID of 1–256 characters.")
        with self._connection(snapshot=True) as db:
            return queries.document(db, id, detail=True, limit=limit, offset=offset, chunk=chunk)

    def graph(self, limit: int = 60) -> dict:
        limit = _number(limit, "limit", 1, 200)
        with self._connection(snapshot=True) as db:
            return queries.overview(db, self._graphs.topology(db), limit)

    def node(self, id: str, depth: int = 1, limit: int = 60) -> dict | None:
        if not isinstance(id, str):
            raise ValueError("Expected a node ID.")
        depth, limit = _number(depth, "depth", 1, 3), _number(limit, "limit", 1, 200)
        with self._connection(snapshot=True) as db:
            return queries.neighborhood(db, self._graphs.topology(db), id, depth, limit)

    def search(self, q: str, limit: int = 5) -> dict:
        if not isinstance(q, str) or not q.strip() or len(q) > 512:
            raise ValueError("Query must contain 1–512 characters.")
        limit = _number(limit, "limit", 1, 20)
        with self._connection(snapshot=True) as db:
            return queries.search(db, q.strip(), limit)
