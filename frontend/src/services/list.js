import api from './api';

// Dashboard filters and totals need all pages. Keep API calls on the configured
// origin, even when Django returns an absolute next link behind the Vite proxy.
export async function listAll(path) {
  const rows = [];
  for (let page = 1; ; page++) {
    const { data } = await api.get(path, { params: { page, page_size: 50 } });
    if (Array.isArray(data)) return data;
    if (!Array.isArray(data.results)) throw new Error('Unexpected list response');
    rows.push(...data.results);
    if (!data.next || !data.results.length || rows.length >= data.count) return rows;
  }
}
