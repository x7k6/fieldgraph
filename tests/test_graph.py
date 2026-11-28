from collections import defaultdict, deque

from .qa_support import all_documents, assert_graph, assert_grounded


def distances(edges, origin):
    adjacent = defaultdict(set)
    for edge in edges:
        a, b = edge["source"], edge["target"]
        adjacent[a].add(b)
        adjacent[b].add(a)
    queue = deque([origin])
    result = {origin: 0}
    while queue:
        current = queue.popleft()
        for other in adjacent[current] - result.keys():
            result[other] = result[current] + 1
            queue.append(other)
    return result


def test_traversal_agrees_with_shortest_distances_and_has_real_evidence(engine, workspace):
    # An overlapping station chain plus an unrelated archive. A global
    # top-N list, a one-hop-only implementation or an accidental cross join
    # cannot satisfy the independent distance oracle for all three depths.
    sources = {
        "lower.md": "# Lower transect\n[[Juniper Basin]] drains into [[Alder Creek]].\n",
        "divide.md": "# Divide channel\n[[Alder Creek]] emerges below [[Slate Pass]].\n",
        "summit.md": "# Summit pools\n[[Slate Pass]] lies near [[Tarn Lake]].\n",
        "sky.md": "# Zenith observations\n[[Cobalt Dome]] observed [[Vega]].\n",
    }
    for path, text in sources.items():
        workspace.write(path, text)
    engine.scan()
    docs = all_documents(engine)
    graph = engine.graph(limit=60)
    ids = assert_graph(graph, 60)
    assert len(ids) == engine.status()["counts"]["nodes"]
    assert {n["type"] for n in graph["nodes"]} == {"document", "entity"}

    centers = [n["id"] for n in graph["nodes"] if n["type"] == "entity" and
               n["label"].casefold() == "alder creek"]
    assert len(centers) == 1, "two source mentions should resolve to one named entity"
    evidence = engine.node(centers[0], depth=1, limit=60)
    assert_graph(evidence, 60, root=centers[0])
    assert {"lower.md", "divide.md"} <= {d["path"] for d in evidence["documents"]}
    assert {"lower.md", "divide.md"} <= {c["path"] for c in evidence["citations"] if "Alder Creek" in c["text"]}
    for citation in evidence["citations"]:
        assert_grounded(citation, sources, docs)

    # Pick a real endpoint, so the test does not rely on implementation IDs,
    # entity pick order, direction of a stored mention, or graph layout.
    paths = [(n["id"], distances(graph["edges"], n["id"])) for n in graph["nodes"] if n["type"] == "document"]
    root, distance = max(paths, key=lambda pair: max(pair[1].values()))
    assert max(distance.values()) >= 3 and len(distance) < len(ids)
    for depth in (1, 2, 3):
        result = engine.node(root, depth=depth, limit=60)
        reached = assert_graph(result, 60, root=root)
        assert reached == {node for node, d in distance.items() if d <= depth}
        assert set(distances(result["edges"], root)) == reached
    for cap in (1, 2, 4):
        assert_graph(engine.graph(limit=cap), cap)
        limited = engine.node(root, depth=3, limit=cap)
        bounded = assert_graph(limited, cap, root=root)
        assert all(distance[n] <= 3 for n in bounded)


def test_shared_entity_keeps_surviving_sources_after_deletion(engine, workspace):
    a = workspace.write("bank.md", "# Bank survey\n[[Harrier Fen]] caught 14 litres in the first collector.\n")
    workspace.write("well.md", "# Well survey\n[[Harrier Fen]] reached 18 metres on the second tape.\n")
    engine.scan()
    entity = next(n for n in engine.graph(60)["nodes"] if n["label"].casefold() == "harrier fen")
    initial = engine.node(entity["id"], 1, 60)
    assert {d["path"] for d in initial["documents"]} == {"bank.md", "well.md"}
    a.unlink()
    assert engine.scan()["removed"] == 1
    after = engine.node(entity["id"], 1, 60)
    assert_graph(after, 60, root=entity["id"])
    assert {d["path"] for d in after["documents"]} == {"well.md"}
    assert {c["path"] for c in after["citations"]} == {"well.md"}
    assert any("18 metres" in c["text"] for c in after["citations"])
    assert engine.search("collector", 3)["citations"] == []
