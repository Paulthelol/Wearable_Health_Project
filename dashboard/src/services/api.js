// Data source adapters. VITE_DATA_SOURCE defines the initial selection.
import * as mock from './mockData.js';

export const defaultSource = import.meta.env.VITE_DATA_SOURCE === 'api' ? 'api' : 'mock';
const base = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/$/, '');

// The backend has no "list patients" endpoint yet, so the dashboard offers the
// patients whose files are in datasets/processedData. Override with a
// comma-separated VITE_PATIENT_IDS.
const DEFAULT_PATIENT_IDS = [
  'HUPA0001P', 'HUPA0002P', 'HUPA0003P', 'HUPA0004P', 'HUPA0005P', 'HUPA0006P', 'HUPA0007P',
  'HUPA0009P', 'HUPA0010P', 'HUPA0011P', 'HUPA0014P', 'HUPA0015P', 'HUPA0016P', 'HUPA0017P',
  'HUPA0018P', 'HUPA0019P', 'HUPA0020P', 'HUPA0021P', 'HUPA0022P', 'HUPA0023P', 'HUPA0024P',
  'HUPA0025P', 'HUPA0026P', 'HUPA0027P', 'HUPA0028P',
];
const patientIds = (import.meta.env.VITE_PATIENT_IDS || '')
  .split(',').map(id => id.trim()).filter(Boolean);

const ERROR_TEXT = {
  404: 'No data for this patient on the server.',
  422: 'The server rejected the request (invalid data).',
  502: 'The AI service returned an error. Try again in a moment.',
};

async function request(path, { signal, method = 'GET', body } = {}) {
  let response;
  try {
    response = await fetch(`${base}${path}`, {
      signal,
      method,
      credentials: 'same-origin',
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new Error('Could not reach the API server. Is it running?');
  }
  if (!response.ok) {
    const error = new Error(ERROR_TEXT[response.status] || `API request failed (${response.status})`);
    error.status = response.status;
    throw error;
  }
  return response.json();
}

const patientPath = id => `/v1/patients/${encodeURIComponent(id)}`;

// The API's HealthDataPoint (snake_case) -> the dashboard's reading shape.
// `timestamp` keeps the API's own time string, and `source` the whole point,
// so readings can be sent back to the API unchanged.
const toReading = point => ({
  timestamp: point.time,
  glucose: point.glucose,
  heartRate: point.heart_rate ?? null,
  calories: point.calories ?? null,
  steps: point.steps ?? null,
  source: point,
});

const api = {
  async listPatients() {
    return (patientIds.length ? patientIds : DEFAULT_PATIENT_IDS).map(id => ({ id, label: id }));
  },

  // GET /v1/patients/{id}/history: the most recent 24 hours the server has.
  async getGlucose(id, { signal } = {}) {
    const readings = (await request(`${patientPath(id)}/history`, { signal })).map(toReading);
    return {
      patientId: id,
      start: readings[0]?.timestamp ?? null,
      end: readings.at(-1)?.timestamp ?? null,
      readings,
      flags: [],
    };
  },

  // GET /v1/patients/{id}/live: newer readings, played back one at a time.
  async getLive(id, { signal } = {}) {
    return (await request(`${patientPath(id)}/live`, { signal })).map(toReading);
  },

  // POST /v1/patients/{id}/readings: sends one reading; returns the flags it
  // finalized ("flags") and the events still in progress ("ongoing").
  postReading: (id, reading, { signal } = {}) =>
    request(`${patientPath(id)}/readings`, { signal, method: 'POST', body: reading.source }),

  getPrediction: (id, { signal } = {}) =>
    request(`${patientPath(id)}/prediction`, { signal }),

  // POST /v1/patients/{id}/analysis: Gemini summary of readings + flags.
  async analyze(id, payload, { signal } = {}) {
    try {
      return await request(`${patientPath(id)}/analysis`, { signal, method: 'POST', body: payload });
    } catch (error) {
      if (error.status === 503) {
        throw new Error('AI analysis is not available: the server has no Gemini API key configured.');
      }
      throw error;
    }
  },
};

export const dataSources = { api, mock };
