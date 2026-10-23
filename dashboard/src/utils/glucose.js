export const DAY_MS = 24 * 60 * 60 * 1000;
export const fmtTime = ms => new Date(ms).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
export const fmtDate = ms => new Date(ms).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });

// API timestamps should include a timezone offset or Z. The mock uses explicit UTC.
export function normalizeReadings(readings) {
  return readings.map(row => {
    const time = Date.parse(row.timestamp);
    const raw = row.glucose;
    const glucose = raw === null || raw === undefined || raw === '' ? null : Number(raw);
    return { time, glucose: glucose !== null && Number.isFinite(glucose) ? glucose : null };
  }).filter(row => Number.isFinite(row.time)).sort((a, b) => a.time - b.time);
}
export function summarize(readings, start, end) {
  const points = normalizeReadings(readings).filter(row => row.time >= start && row.time <= end);
  const valid = points.filter(row => row.glucose !== null);
  if (!valid.length) return { points, latest: null, average: null, inRange: null, count: 0 };
  const values = valid.map(row => row.glucose);
  return {
    points, latest: values.at(-1),
    average: values.reduce((a, b) => a + b, 0) / values.length,
    inRange: 100 * values.filter(v => v >= 70 && v <= 180).length / values.length,
    count: values.length
  };
}
