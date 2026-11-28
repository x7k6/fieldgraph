import { api } from './api.js';
import { el, icon, asList, sourceLink, locationLabel, plural, announce } from './dom.js';
import { pageHeader, loading, stateBox, errorBox, citationCard, linkButton } from './ui.js';

export function searchView(ctx, params) {
  const query = params.get('q')?.trim() || '';
  const input = el('input', { id: 'question', name: 'q', type: 'search', required: true, maxlength: 512, autocomplete: 'off', placeholder: 'Ask about a name, topic, or phrase in the vault…', 'data-testid': 'search-input' });
  input.value = query;
  const submit = el('button', { type: 'submit', class: 'button primary', 'data-testid': 'search-submit' }, icon('search', 16), 'Search');
  const form = el('form', { class: 'panel question-form', role: 'search', 'aria-label': 'Ask the vault', onsubmit: (e) => {
    e.preventDefault(); const q = input.value.trim();
    if (!q) { input.setCustomValidity('Enter a question or search phrase.'); input.reportValidity(); }
    else if (q === query) load(); else ctx.search(q);
  } }, el('label', { for: 'question', class: 'field-label' }, 'Research question'),
    el('div', { class: 'question-bar' }, input, submit),
    el('div', { class: 'form-hint' }, icon('vault', 14), 'Scope: indexed vault', el('span', { 'aria-hidden': true }, '·'), 'Method: extractive search'));
  input.addEventListener('input', () => input.setCustomValidity(''));
  const results = el('div', { class: 'search-results', 'data-testid': 'search-results', 'aria-label': 'Search results' });
  ctx.main.replaceChildren(pageHeader('02 / Retrieval', 'Search', 'Ask a question and trace the answer to the exact passages that support it.', ctx), form, results);
  let req;
  function ready() {
    results.replaceChildren(stateBox('quote', 'Ready for a question', 'Use a name, a phrase, or a question from your research. Matching passages appear here with links to their sources.', linkButton('Browse documents', '#/documents')));
  }
  async function load() {
    const q = input.value.trim() || query; if (!q) { ready(); return; }
    req?.abort(); const current = new AbortController(); req = current;
    results.replaceChildren(loading('Searching indexed passages…')); results.setAttribute('aria-busy', 'true');
    try {
      const data = await api.search(q, current.signal); if (current.signal.aborted) return;
      const citations = asList(data.citations);
      if (!citations.length) {
        results.replaceChildren(el('div', { 'data-testid': 'no-evidence' }, stateBox('search', 'No supporting passages', data.answer || 'The index has no evidence for this question.', linkButton('Check indexed documents', '#/documents'))));
        announce('Search complete. No supporting passages.'); return;
      }
      const text = el('p', { class: 'answer-text', 'data-testid': 'answer' });
      // Only numeric citation markers are interactive. Source-provided markup,
      // Markdown and URLs remain plain text, including in the answer itself.
      for (const part of String(data.answer || '').split(/(\[\d+\])/g)) {
        const hit = /^\[(\d+)\]$/.exec(part), c = hit && citations[Number(hit[1]) - 1];
        text.append(c ? sourceLink(c.document_id, c, { class: 'inline-cite', 'data-testid': 'answer-citation', 'aria-label': `Source ${hit[1]}: ${c.path}, ${locationLabel(c)}` }, part) : part);
      }
      const answer = el('section', { class: 'answer-panel' }, el('div', { class: 'answer-head' }, el('span', { class: 'answer-icon' }, icon('quote', 19)), el('div', {}, el('span', { class: 'micro' }, 'Extractive retrieval'), el('h2', {}, 'Cited answer'))), text);
      const sources = el('section', { class: 'evidence-panel', 'aria-labelledby': 'evidence-heading' }, el('div', { class: 'section-heading' }, el('h2', { id: 'evidence-heading' }, 'Source passages'), el('span', { class: 'num-chip' }, citations.length)), el('div', { class: 'citations-grid' }, citations.map((c, i) => citationCard(c, i))));
      results.replaceChildren(answer, sources); announce(`Answer ready with ${plural(citations.length, 'cited passage')}.`);
    } catch (error) { if (!current.signal.aborted) results.replaceChildren(errorBox('Search unavailable', error, load)); }
    finally { if (!current.signal.aborted) results.setAttribute('aria-busy', 'false'); }
  }
  query ? load() : ready();
  return { focusInput: () => input.focus(), refresh: () => { if (query && input.value.trim() === query) load(); }, destroy: () => req?.abort() };
}
