// Children are DOM nodes or literal text. Source text never enters an HTML parser.
export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value == null || value === false) continue;
    if (key === 'class') node.className = value;
    else if (key.startsWith('on') && typeof value === 'function') node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? '' : String(value));
  }
  node.append(...children.flat(Infinity).filter((v) => v != null && v !== false));
  return node;
}

export function svg(tag, attrs = {}) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, String(value));
  return node;
}

const paths = {
  graph: 'M8.5 5.5 14 7.7M16.1 11.2l-4.3 5.4M8.3 17.4l-3-5.8M6.8 7.7 5.7 9.4 M6 4.8a2.5 2.5 0 1 0 5 0 2.5 2.5 0 0 0-5 0 M14 8.7a2.7 2.7 0 1 0 5.4 0 2.7 2.7 0 0 0-5.4 0 M7.2 18.8a2.7 2.7 0 1 0 5.4 0 2.7 2.7 0 0 0-5.4 0 M2.5 11.1a1.9 1.9 0 1 0 3.8 0 1.9 1.9 0 0 0-3.8 0',
  search: 'M3 10.5a7.5 7.5 0 1 0 15 0 7.5 7.5 0 0 0-15 0 M16.1 16.1 21 21',
  files: 'M8 6V3h9l4 4v12h-3M4 7h9l4 4v10H4z M12.5 7v4.5H17 M7 15h6 M7 18h4',
  file: 'M5 2.8h9l5 5V21H5z M14 3v5h5 M8.5 12.2h7 M8.5 15.8h5',
  activity: 'M2 13h5l3.3-8.5 4 15 3.1-8H22',
  workspace: 'M3.5 6.5h17v14h-17z M6.5 3.5h11 M3.5 11h17 M9 11v9.5',
  vault: 'M3 8h18v12H3z M2 4h20v4H2z M9.5 11.5h5',
  book: 'M3 4.2c3.6-1 6.1-.5 9 1.3 2.9-1.8 5.4-2.3 9-1.3v14.3c-3.3-.8-5.8-.4-9 1.4-3.2-1.8-5.7-2.2-9-1.4z M12 5.5v14.2',
  'chevron-right': 'm9 5.5 6.5 6.5L9 18.5',
  'chevron-left': 'm15 5.5-6.5 6.5 6.5 6.5',
  'arrow-right': 'M3 12h17 M14 6l6 6-6 6',
  'arrow-left': 'M21 12H4 M10 6l-6 6 6 6',
  'arrow-up-right': 'M6 18 18 6 M7 6h11v11',
  upload: 'M12 16V3 M7 8l5-5 5 5 M4 15v5h16v-5',
  folder: 'M3 6a1.5 1.5 0 0 1 1.5-1.5H10l2 2.5h7.5A1.5 1.5 0 0 1 21 8.5v10a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.5z M3.5 10h17',
  'folder-scan': 'M3 10V6a1.5 1.5 0 0 1 1.5-1.5H10l2 2.5h7.5A1.5 1.5 0 0 1 21 8.5V11 M3 14v4.5A1.5 1.5 0 0 0 4.5 20H7 M21 14v4.5a1.5 1.5 0 0 1-1.5 1.5H17 M7 14h10',
  nodes: 'M3 8.5a3 3 0 1 0 6 0 3 3 0 0 0-6 0 M14 5a2.5 2.5 0 1 0 5 0 2.5 2.5 0 0 0-5 0 M12.5 17.5a3.5 3.5 0 1 0 7 0 3.5 3.5 0 0 0-7 0 M9 7.5l5-1.8 M8.3 10.5l4.9 4.6 M16.5 7.5l-.4 6.5',
  link: 'm9.2 14.8 5.6-5.6 M10 16.7l-1.3 1.4a4.4 4.4 0 0 1-6.2-6.2l4-4a4.4 4.4 0 0 1 6.2 0 M14 7.3l1.3-1.4a4.4 4.4 0 0 1 6.2 6.2l-4 4a4.4 4.4 0 0 1-6.2 0',
  inspector: 'M3 3h6 M3 3v6 M21 3h-6 M21 3v6 M3 21v-6 M3 21h6 M21 21v-6 M21 21h-6 M8.5 12a3.5 3.5 0 1 0 7 0 3.5 3.5 0 0 0-7 0',
  list: 'M8 6h13 M8 12h13 M8 18h13 M3 6h.3 M3 12h.3 M3 18h.3',
  fit: 'M3.5 9V3.5H9 M15 3.5h5.5V9 M20.5 15v5.5H15 M9 20.5H3.5V15',
  plus: 'M12 5v14 M5 12h14', minus: 'M5 12h14',
  close: 'M6 6l12 12 M18 6 6 18',
  check: 'm4.5 12 5 5 10-11',
  alert: 'M11.1 3.8a1 1 0 0 1 1.8 0l8.2 14.7a1 1 0 0 1-.9 1.5H3.8a1 1 0 0 1-.9-1.5z M12 8v5 M12 16.4h.01',
  quote: 'M4 6h6v7c0 3.3-1.8 5.2-5.2 5.8v-2.1c1.9-.6 2.6-1.8 2.6-3.7H4z M14 6h6v7c0 3.3-1.8 5.2-5.2 5.8v-2.1c1.9-.6 2.6-1.8 2.6-3.7H14z',
  clock: 'M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0 M12 6.5V12l3.7 2.2',
  refresh: 'M20 9a8 8 0 0 0-14-3L3.8 9 M3.8 3.5V9h5.5 M4 15a8 8 0 0 0 14 3l2.2-3 M20.2 20.5V15h-5.5',
  layers: 'm2.5 8 9.5-5 9.5 5-9.5 5z M3 12.5l9 4.8 9-4.8 M3 17l9 4.8 9-4.8',
  compass: 'M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0 M15.8 8.2l-2.1 5.5-5.5 2.1 2.1-5.5z',
  key: 'M2.5 6h19v12h-19z M6 10h.1 M10 10h.1 M14 10h.1 M18 10h.1 M7 14h10',
};

export function icon(name, size = 18) {
  const node = svg('svg', { width: size, height: size, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.65, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': true, focusable: false, class: 'icon' });
  node.append(svg('path', { d: paths[name] || '' }));
  return node;
}

export const fmt = (n) => Number.isFinite(Number(n)) && n != null ? Number(n).toLocaleString() : '—';
export const plural = (n, one, many = `${one}s`) => `${fmt(n)} ${Number(n) === 1 ? one : many}`;
export const docName = (doc) => doc?.title || doc?.path?.split('/').pop() || 'Untitled document';
export const nodeType = (node) => node?.type === 'document' ? 'Document' : 'Entity';
export const asList = (value) => Array.isArray(value) ? value : [];
export const numberOrNull = (n) => n != null && n !== '' && Number.isSafeInteger(Number(n)) && Number(n) >= 1 ? Number(n) : null;

export function locationLabel(c) {
  const page = numberOrNull(c?.page), start = numberOrNull(c?.line_start), end = numberOrNull(c?.line_end);
  const parts = [];
  if (page) parts.push(`Page ${page}`);
  if (start) parts.push(end && end !== start ? `Lines ${start}–${end}` : `Line ${start}`);
  return parts.join(' · ') || 'Indexed passage';
}

// No path, filename, link or URL from an upload is ever used as a navigation target.
export function idSegment(id) {
  if (typeof id !== 'string' || !id || id === '.' || id === '..' || /[\/\\\u0000-\u001f\u007f]/u.test(id)) throw new Error('The index returned an invalid identifier.');
  return encodeURIComponent(id);
}

export function documentHref(id, citation) {
  const route = `#/documents/${idSegment(id)}`;
  if (!citation) return route;
  const query = new URLSearchParams();
  if (citation.chunk_id != null) query.set('chunk', String(citation.chunk_id));
  for (const name of ['page', 'line_start', 'line_end']) {
    const value = numberOrNull(citation[name]);
    if (value) query.set(name, String(value));
  }
  return query.size ? `${route}?${query}` : route;
}

export function sourceLink(id, citation, attrs, ...children) {
  try { return el('a', { ...attrs, href: documentHref(id, citation) }, ...children); }
  catch { return el('span', { class: attrs.class, title: 'Source link unavailable' }, ...children); }
}

export function announce(text) {
  const region = document.querySelector('#announce');
  if (region) region.textContent = text;
}
