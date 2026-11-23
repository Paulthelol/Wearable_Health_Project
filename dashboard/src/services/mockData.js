// Demonstration data only. Never present these readings as real patient measurements.
const end = Date.parse('2022-01-22T18:00:00Z');
const patients = [{ id: 'DEMO001', label: 'Demo patient' }];

// Two made-up workouts (reading index ranges) so heart rate, calories and
// steps rise together. Glucose is the same as the original demo data.
const WORKOUTS = [[20, 26], [80, 85]]; // both while the patient is awake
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
      glucose: i === 38 || i === 39 ? null : Math.round(115 + 22 * Math.sin(i / 7) + 9 * Math.cos(i / 3)),
      heartRate: i === 50 ? null : Math.round((asleep ? 60 : 76) + 5 * Math.sin(i / 4) + (active ? 48 : 0)),
      calories: Math.round(((asleep ? 15 : 22) + 3 * Math.cos(i / 5) + (active ? 60 : 0)) * 10) / 10,
      steps: asleep ? 0 : Math.max(0, Math.round(90 + 80 * Math.sin(i / 3) + (active ? 700 : 0))),
    };
  });
  return { patientId, start: new Date(end - 24 * 60 * 60_000).toISOString(), end: new Date(end).toISOString(), readings, flags: activityFlags(readings) };
}

// "Live" demo readings: the 8 hours after the demo window, with a made-up
// post-meal high so the live replay has something to flag.
export async function getLive(patientId, { signal } = {}) {
  if (signal?.aborted) throw new DOMException('Aborted', 'AbortError');
  if (patientId !== 'DEMO001') throw new Error('Patient not found');
  return Array.from({ length: 32 }, (_, n) => {
    const i = n + 1;
    const time = end + i * 15 * 60_000;
    const meal = Math.max(0, 1 - Math.abs(i - 14) / 9); // peaks 3.5 h in
    const glucose = Math.round(118 + 10 * Math.sin(i / 3) + 125 * meal);
    const point = {
      time: new Date(time).toISOString(), glucose,
      heart_rate: Math.round(74 + 5 * Math.sin(i / 4)), calories: 21, steps: Math.round(60 + 50 * Math.sin(i / 2)),
    };
    return { timestamp: point.time, glucose, heartRate: point.heart_rate, calories: point.calories, steps: point.steps, source: point };
  });
}

// Mirrors POST /readings: one glucose_range flag per out-of-range reading.
export async function postReading(patientId, reading) {
  const { glucose, time } = reading.source;
  const low = glucose <= 70, high = glucose >= 180;
  const critical = glucose < 54 || glucose > 250;
  const flags = low || high ? [{
    check: 'glucose_range', start: time, end: time, severity: critical ? 'critical' : 'warning',
    details: { low: Number(low), high: Number(high), critical: Number(critical) }, value: glucose, duration_min: 5,
  }] : [];
  return { flags, ongoing: [] };
}

// Mirrors POST /analysis with a fixed example (no AI involved in demo mode).
export async function analyze(patientId, payload, { signal } = {}) {
  await new Promise(resolve => setTimeout(resolve, 700));
  if (signal?.aborted) throw new DOMException('Aborted', 'AbortError');
  const values = payload.readings.map(r => r.glucose);
  const average = Math.round(values.reduce((a, b) => a + b, 0) / values.length);
  return {
    patient_id: patientId,
    summary: `Demo example: across ${values.length} readings, glucose averaged ${average} mg/dL and ranged from ${Math.min(...values)} to ${Math.max(...values)} mg/dL.`,
    observations: [
      { category: 'Glucose', description: 'Most readings stayed within 70–180 mg/dL.', severity: 'info' },
      ...(payload.flags.length + payload.ongoing.length
        ? [{ category: 'Flags', description: `${payload.flags.length + payload.ongoing.length} flagged readings were included in this window.`, severity: 'warning' }]
        : []),
    ],
    suggestions: [
      { category: 'General wellness', suggestion: 'Keep logging meals and activity so patterns are easier to spot.', safety_note: null },
    ],
    warnings: [],
    disclaimer: 'This analysis is informational and is not a substitute for professional medical advice.',
  };
}

// The flags flagging.py's activity check sets on this data: each workout is a
// stretch of calories above the usual range. Built from the readings so the
// text always matches the chart.
function activityFlags(readings) {
  return WORKOUTS.map(([from, to]) => {
    const part = readings.slice(from, to + 1);
    const kcal = part.reduce((sum, row) => sum + row.calories, 0);
    const glucose = part.map(row => row.glucose).filter(value => value !== null);
    const hourAfter = readings.slice(to + 1, to + 5).map(row => row.glucose).filter(value => value !== null);
    return {
      check: 'activity',
      start: part[0].timestamp,
      end: part.at(-1).timestamp,
      severity: 'info',
      message: `High activity for ${part.length * 15} min (${Math.round(kcal)} kcal); glucose ${glucose[0]} -> ${glucose.at(-1)} mg/dL`
        + (hourAfter.length ? `, lowest ${Math.min(...hourAfter)} in the hour after` : ''),
    };
  });
}
