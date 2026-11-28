import { api } from './api.js';
import { el, icon, fmt, plural, docName, asList, sourceLink, announce } from './dom.js';
import { button, iconButton, createDialog, badge } from './ui.js';

const extensions = ['md', 'txt', 'pdf', 'csv', 'py', 'js'];
const sizeLabel = (n) => n < 1024 ? `${n} B` : n < 1024 * 1024 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1024 ** 2).toFixed(1)} MB`;
const safeScope = (path) => !!path && !path.startsWith('/') && !/^(?:[a-z]+:|~(?:\/|$))/i.test(path) && !/[\\\u0000-\u001f\u007f]/u.test(path) && !path.split('/').includes('..');

export function createIngest(onChange) {
  const dialog = createDialog('ingest-heading');
  const chip = document.querySelector('#working-chip');
  let op, last, toast, progressBar, progressLabel;
  chip.addEventListener('click', () => { if (op?.busy) show(); });
  function close() { dialog.close(); }
  function show() {
    render(); if (!dialog.open) dialog.showModal();
    const field = dialog.querySelector('input');
    if (field) { field.focus(); if (field.type === 'text') field.select(); }
  }
  function review() { if (!op?.busy && last) op = last; if (op) show(); }
  function open(mode) {
    toast?.remove();
    if (!op?.busy) op = { mode, file: null, path: '.', error: '', busy: false, result: null, summary: '', problem: false };
    show();
  }
  function chrome(eyebrow, title, body, footer) {
    const head = el('div', { class: 'modal-head' }, el('div', {}, el('span', { class: 'eyebrow' }, eyebrow), el('h2', { id: 'ingest-heading' }, title)), iconButton('Close dialog', 'close', close));
    dialog.replaceChildren(head, body, footer);
  }
  function syncProgress() {
    if (!op?.busy) return;
    const scan = op.mode === 'scan', ratio = op.progress;
    const text = scan ? 'Scanning folder and updating the index…' : ratio === 1 ? 'File received. Indexing source passages…' : ratio == null ? 'Sending file to the vault…' : `Uploading file · ${Math.round(ratio * 100)}%`;
    if (progressLabel) progressLabel.textContent = text;
    if (progressBar) {
      if (ratio != null && ratio < 1) progressBar.value = ratio; else progressBar.removeAttribute('value');
    }
    chip.lastElementChild.textContent = scan ? 'Scanning…' : ratio === 1 ? 'Indexing…' : 'Uploading…';
  }
  function renderBusy() {
    const scan = op.mode === 'scan';
    progressBar = el('progress', { max: '1', 'aria-label': scan ? 'Scan progress' : 'Upload progress' });
    progressLabel = el('p', { class: 'progress-label', role: 'status' });
    const body = el('div', { class: 'modal-body working-body', 'data-testid': 'operation-progress' }, el('span', { class: 'working-object' }, icon(scan ? 'folder' : 'file', 20), scan ? op.path : op.file.name), progressBar, progressLabel,
      el('p', { class: 'field-hint' }, 'You can keep exploring while this operation runs.'));
    chrome('Index operation', scan ? 'Scanning folder' : 'Uploading document', body, el('div', { class: 'modal-actions' }, button('Continue in background', null, close)));
    syncProgress();
  }
  function renderResult() {
    const scan = op.mode === 'scan', data = op.result;
    const title = scan ? (op.problem ? 'Scan completed with errors' : 'Scan complete') : data.status === 'error' ? 'File saved with an index error' : data.status === 'empty' ? 'File saved without text' : 'Document indexed';
    const body = el('div', { class: 'modal-body result-body', 'data-testid': 'operation-result', role: 'status' },
      el('div', { class: `result-banner ${op.problem ? 'warning' : ''}` }, icon(op.problem ? 'alert' : 'check', 19), el('strong', {}, scan ? `Scope: ${op.path}` : data.path || docName(data))));
    if (scan) {
      body.append(el('div', { class: 'result-stats' }, ['indexed', 'unchanged', 'removed'].map((key) => el('div', {}, el('strong', {}, fmt(data[key])), el('span', {}, key)))));
      const errors = asList(data.errors);
      if (errors.length) body.append(el('div', { class: 'scan-errors', 'data-testid': 'operation-error' }, el('h3', {}, plural(errors.length, 'file error')), el('ul', {}, errors.map((e) => el('li', {}, el('strong', {}, e.path || 'Vault'), el('p', {}, e.message || 'Could not index this file.'))))));
    } else {
      body.append(el('div', { class: 'upload-summary' }, badge(data.status), el('span', {}, plural(data.chunk_count, 'indexed passage'))));
      if (data.status === 'error') body.append(el('p', { class: 'notice warning', 'data-testid': 'operation-error' }, data.error || data.message || 'The index could not read this file. See its source record for details.'));
      if (data.status === 'empty') body.append(el('p', { class: 'field-hint' }, 'No readable text was found. This file will not provide cited answers.'));
    }
    chrome('Index operation', title, body, el('div', { class: 'modal-actions' }, !scan && sourceLink(data.id, null, { class: 'button secondary', onclick: close }, icon('file', 15), 'Open document'), button('Done', 'check', close, 'primary', { 'data-testid': 'operation-done' })));
  }
  function renderForm() {
    const scan = op.mode === 'scan';
    const submit = el('button', { type: 'submit', form: 'ingest-form', class: 'button primary', 'data-testid': scan ? 'scan-submit' : 'upload-submit' }, icon(scan ? 'folder-scan' : 'upload', 16), scan ? 'Scan folder' : 'Upload & index');
    const err = el('p', { class: 'form-error', 'data-testid': 'operation-error', role: 'alert', hidden: !op.error }, op.error);
    function error(text) { op.error = text; err.textContent = text; err.hidden = !text; }
    const body = el('form', { id: 'ingest-form', class: 'modal-body', onsubmit: (e) => {
      e.preventDefault();
      if (scan && !safeScope(op.path.trim())) { error('Use . or a folder inside the vault, without an absolute path or parent (..) segments.'); return; }
      if (!scan && !op.file) { error('Choose a file first.'); return; }
      op.path = op.path.trim(); begin();
    } });
    if (scan) {
      const input = el('input', { id: 'scan-path', name: 'path', class: 'text-field path-input', type: 'text', required: true, maxlength: 4096, spellcheck: 'false', autocomplete: 'off', 'aria-describedby': 'scope-hint', 'data-testid': 'scan-path' });
      input.value = op.path;
      input.addEventListener('input', () => { op.path = input.value; error(''); });
      body.append(el('p', { class: 'intro-text' }, 'Reconcile new, changed, and removed files in a folder of your vault.'), el('label', { class: 'field-label', for: 'scan-path' }, 'Folder scope'), input,
        el('p', { id: 'scope-hint', class: 'field-hint' }, 'Use ', el('code', {}, '.'), ' for the entire vault, or a relative folder such as ', el('code', {}, 'field-notes'), '.'));
    } else {
      const fileInput = el('input', { id: 'upload-file', type: 'file', name: 'file', accept: extensions.map((s) => `.${s}`).join(','), 'aria-label': 'Choose document to upload', 'aria-describedby': 'upload-hint', 'data-testid': 'upload-input' });
      const name = el('strong', {}, op.file ? op.file.name : 'Choose a file or drop it here');
      const info = el('span', {}, op.file ? `${sizeLabel(op.file.size)} · Click to replace` : 'Markdown, text, PDF, CSV, Python, or JavaScript');
      const drop = el('label', { class: 'dropzone', for: 'upload-file' }, el('span', { class: 'drop-icon' }, icon('upload', 23)), name, info, fileInput);
      function choose(files) {
        const file = files?.length === 1 ? files[0] : null;
        if (!file || !extensions.includes(file.name.split('.').pop().toLowerCase())) {
          op.file = null; fileInput.value = ''; name.textContent = 'Choose a file or drop it here'; info.textContent = 'Markdown, text, PDF, CSV, Python, or JavaScript';
          drop.classList.remove('has-file'); submit.disabled = true;
          error(!file ? 'Choose one file per upload.' : 'Choose a supported document format.'); return;
        }
        op.file = file; name.textContent = file.name; info.textContent = `${sizeLabel(file.size)} · Click to replace`;
        submit.disabled = false; drop.classList.add('has-file'); error('');
      }
      fileInput.addEventListener('change', () => choose(fileInput.files));
      drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.classList.add('drag-over'); });
      drop.addEventListener('dragleave', () => drop.classList.remove('drag-over'));
      drop.addEventListener('drop', (e) => { e.preventDefault(); drop.classList.remove('drag-over'); choose(e.dataTransfer.files); });
      submit.disabled = !op.file;
      body.append(el('p', { class: 'intro-text' }, 'Add a document to the vault and index its text for exploration and search.'), drop, el('p', { class: 'field-hint', id: 'upload-hint' }, 'Files are saved in ', el('code', {}, 'uploads/'), ' under their original filename. A matching filename replaces the existing upload.'));
    }
    body.append(err);
    chrome('Vault tools', scan ? 'Scan folder' : 'Upload document', body, el('div', { class: 'modal-actions' }, button('Cancel', null, close), submit));
  }
  function render() { if (op.busy) renderBusy(); else if (op.result) renderResult(); else renderForm(); }
  function notify() {
    if (dialog.open) return;
    toast?.remove();
    toast = el('div', { class: 'toast' }, icon(op.problem ? 'alert' : 'check', 18), el('span', {}, op.summary), el('button', { type: 'button', class: 'text-link', onclick: () => { toast.remove(); review(); } }, 'Review'), iconButton('Dismiss update', 'close', () => toast.remove()));
    document.body.append(toast);
  }
  async function begin() {
    if (op.busy) return;
    const scan = op.mode === 'scan'; op.busy = true; op.error = ''; op.result = null; op.progress = null;
    chip.hidden = false; renderBusy();
    try {
      const result = scan ? await api.scan(op.path) : await api.upload(op.file, (ratio) => { op.progress = ratio; syncProgress(); });
      op.result = result;
      const errors = asList(result.errors);
      op.problem = scan ? errors.length > 0 : result.status === 'error';
      op.summary = scan ? `Scan complete: ${fmt(result.indexed)} indexed, ${fmt(result.unchanged)} unchanged, ${fmt(result.removed)} removed${errors.length ? `, ${plural(errors.length, 'error')}` : ''}.` : `${result.path || op.file.name} — ${result.status}.`;
      op.file = null;
    } catch (error) { op.error = error.message; op.problem = true; op.summary = `${scan ? 'Scan' : 'Upload'} failed: ${error.message}`; }
    finally {
      op.busy = false; chip.hidden = true; last = op; progressBar = progressLabel = null;
      render(); announce(op.summary); notify(); onChange();
      if (dialog.open) (dialog.querySelector('[data-testid="operation-done"]') || dialog.querySelector('input'))?.focus();
    }
  }
  return { open, review, last: () => last };
}
