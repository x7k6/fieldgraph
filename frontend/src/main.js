import './styles/base.css';
import './styles/atlas.css';
import './styles/views.css';
import { api } from './api.js';
import { el, icon, asList, announce } from './dom.js';
import { createDialog, button, iconButton, stateBox, linkButton } from './ui.js';
import { atlasView } from './atlas.js';
import { searchView } from './search.js';
import { documentsView, detailView } from './documents.js';
import { activityView } from './activity.js';
import { createIngest } from './ingest.js';

const main = document.querySelector('main');
for (const slot of document.querySelectorAll('[data-icon]')) slot.replaceWith(icon(slot.dataset.icon));
const names = { graph: 'Graph', search: 'Search', documents: 'Documents', activity: 'Activity' };
let view, currentRoute, lastStatus, statusError, statusRequest, signature, focusSearch = false;
const ingest = createIngest(() => refreshStatus(true));
function search(text = '') {
  const q = text.trim(); const hash = q ? `#/search?${new URLSearchParams({ q })}` : '#/search';
  if (!q) focusSearch = true;
  if (location.hash === hash) { if (q) view?.refresh?.(); else view?.focusInput?.(); focusSearch = false; }
  else location.hash = hash;
}
function returnRoute() {
  const hash = history.state?.fieldgraphReturn;
  const match = typeof hash === 'string' && /^#\/(graph|search|documents|activity)(?:\?|$)/.exec(hash);
  return match ? { hash, label: names[match[1]].toLowerCase() } : { hash: '#/documents', label: 'documents' };
}
// Save the return address *in the new history entry itself*. Waiting for the
// asynchronous hashchange event loses it if the user immediately reloads.
function openReader(hash) {
  if (hash === location.hash) return;
  const from = currentRoute?.detail ? currentRoute.from : currentRoute?.hash;
  history.pushState({ fieldgraphReturn: from || '#/documents' }, '', hash);
  router();
}
document.addEventListener('click', (event) => {
  const link = event.target.closest?.('a[href^="#/documents/"]');
  if (!link || event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || (link.target && link.target !== '_self')) return;
  event.preventDefault();
  openReader(link.hash);
});
const ctx = { main, ingest, search, returnRoute, openReader, status: () => lastStatus, statusError: () => statusError, refreshStatus: () => refreshStatus(true) };

function router() {
  const hash = location.hash || '#/graph';
  const split = hash.indexOf('?');
  const path = (split < 0 ? hash : hash.slice(0, split)).slice(1);
  const params = new URLSearchParams(split < 0 ? '' : hash.slice(split + 1));
  const segments = path.split('/').filter(Boolean);
  const section = segments[0] || 'graph';
  let detail = null;
  if (section === 'documents' && segments.length === 2) {
    try { detail = decodeURIComponent(segments[1]); } catch { detail = null; }
  }
  const prior = currentRoute;
  if (detail && prior && Object.hasOwn(names, prior.section) && !history.state?.fieldgraphReturn) {
    const from = prior.detail ? prior.from : prior.hash;
    if (from) history.replaceState({ ...history.state, fieldgraphReturn: from }, '');
  }
  currentRoute = { section, detail, hash, from: history.state?.fieldgraphReturn };
  view?.destroy?.(); view = null;
  const known = Object.hasOwn(names, section) && (segments.length < 2 || !!detail);
  for (const link of document.querySelectorAll('[data-nav]')) {
    if (known && link.dataset.nav === section) link.setAttribute('aria-current', 'page'); else link.removeAttribute('aria-current');
  }
  document.querySelector('#crumb').textContent = known ? detail ? 'Source reader' : names[section] : 'Unknown page';
  document.title = `${known ? detail ? 'Source reader' : section === 'graph' ? 'Knowledge graph' : names[section] : 'Page not found'} · Fieldgraph`;
  if (!known) main.replaceChildren(stateBox('compass', 'Page not found', 'This address does not point to a workspace view.', linkButton('Open graph', '#/graph')));
  else if (section === 'graph') view = atlasView(ctx);
  else if (section === 'search') view = searchView(ctx, params);
  else if (section === 'documents') view = detail ? detailView(ctx, params, detail) : documentsView(ctx, params);
  else if (section === 'activity') view = activityView(ctx);
  if (prior) { window.scrollTo(0, 0); main.focus({ preventScroll: true }); }
  if (focusSearch && section === 'search') view?.focusInput?.();
  focusSearch = false;
}

function updateStatusChip() {
  const chip = document.querySelector('#connection');
  const name = statusError ? 'Index offline' : lastStatus ? 'Index online' : 'Connecting';
  chip.className = `connection ${statusError ? 'offline' : lastStatus ? 'online' : ''}`;
  chip.lastElementChild.textContent = name;
  chip.setAttribute('aria-label', `${name}. View activity`);
  chip.title = statusError ? statusError.message : 'View index activity';
  document.querySelector('#rail-watch').textContent = statusError ? 'Index offline' : lastStatus?.watch?.enabled ? `Watching · ${lastStatus.watch.interval_seconds}s` : lastStatus ? 'On-demand scan' : 'Checking index…';
}
async function refreshStatus(force = false) {
  if (statusRequest && !force) return;
  statusRequest?.abort(); const req = new AbortController(); statusRequest = req;
  try {
    const data = await api.status(req.signal); if (req.signal.aborted) return;
    const next = JSON.stringify([data.counts, asList(data.activity).slice(0, 6).map((a) => [a.path, a.status, a.timestamp])]);
    const changed = !!statusError || (signature != null && next !== signature);
    if (statusError) announce('Connection to the local index restored.');
    lastStatus = data; statusError = null; signature = next;
    view?.onStatus?.(data, null);
    if ((changed || force) && currentRoute.section !== 'activity') view?.refresh?.();
  } catch (error) {
    if (req.signal.aborted) return;
    if (!statusError) announce(error.message);
    statusError = error; view?.onStatus?.(lastStatus, error);
    if (force && currentRoute.section !== 'activity') view?.refresh?.();
  } finally { if (!req.signal.aborted) { statusRequest = null; updateStatusChip(); } }
}

const guide = createDialog('guide-heading');
guide.classList.add('guide-modal');
guide.replaceChildren(el('div', { class: 'modal-head' }, el('div', {}, el('span', { class: 'eyebrow' }, 'Field notes'), el('h2', { id: 'guide-heading' }, 'Workspace guide')), iconButton('Close guide', 'close', () => guide.close())),
  el('div', { class: 'modal-body guide-body' },
    el('h3', {}, icon('graph', 18), 'Explore a network'), el('p', {}, 'Select a node to inspect its linked documents and evidence. Squares are documents; circles are entities. Choose Focus map to explore a bounded neighborhood.'),
    el('h3', {}, icon('search', 18), 'Verify an answer'), el('p', {}, 'Search uses passages from the local index. Follow a bracketed reference or source path to open its chunk, line range, and PDF page when available.'),
    el('h3', {}, icon('key', 18), 'Keyboard controls'), el('dl', { class: 'key-list' }, [['/', 'Open Search'], ['← → ↑ ↓', 'Move between focused map nodes'], ['Enter / Space', 'Inspect the focused node'], ['+ / − / 0', 'Zoom in, zoom out, or fit the map'], ['Esc', 'Close a dialog']].map(([key, action]) => el('div', {}, el('dt', {}, el('kbd', {}, key)), el('dd', {}, action))))),
  el('div', { class: 'modal-actions' }, button('Done', 'check', () => guide.close(), 'primary')));
document.querySelector('#open-guide').addEventListener('click', () => guide.showModal());
document.querySelector('.top-tools').append(iconButton('Workspace guide', 'book', () => guide.showModal(), { class: 'icon-button guide-mobile' }));
document.querySelector('.skip').addEventListener('click', (e) => { e.preventDefault(); main.focus(); });
document.addEventListener('keydown', (e) => {
  if (e.key !== '/' || e.altKey || e.ctrlKey || e.metaKey || e.target.closest('input,textarea,select,[contenteditable=true],dialog') || document.querySelector('dialog[open]')) return;
  e.preventDefault(); if (currentRoute.section === 'search') view.focusInput(); else search();
});
window.addEventListener('hashchange', router);
router(); refreshStatus();
window.setInterval(() => { if (!document.hidden) refreshStatus(); }, 6000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshStatus(); });
