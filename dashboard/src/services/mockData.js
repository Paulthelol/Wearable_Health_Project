// Demonstration data only. Never present these readings as real patient measurements.
const end = Date.parse('2022-01-22T18:00:00Z');
const patients = [{ id: 'DEMO001', label: 'Demo patient' }];

// Two made-up workouts (reading index ranges) so heart rate, calories and
// steps rise together and glucose dips a little.
const WORKOUTS = [[20, 26], [64, 69]];
const exercising = i => WORKOUTS.some(([from, to]) => i >= from && i <= to);

export async function listPatients() { return patients; }
export async function getGlucose(patientId, { signal } = {}) {
  if (signal?.aborted) throw new DOMException('Aborted', 'AbortError');
  if (patientId !== 'DEMO001') throw new Error('Patient not found');
  const readings = Array.from({ length: 97 }, (_, i) => {
    const time = end - (96 - i) * 15 * 60_000;
    const active = exercising(i);
    const asleep = new Date(time).getUTCHours() >= 5 && new Date(time).getUTCHours() < 13; // demo patient's night (UTC)
    return {
      timestamp: new Date(time).toISOString(),
      glucose: i === 38 || i === 39 ? null : Math.round(115 + 22 * Math.sin(i / 7) + 9 * Math.cos(i / 3) - (active ? 18 : 0)),
      heartRate: i === 50 ? null : Math.round((asleep ? 60 : 76) + 5 * Math.sin(i / 4) + (active ? 48 : 0)),
      calories: Math.round(((asleep ? 15 : 22) + 3 * Math.cos(i / 5) + (active ? 95 : 0)) * 10) / 10,
      steps: asleep ? 0 : Math.max(0, Math.round(180 + 160 * Math.sin(i / 3) + (active ? 1900 : 0))),
    };
  });
  return { patientId, start: new Date(end - 24 * 60 * 60_000).toISOString(), end: new Date(end).toISOString(), readings };
}
