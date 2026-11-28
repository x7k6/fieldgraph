import { api } from './api.js';
import { el, icon, fmt, plural, docName, asList, locationLabel, numberOrNull, sourceLink, documentHref } from './dom.js';
import { pageHeader, loading, errorBox, stateBox, badge, button, linkButton } from './ui.js';

const pageSize = 24;
export function documentsView(ctx, params) {
  const rawOffset = Number(params.get('offset'));
  const offset = Number.isSafeInteger(rawOffset) && rawOffset > 0 ? Math.floor(rawOffset / pageSize) * pageSize : 0;
  const body = el('div', { class: 'catalog-body', 'data-testid': 'document-list' }, loading('Reading documents…'));
  const count = el('span', { class: 'num-chip' }, '—');
  ctx.main.replaceChildren(pageHeader('03 / Sources', 'Documents', 'Browse your vault and open the exact text held in the index.', ctx),
    el('section', { class: 'panel catalog', 'aria-label': 'Document catalog' }, el('div', { class: 'panel-head' }, el('div', { class: 'panel-title' }, icon('files', 19), el('h2', {}, 'Source catalog')), count), body));
  let req;
  async function load() {
    req?.abort(); const current = new AbortController(); req = current;
    try {
      const data = await api.documents(offset, pageSize, current.signal); if (current.signal.aborted) return;
      const items = asList(data.documents), total = Number(data.total) || 0;
      count.textContent = plural(total, 'document');
      if (!items.length) {
        body.replaceChildren(offset ? stateBox('files', 'No documents on this page', 'The contents of the index may have changed.', linkButton('First page', '#/documents')) : stateBox('files', 'No documents indexed', 'Add a file or scan your vault to make its source passages available.', button('Upload file', 'upload', () => ctx.ingest.open('upload'))));
        return;
      }
      const rows = items.map((d) => el('tr', { 'data-testid': 'document-row' },
        el('td', { class: 'catalog-name' }, sourceLink(d.id, null, { class: 'doc-link' }, el('span', { class: 'file-icon' }, icon('file', 19)), el('span', { class: 'row-copy' }, el('strong', {}, docName(d)), el('small', {}, d.path)))),
        el('td', { class: 'catalog-kind' }, el('span', { class: 'kind-code' }, d.kind || 'file')),
        el('td', { class: 'catalog-passages' }, fmt(d.chunk_count)), el('td', {}, badge(d.status))));
      const table = el('table', { class: 'doc-table' }, el('thead', {}, el('tr', {}, el('th', { scope: 'col' }, 'Document'), el('th', { scope: 'col', class: 'catalog-kind' }, 'Format'), el('th', { scope: 'col', class: 'catalog-passages' }, 'Passages'), el('th', { scope: 'col' }, 'Status'))), el('tbody', {}, rows));
      const controls = el('div', { class: 'pagination' }, el('span', {}, `${fmt(offset + 1)}–${fmt(offset + items.length)} of ${fmt(total)}`), el('span', { class: 'page-buttons' },
        button('Previous', 'chevron-left', () => { location.hash = `#/documents?offset=${Math.max(0, offset - pageSize)}`; }, 'secondary small', { disabled: offset === 0 }),
        button('Next', 'chevron-right', () => { location.hash = `#/documents?offset=${offset + pageSize}`; }, 'secondary small', { disabled: offset + items.length >= total })));
      body.replaceChildren(table, controls);
    } catch (error) { if (!current.signal.aborted) body.replaceChildren(errorBox('Cannot load documents', error, load)); }
  }
  load(); return { refresh: load, destroy: () => req?.abort() };
}

function locate(citations, params) {
  const id = params.get('chunk'), page = numberOrNull(params.get('page')), start = numberOrNull(params.get('line_start')), end = numberOrNull(params.get('line_end'));
  if (id == null && !page && !start && !end) return null;
  return citations.find((c) => (id == null || String(c.chunk_id) === id) && (!page || Number(c.page) === page) && (!start || (c.line_start != null && Number(c.line_start) <= start && Number(c.line_end ?? c.line_start) >= start)) && (!end || Number(c.line_end ?? c.line_start) >= end)) || false;
}

function passage(c, index, params) {
  const pre = el('pre', { class: 'source-text' });
  const start = numberOrNull(params?.get('line_start')), end = numberOrNull(params?.get('line_end')) || start, base = numberOrNull(c.line_start);
  const text = String(c.text ?? '');
  if (start && base && (start > base || end < Number(c.line_end))) {
    const lines = text.split('\n'), from = start - base, to = Math.min(end - base + 1, lines.length);
    if (from > 0) pre.append(`${lines.slice(0, from).join('\n')}\n`);
    pre.append(el('mark', {}, lines.slice(from, to).join('\n')));
    if (to < lines.length) pre.append(`\n${lines.slice(to).join('\n')}`);
  } else pre.textContent = text;
  const locator = params ? { ...c, line_start: start || c.line_start, line_end: end || c.line_end } : c;
  return el('article', { class: `passage${params ? ' target' : ''}`, 'data-testid': params ? 'cited-passage' : 'document-passage' },
    el('div', { class: 'passage-top' }, el('span', { class: 'passage-number' }, `${params ? 'Cited passage' : 'Passage'} ${String(index + 1).padStart(2, '0')}`), el('span', {}, locationLabel(locator))), pre);
}

export function detailView(ctx, params, id) {
  const back = ctx.returnRoute();
  const backLink = el('a', { class: 'back-link', href: back.hash }, icon('arrow-left', 15), `Back to ${back.label}`);
  const content = el('div', { class: 'reader', 'data-testid': 'document-detail' }, loading('Opening source…'));
  ctx.main.replaceChildren(backLink, content);
  let req;
  async function load() {
    req?.abort(); const current = new AbortController(); req = current;
    try {
      const opts = {};
      if (params.get('chunk')) opts.chunk = params.get('chunk');
      const offsetParam = Number(params.get('offset')), limitParam = Number(params.get('limit'));
      if (params.has('offset') && Number.isSafeInteger(offsetParam) && offsetParam >= 0 && offsetParam <= 1_000_000) opts.offset = offsetParam;
      if (params.has('limit') && Number.isInteger(limitParam) && limitParam >= 1 && limitParam <= 100) opts.limit = limitParam;
      const d = await api.document(id, current.signal, opts); if (current.signal.aborted) return;
      const citations = asList(d.citations);
      const match = locate(citations, params);
      const offset = Number(d.citations_offset ?? opts.offset ?? 0), limit = Number(d.citations_limit ?? opts.limit ?? 100), total = Number(d.chunk_count ?? citations.length);
      const truncated = !!d.citations_truncated || total > citations.length;
      function go(offset) {
        const next = new URLSearchParams({ offset: String(offset) });
        if (limit !== 100) next.set('limit', String(limit));
        // Deliberately drop the anchor: an anchored request would keep selecting
        // its containing page regardless of a user-directed offset.
        ctx.openReader(`${documentHref(id)}?${next}`);
      }
      document.title = `${docName(d)} · Fieldgraph`;
      const meta = el('div', { class: 'reader-meta' }, badge(d.status), el('span', { class: 'kind-code' }, d.kind || 'file'), el('span', {}, plural(d.chunk_count ?? citations.length, 'indexed passage')));
      content.replaceChildren(el('div', { class: 'eyebrow' }, 'Source reader'), el('h1', {}, docName(d)), el('p', { class: 'reader-path' }, icon('folder', 16), el('span', { 'data-testid': 'document-path' }, d.path)), meta);
      if (match === false) content.append(el('p', { class: 'notice warning', role: 'status', 'data-testid': 'citation-unavailable' }, icon('alert', 17), 'The cited location is unavailable in the current index. Available passages are listed below.'));
      if (match) content.append(passage(match, offset + citations.indexOf(match), params));
      if (truncated || offset > 0) {
        const range = citations.length ? `${fmt(offset + 1)}–${fmt(offset + citations.length)} of ${fmt(total)} passages` : `0 of ${fmt(total)} passages on this page`;
        const previous = Math.max(0, Math.min(offset - limit, Math.floor(Math.max(0, total - 1) / limit) * limit));
        content.append(el('nav', { class: 'reader-pagination pagination', 'aria-label': 'Passage pages', 'data-testid': 'passage-pagination' }, el('span', {}, range), el('span', { class: 'page-buttons' },
          button('Previous', 'chevron-left', () => go(previous), 'secondary small', { 'aria-label': 'Previous passage page', 'data-testid': 'passages-previous', disabled: offset <= 0 }),
          button('Next', 'chevron-right', () => go(offset + limit), 'secondary small', { 'aria-label': 'Next passage page', 'data-testid': 'passages-next', disabled: offset + limit >= total }))));
      }
      if (!citations.length) content.append(total > 0 ? stateBox('file', 'No passages on this page', 'The source may have changed since this page was opened.', button('First passage page', 'arrow-left', () => go(0))) : stateBox(d.status === 'error' ? 'alert' : 'file', d.status === 'error' ? 'Indexing failed' : 'No indexed text', d.error || d.message || 'This source has no readable passages in the index.'));
      const remaining = citations.map((c, i) => [c, offset + i]).filter(([c]) => c !== match);
      if (remaining.length) {
        const list = el('div', { class: 'passage-list' }); let shown = 0;
        const more = button('Show more passages', 'plus', append, 'secondary');
        function append() { const next = remaining.slice(shown, shown + 15); list.append(...next.map(([c, i]) => passage(c, i))); shown += next.length; more.hidden = shown >= remaining.length; }
        append(); content.append(el('div', { class: 'section-heading' }, el('h2', {}, match ? 'Other indexed passages' : 'Indexed passages'), el('span', { class: 'num-chip' }, remaining.length)), list, more);
      }
    } catch (error) { if (!current.signal.aborted) content.replaceChildren(errorBox('Cannot open source', error, load)); }
  }
  load(); return { refresh: load, destroy: () => req?.abort() };
}
