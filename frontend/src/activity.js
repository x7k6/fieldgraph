import { el, icon, asList, plural, sourceLink } from './dom.js';
import { pageHeader, metrics, stateBox, errorBox, loading, button, badge } from './ui.js';

function timeLabel(raw) {
  if (raw == null) return 'Time unavailable';
  const ms = typeof raw === 'number' ? (raw < 1e12 ? raw * 1000 : raw) : raw;
  const date = new Date(ms); return Number.isNaN(date.getTime()) ? String(raw) : date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

export function activityView(ctx) {
  const totals = metrics([['documents', 'Documents in vault', 'files', 'sage'], ['chunks', 'Indexed passages', 'layers', 'gold'], ['errors', 'Index errors', 'alert', 'lilac']]);
  const watch = el('div', { class: 'watch-status' });
  const body = el('div', { class: 'activity-body', 'data-testid': 'activity-list' });
  const operations = el('div', { class: 'last-operation' });
  const check = button('Refresh', 'refresh', async () => { check.disabled = true; try { await ctx.refreshStatus(); } finally { check.disabled = false; } }, 'secondary small');
  ctx.main.replaceChildren(pageHeader('04 / Monitor', 'Activity', 'Monitor indexing, recent file changes, and the state of the local watcher.', ctx), totals.node, watch, operations,
    el('section', { class: 'panel activity-panel' }, el('div', { class: 'panel-head' }, el('div', { class: 'panel-title' }, icon('activity', 18), el('h2', {}, 'Index activity')), check), body));
  function render(status, error) {
    totals.update(status?.counts);
    const last = ctx.ingest.last(); operations.hidden = !last;
    if (last) operations.replaceChildren(el('div', { class: 'notice' }, icon(last.problem ? 'alert' : 'check', 17), el('span', {}, last.summary), el('button', { type: 'button', class: 'text-link', onclick: () => ctx.ingest.review() }, 'Details')));
    if (error) { watch.replaceChildren(); body.replaceChildren(errorBox('Cannot refresh status', error, ctx.refreshStatus)); return; }
    if (!status) { body.replaceChildren(loading('Checking index activity…')); return; }
    watch.replaceChildren(el('div', { class: 'watch-glyph' }, icon('activity', 20)), el('div', {}, el('strong', {}, status.watch?.enabled ? 'Folder watcher active' : 'Folder watcher off'), el('p', {}, status.watch?.enabled ? `Checks the vault every ${plural(status.watch.interval_seconds, 'second')}.` : 'Use Scan folder to index changes on demand.')), el('span', { class: `badge ${status.watch?.enabled ? 'good' : 'quiet'}` }, el('span', { class: 'dot' }), status.watch?.enabled ? 'Watching' : 'Manual'));
    const items = asList(status.activity);
    if (!items.length) { body.replaceChildren(stateBox('clock', 'No recent activity', 'File changes will appear here after an upload or scan.')); return; }
    body.replaceChildren(el('ol', { class: 'activity-list' }, items.map((a) => el('li', {},
      el('span', { class: `event-glyph ${a.status === 'error' ? 'bad' : ''}` }, icon(a.status === 'error' ? 'alert' : 'file', 16)),
      el('div', { class: 'event-copy' }, a.document_id ? sourceLink(a.document_id, null, { class: 'event-path' }, a.path || 'Vault') : el('strong', {}, a.path || 'Vault'), el('time', {}, timeLabel(a.timestamp)), a.message && el('p', {}, a.message)), badge(a.status)))));
  }
  render(ctx.status(), ctx.statusError());
  return { onStatus: render, refresh: () => render(ctx.status(), ctx.statusError()) };
}
