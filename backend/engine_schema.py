"""SQLite v1. Materialized edge weights count distinct, currently live chunks."""

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS documents(
    id TEXT PRIMARY KEY, path TEXT NOT NULL UNIQUE, title TEXT NOT NULL, kind TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('indexed','empty','error')), signature TEXT NOT NULL,
    size_bytes INTEGER, mtime_ns INTEGER, page_count INTEGER, error TEXT, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chunks(
    pk INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, document_id TEXT NOT NULL
      REFERENCES documents(id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL, text TEXT NOT NULL, line_start INTEGER NOT NULL CHECK(line_start>=1),
    line_end INTEGER NOT NULL CHECK(line_end>=line_start), page INTEGER CHECK(page>=1),
    UNIQUE(document_id,ordinal)
);
CREATE VIRTUAL TABLE IF NOT EXISTS chunk_fts USING fts5(
    text, content='chunks', content_rowid='pk', tokenize='porter unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
    INSERT INTO chunk_fts(rowid,text) VALUES(NEW.pk,NEW.text);
END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
    INSERT INTO chunk_fts(chunk_fts,rowid,text) VALUES('delete',OLD.pk,OLD.text);
END;
CREATE TABLE IF NOT EXISTS chunk_vectors(
    chunk_pk INTEGER NOT NULL REFERENCES chunks(pk) ON DELETE CASCADE,
    feature TEXT NOT NULL, weight REAL NOT NULL CHECK(weight>0),
    PRIMARY KEY(chunk_pk,feature)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS vectors_feature ON chunk_vectors(feature,chunk_pk,weight);
CREATE TABLE IF NOT EXISTS nodes(
    id TEXT PRIMARY KEY, label TEXT NOT NULL, type TEXT NOT NULL CHECK(type IN ('document','entity')),
    document_id TEXT UNIQUE REFERENCES documents(id) ON DELETE CASCADE,
    CHECK((type='document' AND document_id IS NOT NULL AND id=document_id)
       OR (type='entity' AND document_id IS NULL))
);
CREATE VIEW IF NOT EXISTS entities AS SELECT id,label FROM nodes WHERE type='entity';
CREATE TABLE IF NOT EXISTS edges(
    source TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    target TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    type TEXT NOT NULL CHECK(type IN ('mentions','co_occurs')), weight INTEGER NOT NULL CHECK(weight>0),
    PRIMARY KEY(source,target,type), CHECK(source<>target)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS edges_target ON edges(target,type,source);
CREATE TABLE IF NOT EXISTS edge_evidence(
    chunk_pk INTEGER NOT NULL REFERENCES chunks(pk) ON DELETE CASCADE,
    source TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    target TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    type TEXT NOT NULL CHECK(type IN ('mentions','co_occurs')),
    PRIMARY KEY(chunk_pk,source,target,type), CHECK(source<>target)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS evidence_edge ON edge_evidence(source,target,type,chunk_pk);
CREATE INDEX IF NOT EXISTS evidence_target ON edge_evidence(target,chunk_pk);
CREATE TRIGGER IF NOT EXISTS evidence_ai AFTER INSERT ON edge_evidence BEGIN
    INSERT INTO edges(source,target,type,weight) VALUES(NEW.source,NEW.target,NEW.type,1)
    ON CONFLICT(source,target,type) DO UPDATE SET weight=weight+1;
END;
CREATE TRIGGER IF NOT EXISTS evidence_ad AFTER DELETE ON edge_evidence BEGIN
    DELETE FROM edges WHERE source=OLD.source AND target=OLD.target AND type=OLD.type AND weight=1;
    UPDATE edges SET weight=weight-1 WHERE source=OLD.source AND target=OLD.target AND type=OLD.type;
END;
CREATE TABLE IF NOT EXISTS activity(
    seq INTEGER PRIMARY KEY, path TEXT NOT NULL, status TEXT NOT NULL, timestamp TEXT NOT NULL,
    message TEXT
);
"""
