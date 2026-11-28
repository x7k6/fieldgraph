import { forceSimulation, forceLink, forceManyBody, forceCollide, forceX, forceY } from 'd3-force';
import { el, svg, nodeType } from './dom.js';
import { iconButton } from './ui.js';

const clamp = (v, lo, hi) => Math.max(lo, Math.min(v, hi));
const initialAngle = Math.PI * (3 - Math.sqrt(5));
const overlaps = (a, b) => a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;

// D3 works on private copies: forceLink mutates its endpoints. The inspector and
// API cache keep their original string IDs. Coordinates are never persisted.
export function createForceMap(holder, graph, onSelect) {
  const nodes = graph.nodes.map((d) => ({ ...d, neighbors: new Set(), degree: 0 }));
  const byId = new Map(nodes.map((d) => [d.id, d]));
  const edges = graph.edges.filter((e) => byId.has(e.source) && byId.has(e.target)).map((e) => ({ ...e }));
  for (const { source, target } of edges) {
    byId.get(source).neighbors.add(target); byId.get(target).neighbors.add(source);
    byId.get(source).degree++; byId.get(target).degree++;
  }
  const ranked = [...nodes].sort((a, b) => b.degree - a.degree || a.label.localeCompare(b.label));
  const initial = ranked.find((d) => d.type === 'entity') || ranked[0];
  let activeId = initial.id, focusedId = activeId, hoveredId = null;
  let w = holder.clientWidth || 700, h = holder.clientHeight || 420;
  let k = 1, fitted = 1, cx = 0, cy = 0;
  const unit = clamp(Math.sqrt((w * h) / (nodes.length + 2)) * 0.88, 48, 125);
  const documents = nodes.filter((d) => d.type === 'document');
  const anchors = new Map(documents.map((d, i) => {
    const a = -0.75 * Math.PI + i * 2 * Math.PI / documents.length;
    return [d.id, { x: documents.length > 1 ? Math.cos(a) * w * 0.35 : 0, y: documents.length > 1 ? Math.sin(a) * h * 0.29 : 0 }];
  }));
  nodes.forEach((d, i) => {
    const linked = [...d.neighbors].filter((id) => anchors.has(id)).map((id) => anchors.get(id));
    const ax = Math.cos(i * initialAngle), ay = Math.sin(i * initialAngle);
    const center = anchors.get(d.id) || (linked.length ? { x: linked.reduce((s, p) => s + p.x, 0) / linked.length, y: linked.reduce((s, p) => s + p.y, 0) / linked.length } : { x: ax * w * 0.24, y: ay * h * 0.23 });
    d.ax = center.x; d.ay = center.y;
    d.x = d.ax + ax * unit * 0.65; d.y = d.ay + ay * unit * 0.65;
    d.radius = (d.type === 'document' ? 6 : 4.3) + Math.min(5.5, Math.sqrt(d.degree) * 1.2);
  });

  const simulation = forceSimulation(nodes)
    .force('links', forceLink(edges).id((d) => d.id).distance(unit * 1.05).strength(0.23))
    .force('charge', forceManyBody().strength(-unit * 4.8))
    .force('collide', forceCollide().radius((d) => 15 + d.radius).iterations(2))
    .force('x', forceX((d) => d.ax).strength((d) => d.type === 'document' ? 0.15 : 0.055))
    .force('y', forceY((d) => d.ay).strength((d) => (d.type === 'document' ? 0.15 : 0.07) * clamp(w / h, 1, 2.3)))
    .stop();
  simulation.tick(170);

  const surface = svg('svg', { class: 'map-svg', role: 'group', 'aria-label': 'Interactive knowledge graph. Arrow keys move between nodes; Enter selects a node.', 'data-testid': 'graph-svg' });
  const lines = svg('g', { class: 'map-edges', 'aria-hidden': 'true' });
  const marks = svg('g', { class: 'map-nodes' });
  surface.append(lines, marks);
  const measure = document.createElement('canvas').getContext('2d');
  if (measure) measure.font = '500 11.5px system-ui';
  for (const edge of edges) {
    edge.line = svg('line', { class: 'graph-edge' });
    lines.append(edge.line);
  }
  for (const d of nodes) {
    const group = svg('g', { class: `graph-node ${d.type === 'document' ? 'doc-node' : 'entity-node'}`, role: 'button', tabindex: -1, 'aria-label': `${nodeType(d)}: ${d.label}`, 'data-testid': 'graph-node' });
    const title = svg('title'); title.textContent = `${d.label} · ${nodeType(d)}`;
    const hit = svg('circle', { r: 14, fill: 'transparent' });
    const ring = svg('circle', { class: 'node-ring', r: d.radius + 5 });
    const shape = d.type === 'document' ? svg('rect', { class: 'node-shape', x: -d.radius, y: -d.radius, width: d.radius * 2, height: d.radius * 2, rx: 2.8 }) : svg('circle', { class: 'node-shape', r: d.radius });
    const core = d.type === 'document' ? svg('path', { d: 'M-3.4 -2h6.8 M-3.4 1.8h4.4', class: 'node-core', fill: 'none' }) : svg('circle', { r: 1.55, class: 'node-core' });
    const label = svg('text', { class: 'node-label', 'aria-hidden': true });
    const labelHit = svg('rect', { class: 'label-hit', rx: 3, fill: 'transparent', 'aria-hidden': true });
    const leader = svg('line', { class: 'label-leader', 'aria-hidden': true });
    const chars = Array.from(d.label);
    label.textContent = chars.length > 22 ? `${chars.slice(0, 21).join('').trimEnd()}…` : d.label;
    d.labelWidth = (measure?.measureText(label.textContent).width ?? Array.from(label.textContent).length * 6.4) + 6;
    group.append(title, leader, hit, ring, shape, core, labelHit, label);
    group.addEventListener('keydown', (event) => onKey(event, d));
    group.addEventListener('focus', () => { focusedId = d.id; paint(); });
    group.addEventListener('pointerenter', (e) => { if (e.pointerType === 'mouse') { hoveredId = d.id; paint(); } });
    group.addEventListener('pointerleave', () => { if (hoveredId === d.id) { hoveredId = null; paint(); } });
    group.addEventListener('click', (e) => { if (e.detail === 0) onSelect(d.id); });
    group.dataset.node = d.id;
    marks.append(group); d.group = group; d.labelEl = label; d.labelHit = labelHit; d.leader = leader;
  }

  const zoomValue = el('span', { class: 'zoom-value', 'aria-label': 'Zoom level', 'data-testid': 'zoom-level' });
  const minus = iconButton('Zoom out', 'minus', () => zoom(1 / 1.25), { 'data-testid': 'zoom-out' });
  const plus = iconButton('Zoom in', 'plus', () => zoom(1.25), { 'data-testid': 'zoom-in' });
  const controls = el('div', { class: 'map-controls', role: 'group', 'aria-label': 'Map controls' }, minus, zoomValue, plus, el('span', { class: 'control-rule' }), iconButton('Fit graph to view', 'fit', fit, { 'data-testid': 'zoom-fit' }));
  const plate = el('span', { class: 'plate-label', 'aria-hidden': true }, el('span', { class: 'plate-rule' }), 'FIG. 01', el('span', { class: 'plate-slash' }, '/'), 'NETWORK');
  const cross = el('span', { class: 'map-cross', 'aria-hidden': true }, '+');
  holder.replaceChildren(surface, plate, cross, controls);

  function fit() {
    const xs = nodes.map((d) => d.x), ys = nodes.map((d) => d.y);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    cx = (x0 + x1) / 2; cy = (y0 + y1) / 2;
    fitted = Math.min((w - Math.min(w * 0.24, 128)) / Math.max(x1 - x0, 1), (h - 112) / Math.max(y1 - y0, 1), 2);
    k = fitted; paint();
  }

  function zoom(factor, px = w / 2, py = h / 2) {
    const before = k;
    k = clamp(k * factor, fitted * 0.35, fitted * 5);
    cx += (px - w / 2) * (1 / before - 1 / k);
    cy += (py - h / 2) * (1 / before - 1 / k);
    paint();
  }

  function paint() {
    const active = byId.get(activeId);
    for (const d of nodes) {
      d.px = (d.x - cx) * k + w / 2; d.py = (d.y - cy) * k + h / 2;
      d.group.setAttribute('transform', `translate(${d.px.toFixed(2)},${d.py.toFixed(2)})`);
      d.group.classList.toggle('is-selected', d.id === activeId);
      d.group.classList.toggle('is-neighbor', !!active?.neighbors.has(d.id));
      d.group.setAttribute('aria-pressed', String(d.id === activeId));
      d.group.setAttribute('tabindex', d.id === focusedId ? '0' : '-1');
    }
    for (const { source, target, line } of edges) {
      line.setAttribute('x1', source.px); line.setAttribute('y1', source.py);
      line.setAttribute('x2', target.px); line.setAttribute('y2', target.py);
      line.classList.toggle('is-connected', source.id === activeId || target.id === activeId);
    }
    // Place labels in screen space, prioritizing the active node. Zooming in
    // reveals denser labels without shrinking text below a readable size.
    const occupied = [{ x: 0, y: 0, w: 156, h: 33 }, { x: 0, y: h - 49, w: 167, h: 49 }, ...nodes.map((d) => ({ x: d.px - d.radius - 1, y: d.py - d.radius - 1, w: d.radius * 2 + 2, h: d.radius * 2 + 2 }))];
    const priority = (d) => (d.id === hoveredId ? 2000 : 0) + (d.id === activeId ? 1000 : 0) + (d.id === focusedId ? 500 : 0) + (d.type === 'document' ? 60 : 0) + (active?.neighbors.has(d.id) ? 18 : 0) + d.degree;
    for (const d of [...ranked].sort((a, b) => priority(b) - priority(a))) {
      const lw = d.labelWidth, gap = d.radius + (d.id === activeId ? 9 : 5);
      const options = [[gap, -7.5], [-lw - gap, -7.5], [-lw / 2, gap], [-lw / 2, -gap - 15]];
      const important = d.id === activeId || d.id === hoveredId || d.id === focusedId;
      if (important) {
        for (const dist of [gap, gap + 13, gap + 28, gap + 45]) options.push([gap, -dist - 15], [-gap - lw, -dist - 15], [gap, dist], [-gap - lw, dist], [-lw / 2, -dist - 15], [-lw / 2, dist]);
      }
      let chosen;
      for (const [dx, dy] of options) {
        const r = { x: d.px + dx, y: d.py + dy, w: lw, h: 15 };
        if (r.x < 5 || r.x + lw > w - 5 || r.y < 5 || r.y + 15 > h - 5 || occupied.some((pos) => overlaps(pos, r))) continue;
        chosen = [dx, dy]; occupied.push(r); break;
      }
      d.labelEl.style.display = chosen ? '' : 'none';
      d.labelHit.style.display = chosen ? '' : 'none';
      d.leader.style.display = 'none';
      if (chosen) {
        if (important && (chosen[1] < -gap - 10 || chosen[1] >= gap)) {
          d.leader.setAttribute('x2', clamp(0, chosen[0], chosen[0] + lw)); d.leader.setAttribute('y2', chosen[1] < 0 ? chosen[1] + 15 : chosen[1]); d.leader.style.display = '';
        }
        d.labelHit.setAttribute('x', chosen[0]); d.labelHit.setAttribute('y', chosen[1]);
        d.labelHit.setAttribute('width', lw); d.labelHit.setAttribute('height', 15);
        d.labelEl.setAttribute('x', chosen[0] + 2); d.labelEl.setAttribute('y', chosen[1] + 11.5);
      }
    }
    zoomValue.textContent = `${Math.round(100 * k / fitted)}%`;
    minus.disabled = k <= fitted * 0.35; plus.disabled = k >= fitted * 5;
  }

  function onKey(e, d) {
    if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); onSelect(d.id); return; }
    const forward = e.key === 'ArrowRight' || e.key === 'ArrowDown';
    if (forward || ['ArrowLeft', 'ArrowUp', 'Home', 'End'].includes(e.key)) {
      e.preventDefault();
      const idx = e.key === 'Home' ? 0 : e.key === 'End' ? nodes.length - 1 : (nodes.indexOf(d) + nodes.length + (forward ? 1 : -1)) % nodes.length;
      const next = nodes[idx];
      if (next.px < 20 || next.px > w - 20 || next.py < 20 || next.py > h - 20) { cx = next.x; cy = next.y; }
      next.group.focus({ preventScroll: true }); paint();
    }
    if (['+', '=', '-', '0'].includes(e.key)) { e.preventDefault(); e.key === '0' ? fit() : zoom(e.key === '-' ? 0.8 : 1.25); }
  }

  surface.addEventListener('wheel', (e) => {
    e.preventDefault(); const b = surface.getBoundingClientRect();
    zoom(Math.exp(-clamp(e.deltaY, -180, 180) * (e.deltaMode === 1 ? 0.045 : 0.0025)), e.clientX - b.left, e.clientY - b.top);
  }, { passive: false });

  const pointers = new Map();
  const point = (e) => { const b = surface.getBoundingClientRect(); return { x: e.clientX - b.left, y: e.clientY - b.top }; };
  surface.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    const node = byId.get(e.target.closest?.('[data-node]')?.dataset.node);
    const pos = point(e);
    pointers.set(e.pointerId, { ...pos, start: pos, node, moved: false });
    surface.setPointerCapture(e.pointerId);
    if (pointers.size === 2) {
      for (const p of pointers.values()) { p.moved = true; if (p.node) p.node.fx = p.node.fy = null; p.node = null; }
      simulation.alphaTarget(0);
    }
  });
  surface.addEventListener('pointermove', (e) => {
    const p = pointers.get(e.pointerId); if (!p) return;
    const pos = point(e), other = [...pointers.values()].find((q) => q !== p);
    if (other) {
      const dist1 = Math.hypot(other.x - p.x, other.y - p.y), dist2 = Math.hypot(other.x - pos.x, other.y - pos.y);
      const midX = (other.x + p.x) / 2, midY = (other.y + p.y) / 2;
      if (dist1 > 2 && dist2 > 2) zoom(dist2 / dist1, midX, midY);
      cx -= (pos.x - p.x) / (2 * k); cy -= (pos.y - p.y) / (2 * k);
    } else {
      if (!p.moved && Math.hypot(pos.x - p.start.x, pos.y - p.start.y) < 4) return;
      p.moved = true; surface.classList.add('is-dragging');
      if (p.node) {
        p.node.x = p.node.fx = cx + (pos.x - w / 2) / k; p.node.y = p.node.fy = cy + (pos.y - h / 2) / k;
        simulation.alpha(0.23).alphaTarget(0.08).restart();
      } else { cx -= (pos.x - p.x) / k; cy -= (pos.y - p.y) / k; }
    }
    Object.assign(p, pos); paint();
  });
  function finish(e, cancelled) {
    const p = pointers.get(e.pointerId); if (!p) return;
    pointers.delete(e.pointerId); surface.classList.remove('is-dragging');
    if (p.node && p.moved) { p.node.fx = p.node.fy = null; simulation.alphaTarget(0); }
    if (p.node && !p.moved && !cancelled) { p.node.group.focus({ preventScroll: true }); onSelect(p.node.id); }
  }
  surface.addEventListener('pointerup', (e) => finish(e, false));
  surface.addEventListener('pointercancel', (e) => finish(e, true));
  simulation.on('tick', paint);
  fit();
  const observer = new ResizeObserver(([entry]) => {
    const { width, height } = entry.contentRect;
    if (width < 1 || height < 1 || (w === width && h === height)) return;
    w = width; h = height; fit();
  });
  observer.observe(holder);
  return {
    initialId: initial.id,
    setSelected(id) { if (byId.has(id)) { activeId = focusedId = id; paint(); } },
    destroy() { simulation.stop(); observer.disconnect(); },
  };
}
