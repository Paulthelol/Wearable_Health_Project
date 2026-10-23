// All backend integration lives here. Set VITE_DATA_SOURCE=api when your backend is ready.
import * as mock from './mockData.js';
const mode = import.meta.env.VITE_DATA_SOURCE || 'mock';
const base = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/$/, '');
async function request(path, { signal } = {}) {
  const response = await fetch(`${base}${path}`, { signal, credentials: 'same-origin' });
  if (!response.ok) throw new Error(`API request failed (${response.status})`);
  return response.json();
}
export const dataService = mode === 'api' ? {
  listPatients: ({ signal } = {}) => request('/patients', { signal }),
  getGlucose: (id, { signal } = {}) => request(`/patients/${encodeURIComponent(id)}/glucose?hours=24`, { signal })
} : mock;
export const isDemo = mode !== 'api';
