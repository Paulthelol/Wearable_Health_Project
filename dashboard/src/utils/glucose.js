import { METRIC_KEYS } from './metrics.js';

export const fmtTime = ms => new Date(ms).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
export const fmtDate = ms => new Date(ms).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
export const fmtDay = ms => new Date(ms).toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' });
export const whole = value => Number.isFinite(value) ? Math.round(value).toLocaleString() : '—';

const toNumber = raw => {
  const value = raw === null || raw === undefined || raw === '' ? null : Number(raw);
  return value !== null && Number.isFinite(value) ? value : null;
};

// API timestamps should include a timezone offset or Z. The mock uses explicit UTC.
export function normalizeReadings(readings) {
  return readings.map(row => {
    const time = Date.parse(row.timestamp);
    const metrics = Object.fromEntries(METRIC_KEYS.map(key => [key, toNumber(row[key])]));
    return { time, glucose: toNumber(row.glucose), ...metrics };
  }).filter(row => Number.isFinite(row.time)).sort((a, b) => a.time - b.time);
}
export function summarize(readings, start, end) {
  const points = readings.filter(row => row.time >= start && row.time <= end);
  const valid = points.filter(row => row.glucose !== null);
  const latest = valid.at(-1) ?? null;
  if (!latest) return { points, valid, latest, average: null, inRange: null, count: 0, below: 0, inside: 0, above: 0 };
  const values = valid.map(row => row.glucose);
  const below = values.filter(v => v < 70).length;
  const above = values.filter(v => v > 180).length;
  const inside = values.length - below - above;
  return {
    points, valid, latest, below, inside, above,
    average: values.reduce((a, b) => a + b, 0) / values.length,
    inRange: 100 * inside / values.length,
    count: values.length
  };
}
