// Demonstration data only. Never present these readings as real patient measurements.
const end = Date.parse('2022-01-22T18:00:00Z');
const patients = [{ id: 'DEMO001', label: 'Demo patient' }];
export async function listPatients() { return patients; }
export async function getGlucose(patientId, { signal } = {}) {
  if (signal?.aborted) throw new DOMException('Aborted', 'AbortError');
  if (patientId !== 'DEMO001') throw new Error('Patient not found');
  const readings = Array.from({ length: 97 }, (_, i) => ({
    timestamp: new Date(end - (96 - i) * 15 * 60_000).toISOString(),
    glucose: i === 38 || i === 39 ? null : Math.round(115 + 22 * Math.sin(i / 7) + 9 * Math.cos(i / 3))
  }));
  return { patientId, start: new Date(end - 24 * 60 * 60_000).toISOString(), end: new Date(end).toISOString(), readings };
}
