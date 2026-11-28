import { idSegment } from './dom.js';

function message(data, status) {
  const detail = data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map((d) => d?.msg).filter(Boolean).join(' · ') || `Request failed (${status}).`;
  return status >= 500 ? 'The local index could not complete this request. Check that the API is running, then retry.' : `Request failed (${status}).`;
}

async function request(route, init = {}) {
  let response;
  try { response = await fetch(`/api/${route}`, { headers: { Accept: 'application/json', ...init.headers }, cache: 'no-store', ...init }); }
  catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new Error('Cannot reach the local API. Check the connection and retry.');
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(message(data, response.status));
  if (!data || typeof data !== 'object') throw new Error('The local API did not return index data.');
  return data;
}

export const api = {
  status: (signal) => request('status', { signal }),
  graph: (signal) => request('graph?limit=48', { signal }),
  node: (id, signal, depth = 1) => request(`graph/nodes/${idSegment(id)}?${new URLSearchParams({ depth, limit: '60' })}`, { signal }),
  documents: (offset, limit, signal) => request(`documents?${new URLSearchParams({ limit, offset })}`, { signal }),
  document(id, signal, { chunk, offset, limit } = {}) {
    const params = new URLSearchParams();
    if (chunk != null && chunk !== '') params.set('chunk', String(chunk));
    if (offset != null) params.set('offset', String(offset));
    if (limit != null) params.set('limit', String(limit));
    return request(`documents/${idSegment(id)}${params.size ? `?${params}` : ''}`, { signal });
  },
  search: (q, signal) => request(`search?${new URLSearchParams({ q, limit: '5' })}`, { signal }),
  scan: (path) => request('scan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path }) }),
  upload(file, progress) {
    return new Promise((resolve, reject) => {
      const data = new FormData();
      data.append('file', file);
      const xhr = new XMLHttpRequest();
      xhr.open('POST', '/api/upload');
      xhr.setRequestHeader('Accept', 'application/json');
      xhr.responseType = 'json';
      xhr.upload.onprogress = (e) => progress(e.lengthComputable && e.total ? e.loaded / e.total : null);
      xhr.upload.onload = () => progress(1);
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300 && xhr.response && typeof xhr.response === 'object') resolve(xhr.response);
        else reject(new Error(message(xhr.response, xhr.status)));
      };
      xhr.onerror = () => reject(new Error('Upload interrupted. Check the local API connection and retry.'));
      xhr.send(data);
    });
  },
};
