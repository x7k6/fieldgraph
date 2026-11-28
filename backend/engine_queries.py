"""Read-side queries. Callers keep one SQLite snapshot through each response."""

from __future__ import annotations

import sqlite3
import threading
from collections import deque

import networkx as nx

from .engine_text import best_excerpt, embedding, tokens


DOCUMENTS = """SELECT d.id,d.path,d.title,d.kind,d.status,d.size_bytes,d.mtime_ns,d.page_count,
    d.error,d.updated_at,(SELECT count(*) FROM chunks WHERE document_id=d.id) AS chunk_count
    FROM documents d"""
CITATIONS = """SELECT c.document_id,d.path,c.id AS chunk_id,c.text,c.line_start,c.line_end,c.page
    FROM chunks c JOIN documents d ON d.id=c.document_id"""


def document(db: sqlite3.Connection, key: str, *, detail: bool = False, limit: int = 100,
             offset: int = 0, chunk: str | None = None) -> dict | None:
    row = db.execute(DOCUMENTS + " WHERE d.id=?", (key,)).fetchone()
    if row is None:
        return None
    result = dict(row)
    if detail:
        if chunk is not None:
            anchor = db.execute("SELECT ordinal FROM chunks WHERE id=? AND document_id=?",
                                (chunk, key)).fetchone()
            if anchor is not None:
                offset = (anchor[0] // limit) * limit
        result["citations"] = [dict(row) for row in db.execute(
            CITATIONS + " WHERE c.document_id=? ORDER BY c.ordinal LIMIT ? OFFSET ?", (key, limit, offset))]
        result.update(citations_offset=offset, citations_limit=limit,
                      citations_truncated=result["chunk_count"] > len(result["citations"]))
    return result


def search(db: sqlite3.Connection, q: str, limit: int) -> dict:
    empty = {"query": q, "answer": "No indexed evidence was found for this query.", "citations": []}
    words = list(dict.fromkeys(tokens(q)))[:48]
    vector = embedding(q)
    if not words and not vector:
        return empty
    # Lexical input consists only of our quoted tokenizer outputs. User FTS
    # operators/punctuation can neither change the query grammar nor cause errors.
    n_candidates = max(32, min(200, limit * 8))
    lexical: dict[int, float] = {}
    if words:
        match = " OR ".join(f'"{word}"' for word in words)
        lexical = {row[0]: -row[1] for row in db.execute("""
            SELECT c.pk,bm25(chunk_fts) AS relevance FROM chunk_fts
            JOIN chunks c ON c.pk=chunk_fts.rowid JOIN documents d ON d.id=c.document_id
            WHERE chunk_fts MATCH ? ORDER BY relevance,d.path,c.ordinal LIMIT ?
        """, (match, n_candidates))}
    semantic: dict[int, float] = {}
    if vector:
        # The stored rows are unit-length sparse vectors. This indexed join
        # computes cosine only for chunks sharing a word or concept coordinate.
        features = sorted(vector, key=lambda key: (-vector[key], key))[:96]
        marks = ",".join("(?,?)" for _ in features)
        args = [value for key in features for value in (key, vector[key])]
        semantic = dict(db.execute(f"""
            WITH q(feature,weight) AS (VALUES {marks})
            SELECT v.chunk_pk,sum(v.weight*q.weight) AS cosine FROM q
            JOIN chunk_vectors v ON v.feature=q.feature
            JOIN chunks c ON c.pk=v.chunk_pk JOIN documents d ON d.id=c.document_id
            GROUP BY v.chunk_pk ORDER BY cosine DESC,d.path,c.ordinal LIMIT ?
        """, (*args, n_candidates)))
    ids = sorted(lexical.keys() | semantic.keys())
    if not ids:
        return empty
    maximum = max(lexical.values(), default=1) or 1
    marks = ",".join("?" for _ in ids)
    candidates = []
    for row in db.execute("""SELECT c.pk,c.ordinal,c.document_id,d.path,c.id AS chunk_id,
                c.text,c.line_start,c.line_end,c.page FROM chunks c
                JOIN documents d ON d.id=c.document_id WHERE c.pk IN (""" + marks + ")", ids):
        citation = dict(row)
        pk, ordinal = citation.pop("pk"), citation.pop("ordinal")
        score = round(0.53 * lexical.get(pk, 0) / maximum + 0.47 * semantic.get(pk, 0), 9)
        citation["score"] = score
        candidates.append((-score, citation["path"], ordinal, citation))
    citations = [c for _, _, _, c in sorted(candidates, key=lambda item: item[:3])[:limit]]
    answer = "\n\n".join(f"{best_excerpt(c['text'], vector)} [{n}]" for n, c in enumerate(citations, 1))
    return {"query": q, "answer": answer, "citations": citations}


class GraphIndex:
    """An immutable NetworkX topology per committed DB revision; evidence stays in SQLite."""

    def __init__(self):
        self._lock = threading.Lock()
        self._revision = -1
        self._graph = nx.Graph()

    def topology(self, db: sqlite3.Connection) -> nx.Graph:
        revision = int(db.execute("SELECT value FROM metadata WHERE key='revision'").fetchone()[0])
        with self._lock:
            if revision == self._revision:
                return self._graph
            graph = nx.Graph()
            for row in db.execute("""SELECT n.id,n.label,n.type,d.path FROM nodes n
                    LEFT JOIN documents d ON n.document_id=d.id ORDER BY n.label,n.id"""):
                graph.add_node(row[0], **dict(row))
            # Adjacency insertion order makes bounded BFS deterministic; visit
            # source documents/mentions before speculative co-occurrences.
            for row in db.execute("""SELECT source,target,type,weight FROM edges
                    ORDER BY CASE type WHEN 'mentions' THEN 0 ELSE 1 END,weight DESC,source,target"""):
                graph.add_edge(row[0], row[1], **dict(row))
            nx.freeze(graph)
            if revision > self._revision:
                self._graph, self._revision = graph, revision
            return graph


def _evidence(db, edge):
    return db.execute(CITATIONS + """ JOIN edge_evidence e ON e.chunk_pk=c.pk
        WHERE e.source=? AND e.target=? AND e.type=? ORDER BY d.path,c.ordinal LIMIT 1""",
                      (edge["source"], edge["target"], edge["type"])).fetchone()


def _graph_response(db, graph, selected, tree, limit):
    # Keep discovery edges before filling spare capacity, so a traversal node
    # is never disconnected merely because the induced graph was very dense.
    unique = {}

    def put(edge):
        key = (edge["source"], edge["target"], edge["type"])
        if key not in unique and len(unique) < limit:
            unique[key] = dict(edge)

    for source, target in tree:
        put(graph.edges[source, target])
    if len(unique) < limit:
        induced = graph.subgraph(selected)
        for _, _, edge in sorted(induced.edges(data=True), key=lambda row: (
                row[2]["type"] != "mentions", -row[2]["weight"], row[2]["source"], row[2]["target"])):
            put(edge)
            if len(unique) == limit:
                break
    citations = {}
    for edge in unique.values():
        row = _evidence(db, edge)
        if row is not None:
            edge.update(document_id=row["document_id"], chunk_id=row["chunk_id"])
            citations.setdefault(row["chunk_id"], dict(row))
    return ({"nodes": [dict(graph.nodes[key]) for key in selected], "edges": list(unique.values())},
            list(citations.values()))


def overview(db: sqlite3.Connection, graph: nx.Graph, limit: int) -> dict:
    docs = sorted((key for key in graph if graph.nodes[key]["type"] == "document"),
                  key=lambda key: (-graph.degree(key), graph.nodes[key]["path"]))
    # Seed several source documents and round-robin their neighborhoods. A
    # ubiquitous entity should not consume the entire overview on its own.
    seeds = docs[:max(1, min(8, limit // 5))]
    selected = dict.fromkeys(seeds)
    tree = []
    walks = deque(iter(nx.bfs_edges(graph, seed)) for seed in seeds)
    remaining = iter(docs)
    while len(selected) < limit:
        if not walks:
            seed = next((key for key in remaining if key not in selected), None)
            if seed is None:
                break
            selected[seed] = None
            walks.append(iter(nx.bfs_edges(graph, seed)))
            continue
        walk = walks.popleft()
        for parent, child in walk:
            if child not in selected:
                tree.append((parent, child))
                selected[child] = None
                walks.append(walk)
                break
    result, _ = _graph_response(db, graph, selected, tree, limit)
    result.update(total_nodes=graph.number_of_nodes(), total_edges=graph.number_of_edges())
    return result


def neighborhood(db: sqlite3.Connection, graph: nx.Graph, key: str, depth: int, limit: int) -> dict | None:
    if key not in graph:
        return None
    selected = [key]
    tree = []
    if limit > 1:
        for source, target in nx.bfs_edges(graph, key, depth_limit=depth):
            tree.append((source, target))
            selected.append(target)
            if len(selected) >= limit:
                break
    result, citations = _graph_response(db, graph, selected, tree, limit)
    # Even a one-node response (or an isolated plain-text document) has source
    # evidence. For entity focus, direct mentions take precedence over distant edges.
    sample_limit = min(limit, 24)
    if graph.nodes[key]["type"] == "document":
        direct = db.execute(CITATIONS + " WHERE c.document_id=? ORDER BY c.ordinal LIMIT ?", (key, sample_limit))
    else:
        direct = db.execute(CITATIONS + """ JOIN edge_evidence e ON e.chunk_pk=c.pk
            WHERE e.target=? AND e.type='mentions' ORDER BY d.path,c.ordinal LIMIT ?""", (key, sample_limit))
    all_citations = {}
    for row in [*citations, *direct]:
        all_citations.setdefault(row["chunk_id"], dict(row))
    citations = list(all_citations.values())[:sample_limit]
    doc_ids = dict.fromkeys(c["document_id"] for c in citations)
    doc_ids.update((node, None) for node in selected if graph.nodes[node]["type"] == "document")
    result.update(node=dict(graph.nodes[key]), citations=citations,
                  documents=[document(db, item) for item in list(doc_ids)[:limit]])
    return result
