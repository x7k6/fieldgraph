import { el, icon, fmt, docName, sourceLink, locationLabel } from './dom.js';

export const button = (label, glyph, click, variant = 'secondary', attrs = {}) => el('button', { type: 'button', class: `button ${variant}`, onclick: click, ...attrs }, glyph && icon(glyph, 16), el('span', {}, label));
export const iconButton = (label, glyph, click, attrs = {}) => el('button', { type: 'button', class: 'icon-button', title: label, 'aria-label': label, onclick: click, ...attrs }, icon(glyph, 16));
export const linkButton = (label, href, glyph = 'arrow-right') => el('a', { href, class: 'text-link' }, label, icon(glyph, 15));
export const loading = (label) => el('div', { class: 'loading', role: 'status' }, el('span', { class: 'spinner', 'aria-hidden': true }), label);

export function stateBox(glyph, title, description, action, kind = 'normal') {
  return el('div', { class: `state-box ${kind}`, role: kind === 'error' ? 'alert' : undefined },
    el('span', { class: 'state-icon' }, icon(glyph, 25)), el('h3', {}, title), el('p', {}, description), action);
}

export const errorBox = (title, error, retry) => stateBox('alert', title, error?.message || 'Something went wrong.', retry && button('Retry', 'refresh', retry), 'error');

export function pageHeader(label, title, description, ctx) {
  return el('header', { class: 'page-head' }, el('div', { class: 'head-copy' },
    el('div', { class: 'eyebrow' }, label), el('h1', {}, title), el('p', {}, description)), ctx && el('div', { class: 'head-actions' },
    button('Scan folder', 'folder-scan', () => ctx.ingest.open('scan'), 'secondary', { 'data-testid': 'open-scan' }),
    button('Upload file', 'upload', () => ctx.ingest.open('upload'), 'primary', { 'data-testid': 'open-upload' })));
}

export function metrics(items) {
  const values = new Map();
  const node = el('div', { class: 'metrics', 'aria-label': 'Index totals' }, items.map(([key, label, glyph, tint]) => {
    const value = el('strong', { 'data-testid': `count-${key}` }, '—');
    values.set(key, value);
    return el('div', { class: 'metric' }, el('span', { class: `metric-icon ${tint}` }, icon(glyph, 20)), el('div', { class: 'metric-body' }, value, el('span', {}, label)));
  }));
  return { node, update(counts) { for (const [key, value] of values) value.textContent = fmt(counts?.[key]); } };
}

export function badge(status) {
  const label = String(status || 'unknown');
  const tone = ({ indexed: 'good', unchanged: 'good', empty: 'quiet', removed: 'quiet', error: 'bad' })[label] || 'quiet';
  return el('span', { class: `badge ${tone}` }, el('span', { class: 'dot' }), label);
}

export function documentRow(doc) {
  return sourceLink(doc.id, null, { class: 'source-row', 'data-testid': 'connected-document' },
    el('span', { class: 'file-icon' }, icon('file', 16)), el('span', { class: 'row-copy' }, el('strong', {}, docName(doc)), el('small', {}, doc.path)), icon('chevron-right', 13));
}

export function citationCard(c, index, compact = false) {
  return el('article', { class: `citation-card${compact ? ' compact' : ''}`, 'data-testid': 'citation' },
    el('div', { class: 'citation-meta' }, el('span', { class: 'cite-no' }, `[${index + 1}]`), el('span', {}, locationLabel(c))),
    el('blockquote', {}, c.text ?? ''),
    sourceLink(c.document_id, c, { class: 'cite-source', 'data-testid': 'source-link', 'aria-label': `Open source ${index + 1}: ${c.path}, ${locationLabel(c)}` }, icon('file', 14), el('span', {}, c.path || 'Open source'), icon('arrow-up-right', 14)));
}

export function createDialog(titleId, onClose) {
  const dialog = el('dialog', { class: 'modal', 'aria-labelledby': titleId });
  dialog.addEventListener('click', (e) => {
    if (e.target !== dialog) return;
    const b = dialog.getBoundingClientRect();
    if (e.clientX < b.left || e.clientX > b.right || e.clientY < b.top || e.clientY > b.bottom) dialog.close();
  });
  dialog.addEventListener('close', () => onClose?.());
  document.body.append(dialog);
  return dialog;
}
