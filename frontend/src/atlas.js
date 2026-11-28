import { api } from './api.js';
import { el, icon, asList, nodeType, plural, fmt, announce } from './dom.js';
import { pageHeader, metrics, loading, button, stateBox, errorBox, documentRow, citationCard } from './ui.js';
import { createForceMap } from './force-map.js';

const cleanGraph = (data) => {
  const map = new Map(asList(data.nodes).filter((d) => typeof d?.id === 'string' && d.id && typeof d.label === 'string').map((d) => [d.id, d]));
  return { nodes: [...map.values()], edges: asList(data.edges).filter((e) => map.has(e?.source) && map.has(e.target)) };
};

export function atlasView(ctx) {
  const { main } = ctx;
  const totals = metrics([['documents', 'Documents', 'files', 'sage'], ['nodes', 'Graph nodes', 'nodes', 'gold'], ['edges', 'Connections', 'link', 'lilac']]);
  const mapHolder = el('div', { class: 'map-holder', 'data-testid': 'graph-canvas' }, loading('Drawing network…'));
  const nodeList = el('div', { class: 'node-list', hidden: true, 'data-testid': 'node-list' });
  const spy = el('div', { class: 'inspector-body', 'data-testid': 'node-inspector', 'aria-label': 'Selected node details', tabindex: '-1' });
  const count = el('span', { class: 'map-count' }, 'Loading…');
  const context = el('div', { class: 'map-context', hidden: true });
  const panel = el('section', { class: 'panel network-panel', 'aria-labelledby': 'network-heading' });
  const mapButton = button('Map', 'graph', () => setMode('map'), 'mode', { 'aria-pressed': 'true', 'data-testid': 'map-view' });
  const listButton = button('List', 'list', () => setMode('list'), 'mode', { 'aria-pressed': 'false', 'data-testid': 'list-view' });
  const inspectorJump = el('button', { type: 'button', class: 'inspector-jump text-link', onclick: () => { spy.focus(); spy.scrollIntoView({ block: 'center' }); } }, 'Inspect selection', icon('chevron-right', 14));
  panel.append(el('div', { class: 'panel-head' }, el('div', { class: 'panel-title' }, icon('graph', 19), el('h2', { id: 'network-heading' }, 'Network map')), el('div', { class: 'modes', role: 'group', 'aria-label': 'Network display' }, mapButton, listButton)),
    context, mapHolder, nodeList,
    el('div', { class: 'map-foot' }, el('div', { class: 'legend', 'aria-label': 'Legend' }, el('span', {}, el('b', { class: 'swatch entity' }), 'Entity'), el('span', {}, el('b', { class: 'swatch document' }), 'Document'), el('span', {}, el('b', { class: 'swatch edge' }), 'Link')), count),
    inspectorJump);
  const inspector = el('section', { class: 'panel inspector-panel', 'aria-labelledby': 'inspector-heading' }, el('div', { class: 'panel-head' }, el('div', { class: 'panel-title' }, icon('inspector', 18), el('h2', { id: 'inspector-heading' }, 'Node inspector'))), spy);
  const quickInput = el('input', { type: 'search', name: 'q', id: 'quick-search', maxlength: 512, placeholder: 'Ask a question about your documents…', autocomplete: 'off', 'aria-label': 'Question for the vault' });
  const quick = el('form', { class: 'quick-search', role: 'search', 'aria-label': 'Search the vault', onsubmit: (e) => { e.preventDefault(); ctx.search(quickInput.value); } }, el('div', { class: 'quick-label' }, icon('search', 20), el('label', { for: 'quick-search' }, 'Search the vault')), quickInput,
    el('button', { type: 'submit', class: 'text-link' }, 'Search', icon('arrow-right', 15)));
  main.replaceChildren(pageHeader('01 / Atlas', 'Knowledge graph', 'Explore the entities, documents, and evidence in your local vault.', ctx), totals.node,
    el('div', { class: 'atlas-grid' }, panel, inspector), el('div', { class: 'map-tip' }, icon('compass', 15), el('span', {}, 'Select a node to inspect its sources. Drag to pan, scroll or pinch to zoom.')), quick);
  totals.update(ctx.status()?.counts);

  let map, selectedId = history.state?.fieldgraphNode, detailController, graphController, overview, current, currentDetail, focusId;
  let mode = 'map', depth = 1, fetching = false;
  function setMode(next) {
    mode = next; const list = next === 'list';
    mapButton.setAttribute('aria-pressed', String(!list)); listButton.setAttribute('aria-pressed', String(list));
    mapHolder.hidden = list; nodeList.hidden = !list;
  }
  function syncChoices() {
    for (const b of nodeList.querySelectorAll('[data-node]')) b.setAttribute('aria-pressed', String(b.dataset.node === selectedId));
  }
  function makeList(graph) {
    const input = el('input', { type: 'search', 'aria-label': 'Filter visible nodes', placeholder: 'Filter visible nodes…' });
    const rows = el('div', { class: 'node-rows' });
    const ordered = [...graph.nodes].sort((a, b) => a.label.localeCompare(b.label));
    function filter() {
      const matches = ordered.filter((d) => d.label.toLocaleLowerCase().includes(input.value.trim().toLocaleLowerCase()));
      rows.replaceChildren(...matches.map((d) => el('button', { type: 'button', class: 'node-choice', 'data-node': d.id, 'aria-pressed': String(d.id === selectedId), onclick: () => select(d.id) },
        el('i', { class: `swatch ${d.type === 'document' ? 'document' : 'entity'}` }), el('span', {}, d.label), el('small', {}, nodeType(d)))));
      if (!matches.length) rows.append(el('p', { class: 'inline-note' }, 'No visible nodes match this filter.'));
    }
    input.addEventListener('input', filter); filter();
    nodeList.replaceChildren(el('div', { class: 'node-filter' }, icon('search', 16), input), rows);
  }
  function paint(graph, preferred) {
    map?.destroy(); map = null; current = graph;
    if (!graph.nodes.length) {
      const empty = () => stateBox('nodes', 'No network yet', 'Scan a folder or upload a document to build the first connections.', button('Scan folder', 'folder-scan', () => ctx.ingest.open('scan')));
      mapHolder.replaceChildren(empty()); nodeList.replaceChildren(empty());
      spy.replaceChildren(stateBox('inspector', 'No node selected', 'Connected documents and evidence appear here when you select a node.'));
      count.textContent = '0 visible nodes'; selectedId = null; return;
    }
    makeList(graph);
    map = createForceMap(mapHolder, graph, select);
    count.textContent = `${fmt(graph.nodes.length)} visible nodes`;
    select(graph.nodes.some((d) => d.id === preferred) ? preferred : map.initialId, true);
  }
  function updateContext() {
    context.hidden = !focusId;
    if (focusId) context.replaceChildren(el('span', {}, icon('inspector', 14), `Neighborhood: ${current?.nodes.find((d) => d.id === focusId)?.label || 'Selected node'}`),
      el('button', { type: 'button', class: 'text-link', onclick: () => { focusId = null; updateContext(); paint(overview, selectedId); } }, 'Overview', icon('arrow-right', 13)));
  }
  async function select(id, force = false) {
    if (!force && selectedId === id && currentDetail) return;
    const d = current?.nodes.find((n) => n.id === id); if (!d) return;
    detailController?.abort(); const req = new AbortController(); detailController = req;
    selectedId = id; currentDetail = null; map?.setSelected(id); syncChoices();
    if (history.state?.fieldgraphNode !== id) history.replaceState({ ...history.state, fieldgraphNode: id }, '');
    const sources = el('div', { class: 'inspector-sources' }, loading('Finding sources…'));
    const description = el('p', { class: 'node-stats' }, 'Retrieving neighborhood…');
    spy.scrollTop = 0;
    spy.replaceChildren(el('div', { class: 'selection-head' }, el('div', { class: 'selection-kind' }, el('i', { class: `swatch ${d.type === 'document' ? 'document' : 'entity'}` }), nodeType(d)), el('h3', { 'data-testid': 'selected-node' }, d.label), description), sources);
    try {
      const data = await api.node(id, req.signal, depth); if (req.signal.aborted) return;
      currentDetail = data;
      const documents = asList(data.documents), citations = asList(data.citations);
      description.textContent = `${plural(asList(data.edges).length, 'link')} within ${plural(depth, 'hop')}`;
      const subhead = (name, n) => el('h4', { class: 'section-caption' }, name, el('span', { class: 'num-chip' }, fmt(n)));
      const extra = (items, renderer, label) => el('details', { class: 'more-items' }, el('summary', {}, `Show ${plural(items.length, label)} more`), items.map(renderer));
      const docsSection = el('section', { class: 'source-section' }, subhead('Connected documents', documents.length), documents.length ? documents.slice(0, 3).map(documentRow) : el('p', { class: 'inline-note' }, 'No linked documents in this neighborhood.'), documents.length > 3 && extra(documents.slice(3), documentRow, 'document'));
      const evidence = el('section', { class: 'source-section' }, subhead('Evidence', citations.length), citations.length ? citationCard(citations[0], 0, true) : el('p', { class: 'inline-note' }, 'No source passages for this node.'), citations.length > 1 && extra(citations.slice(1), (c, i) => citationCard(c, i + 1, true), 'passage'));
      const choice = el('select', { 'aria-label': 'Neighborhood depth', onchange: (e) => { depth = Number(e.target.value); select(id, true); } }, [1, 2, 3].map((n) => el('option', { value: n, selected: n === depth }, plural(n, 'hop'))));
      const tools = el('div', { class: 'focus-tools' }, choice, button('Focus map', 'inspector', () => {
        const small = cleanGraph(data); if (!small.nodes.length) return;
        focusId = id; paint(small, id); updateContext(); setMode('map');
      }, 'secondary small', { title: 'Show this neighborhood on the map', disabled: !asList(data.nodes).length }));
      sources.replaceChildren(docsSection, evidence, tools);
      if (!force) announce(`Selected ${d.label}: ${plural(documents.length, 'linked document')}, ${plural(citations.length, 'source passage')}.`);
    } catch (error) {
      if (!req.signal.aborted) { description.textContent = 'Sources unavailable'; sources.replaceChildren(errorBox('Cannot inspect node', error, () => select(id, true))); }
    }
  }
  async function load() {
    graphController?.abort(); const req = new AbortController(); graphController = req; fetching = true;
    try {
      const next = cleanGraph(await api.graph(req.signal)); if (req.signal.aborted) return;
      overview = next;
      if (focusId && next.nodes.length && current) {
        // A refresh can remove nodes/documents; rebuild the bounded overview.
        focusId = null; updateContext();
      }
      detailController?.abort(); paint(next, selectedId);
    } catch (error) {
      if (req.signal.aborted) return;
      map?.destroy(); map = null; detailController?.abort();
      mapHolder.replaceChildren(errorBox('Cannot load network', error, load)); nodeList.replaceChildren(errorBox('Cannot load network', error, load));
      spy.replaceChildren(stateBox('inspector', 'No selection available', 'Reconnect to the local index to inspect a node.')); count.textContent = 'Network unavailable';
    } finally { if (!req.signal.aborted) fetching = false; }
  }
  load();
  return { onStatus: (status) => totals.update(status?.counts), refresh: () => { if (!fetching) load(); }, destroy: () => { graphController?.abort(); detailController?.abort(); map?.destroy(); } };
}
