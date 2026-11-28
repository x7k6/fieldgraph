import { test, expect } from '@playwright/test';

function indexFixture() {
  const docs = [{ id: 'd:ledger', title: 'Gauge ledger', path: 'field/gauge.pdf', status: 'indexed', kind: 'pdf', chunk_count: 1 }, { id: 'd:survey', title: 'March survey', path: 'notes/survey.md', status: 'indexed', kind: 'md', chunk_count: 1 }];
  const labels = ['Alder Creek', 'Juniper Basin', 'Solstice Weir', 'Reed Marsh', 'Gauge datum', 'Reference mark', 'Discharge', 'Spring survey'];
  const nodes = [...docs.map((d) => ({ id: d.id, type: 'document', label: d.title })), ...labels.map((label, i) => ({ id: `e:${i}`, type: 'entity', label }))];
  const edges = [[0, 2], [0, 3], [0, 4], [0, 5], [1, 2], [1, 5], [1, 6], [1, 7], [2, 6], [3, 8], [5, 9]].map(([a, b]) => ({ source: nodes[a].id, target: nodes[b].id, type: 'mentions', weight: 1 }));
  const passage = { document_id: docs[0].id, path: docs[0].path, chunk_id: 'c:42', text: 'Gauge reference\nLiteral <i>datum</i>: 417 metres.\nMarch survey', page: 3, line_start: 7, line_end: 9 };
  return { docs, nodes, edges, passage, activity: [], depths: [], scans: [], uploads: [], readerRequests: [], offline: false, late: false };
}

async function serve(page, f) {
  await page.route('**/api/**', async (route) => {
    const u = new URL(route.request().url()), path = u.pathname.slice(4), json = (data, status = 200) => route.fulfill({ status, json: data });
    if (f.offline) return json({ detail: 'The local index is unavailable.' }, 503);
    if (path === '/status') return json({ counts: { documents: f.docs.length, chunks: f.docs.length, nodes: f.nodes.length, edges: f.edges.length, errors: 0 }, watch: { enabled: true, interval_seconds: 4 }, activity: f.activity });
    if (path === '/graph') return json({ nodes: f.nodes, edges: f.edges });
    if (path.startsWith('/graph/nodes/')) {
      const id = decodeURIComponent(path.slice(13)); f.depths.push(Number(u.searchParams.get('depth')));
      return json({ node: f.nodes.find((n) => n.id === id), nodes: f.nodes, edges: f.edges, documents: f.docs, citations: [f.passage] });
    }
    if (path === '/search') {
      const q = u.searchParams.get('q');
      return json(q.includes('unmatched') ? { query: q, answer: 'No indexed evidence was found for this query.', citations: [] } : { query: q, answer: 'Literal <i>datum</i>: 417 metres. [1]', citations: [f.late ? f.passage : { ...f.passage, text: 'Literal <i>datum</i>: 417 metres.', line_start: 8, line_end: 8 }] });
    }
    if (path === '/documents') return json({ documents: f.docs, total: f.docs.length });
    if (path.startsWith('/documents/')) {
      const doc = f.docs.find((d) => d.id === decodeURIComponent(path.slice(11)));
      if (!doc) return json({ detail: 'Document not found.' }, 404);
      f.readerRequests.push(u.search);
      const items = f.late ? [...Array.from({ length: 100 }, (_, i) => ({ ...f.passage, chunk_id: `early:${i}`, text: `Reading ${i + 1}`, line_start: i + 1, line_end: i + 1 })), f.passage] : [f.passage];
      const limit = Number(u.searchParams.get('limit') || 100), anchor = items.findIndex((c) => c.chunk_id === u.searchParams.get('chunk'));
      const offset = anchor >= 0 ? Math.floor(anchor / limit) * limit : Number(u.searchParams.get('offset') || 0);
      return json({ ...doc, citations: items.slice(offset, offset + limit), citations_offset: offset, citations_limit: limit, citations_truncated: items.length > limit });
    }
    if (path === '/upload') {
      f.uploads.push(route.request().postDataBuffer().toString());
      if (f.gate) await f.gate;
      const d = { id: 'd:new', title: 'New record', path: 'uploads/new.md', status: 'indexed', kind: 'md', chunk_count: 1 };
      f.docs.push(d); f.nodes.push({ id: d.id, label: d.title, type: 'document' });
      f.activity.unshift({ path: d.path, status: 'indexed', timestamp: '2025-05-01T10:00:00Z' }); return json(d);
    }
    if (path === '/scan') {
      f.scans.push(route.request().postDataJSON());
      if (f.scans.at(-1).path === 'missing') return json({ detail: 'No such folder.' }, 404);
      return json({ indexed: 1, unchanged: 4, removed: 0, errors: [{ path: 'field/blank.pdf', message: 'Unreadable file.' }] });
    }
    return json({ detail: 'Unknown test endpoint.' }, 404);
  });
}

test('the first view is a manipulable map with keyboard navigation, traversal, and sources', async ({ page }) => {
  const f = indexFixture(); await serve(page, f); await page.goto('/');
  const selected = page.getByTestId('selected-node'), shape = page.getByRole('button', { name: 'Document: Gauge ledger' });
  await expect(page.getByTestId('graph-node')).toHaveCount(f.nodes.length);
  await shape.click(); await expect(selected).toHaveText('Gauge ledger');
  await shape.press('ArrowRight'); await page.keyboard.press('Enter'); await expect(selected).toHaveText('March survey');
  const original = await shape.getAttribute('transform');
  await page.getByTestId('zoom-in').click(); await expect(page.getByTestId('zoom-level')).toHaveText('125%');
  await page.getByTestId('zoom-fit').click(); await expect(page.getByTestId('zoom-level')).toHaveText('100%');
  const bbox = await page.getByTestId('graph-svg').boundingBox();
  await page.mouse.move(bbox.x + 12, bbox.y + 48); await page.mouse.down(); await page.mouse.move(bbox.x + 51, bbox.y + 62, { steps: 4 }); await page.mouse.up();
  await expect(shape).not.toHaveAttribute('transform', original);
  await page.getByTestId('zoom-fit').click();
  const center = await shape.locator('.node-shape').boundingBox();
  await page.mouse.move(center.x + center.width / 2, center.y + center.height / 2); await page.mouse.down();
  await page.mouse.move(center.x + 43, center.y + 28, { steps: 6 }); await expect(shape).not.toHaveAttribute('transform', original); await page.mouse.up();
  await page.getByTestId('list-view').click(); await page.getByLabel('Filter visible nodes').fill('Weir');
  await page.getByTestId('node-list').getByRole('button', { name: /Solstice Weir/ }).click(); await expect(selected).toHaveText('Solstice Weir');
  await page.getByLabel('Neighborhood depth').selectOption('2'); await expect.poll(() => f.depths).toContain(2);
  await page.getByRole('button', { name: 'Focus map' }).click(); await expect(page.getByText('Neighborhood: Solstice Weir')).toBeVisible();
  await page.getByTestId('source-link').first().click(); await expect(page.getByTestId('cited-passage')).toContainText('Page 3');
  await expect(page.getByTestId('document-path')).toHaveText('field/gauge.pdf');
});

test('extractive references open exact source coordinates; markup stays text', async ({ page }) => {
  const f = indexFixture(); await serve(page, f); await page.goto('/'); await page.keyboard.press('/');
  await expect(page.getByTestId('search-input')).toBeFocused();
  await page.getByTestId('search-input').fill('What is the datum?'); await page.getByTestId('search-submit').click();
  await expect(page.getByTestId('answer')).toContainText('<i>datum</i>'); await expect(page.getByTestId('answer').locator('i')).toHaveCount(0);
  await page.getByTestId('answer-citation').click(); await expect(page).toHaveURL(/chunk=c%3A42.*page=3.*line_start=8/);
  const cited = page.getByTestId('cited-passage'); await expect(cited).toContainText('Page 3 · Line 8'); await expect(cited.locator('mark')).toHaveText('Literal <i>datum</i>: 417 metres.');
  await page.reload(); await expect(cited).toBeVisible();
  await page.getByRole('link', { name: 'Back to search' }).click(); await expect(page.getByTestId('search-input')).toHaveValue('What is the datum?');
  await page.getByTestId('search-input').fill('something unmatched'); await page.getByTestId('search-submit').click();
  await expect(page.getByTestId('no-evidence')).toBeVisible(); await expect(page.getByTestId('answer-citation')).toHaveCount(0);
});

test('late citations survive reload and paged browsing preserves numbering and return navigation', async ({ page }) => {
  const f = indexFixture(); f.late = true; f.docs[0].chunk_count = 101; await serve(page, f); await page.goto('/#/search?q=datum');
  await page.getByTestId('source-link').first().click(); await page.reload();
  await expect(page.getByTestId('cited-passage')).toContainText(f.passage.text);
  await expect(page.getByTestId('cited-passage')).toContainText('Cited passage 101');
  expect(f.readerRequests.at(-1)).toContain('chunk=c%3A42');
  await page.getByTestId('passages-previous').click(); await expect(page.getByTestId('document-passage').first()).toContainText('Passage 01');
  await page.getByTestId('passages-next').click(); await expect(page.getByTestId('document-passage').first()).toContainText('Passage 101');
  await expect(page.getByTestId('passages-next')).toBeDisabled(); await expect(page.getByTestId('passage-pagination')).toContainText('101–101 of 101');
  await page.getByRole('link', { name: 'Back to search' }).click(); await expect(page.getByTestId('search-input')).toHaveValue('datum');
  await page.goto('/#/documents/d%3Aledger?chunk=removed&line_start=8');
  await expect(page.getByTestId('citation-unavailable')).toBeVisible(); await expect(page.getByTestId('cited-passage')).toHaveCount(0);
  await page.goto('/#/documents/d%3Aledger'); await expect(page.getByTestId('document-passage').first()).toBeVisible(); expect(f.readerRequests.at(-1)).toBe('');
});

test('uploads report real progress and refresh counts; scoped scans distinguish failed files', async ({ page }) => {
  const f = indexFixture(); let release; f.gate = new Promise((done) => { release = done; }); await serve(page, f); await page.goto('/');
  await page.getByTestId('open-upload').click(); await page.getByTestId('upload-input').setInputFiles({ name: 'new.md', mimeType: 'text/markdown', buffer: Buffer.from('A field note.') });
  await page.getByTestId('upload-submit').click(); await expect(page.getByTestId('operation-progress')).toBeVisible();
  await page.getByRole('button', { name: 'Continue in background' }).click(); await expect(page.getByRole('dialog')).toHaveCount(0);
  release(); await page.getByRole('button', { name: 'Review' }).click(); await expect(page.getByTestId('operation-result')).toContainText('uploads/new.md');
  expect(f.uploads[0]).toContain('name="file"; filename="new.md"'); await page.getByTestId('operation-done').click();
  await expect(page.getByTestId('count-documents')).toHaveText('3');
  await page.getByTestId('open-scan').click(); const scope = page.getByTestId('scan-path'); await expect(scope).toHaveValue('.');
  await scope.fill('../elsewhere'); await page.getByTestId('scan-submit').click(); await expect(page.getByTestId('operation-error')).toContainText('inside the vault'); expect(f.scans).toHaveLength(0);
  await scope.fill('missing'); await page.getByTestId('scan-submit').click(); await expect(page.getByTestId('operation-error')).toContainText('No such folder');
  await scope.fill('field'); await page.getByTestId('scan-submit').click(); await expect(page.getByTestId('operation-result')).toContainText('field/blank.pdf'); expect(f.scans.at(-1)).toEqual({ path: 'field' });
  await page.getByTestId('operation-done').click(); await page.getByTestId('nav-activity').click(); await expect(page.getByTestId('activity-list')).toContainText('uploads/new.md');
});

test('offline retry and empty states remain usable on a narrow phone', async ({ page }) => {
  const f = indexFixture(); f.offline = true; await serve(page, f); await page.setViewportSize({ width: 320, height: 720 }); await page.goto('/');
  await expect(page.getByTestId('connection-status')).toHaveText('Index offline'); await expect(page.getByTestId('graph-canvas')).toContainText('Cannot load network');
  f.offline = false; f.nodes.length = 0; f.edges.length = 0; f.docs.length = 0;
  await page.getByTestId('graph-canvas').getByRole('button', { name: 'Retry' }).click(); await expect(page.getByTestId('graph-canvas')).toContainText('No network yet');
  for (const nav of ['nav-search', 'nav-documents', 'nav-activity', 'nav-graph']) {
    await page.getByTestId(nav).click(); await expect(page.locator('h1')).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
  await page.getByTestId('open-scan').click(); await expect(page.getByTestId('scan-path')).toBeVisible(); await page.keyboard.press('Escape'); await expect(page.getByRole('dialog')).toHaveCount(0);
});
