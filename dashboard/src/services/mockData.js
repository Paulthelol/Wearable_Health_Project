import { whole } from '../utils/glucose.js';

const minute = 60_000;
const end = new Date(2026, 10, 30, 14, 30).getTime();
const patients = ['HUPA0001P', 'HUPA0002P'].map(id => ({ id }));
const recentGlucose = [105, 112, 125, 141, 159, 185, 203, 216, 194, 166, 143, 126, 110,
  86, 65, 62, 81, 104, 118, 133, 159, 171, 163, 155, 148];

function reading(patientId, stamp, glucose, seed) {
  const timestamp = new Date(stamp).toISOString();
  const activity = seed >= 16 && seed <= 20;
  const offset = patientId === patients[0].id ? 0 : 9;
  const source = {
    time: timestamp,
    glucose: glucose === null ? null : glucose + offset,
    heart_rate: Math.round(69 + 7 * Math.sin(seed / 4) + (activity ? 25 : 0)),
    steps: activity ? 149 + (seed % 4) * 59 : Math.max(0, (seed * 42) % 95 - 29),
    calories: activity ? 42 + seed % 5 : 14 + Math.abs(seed % 8),
  };
  return {
    timestamp, glucose: source.glucose, heartRate: source.heart_rate,
    steps: source.steps, calories: source.calories, source,
  };
}

export async function listPatients() {
  return patients;
}

export async function getGlucose(patientId) {
  const older = Array.from({ length: 72 }, (_, i) => {
    const value = Math.round(127 + 27 * Math.sin(i / 5.4) + 13 * Math.cos(i / 2.4));
    return reading(patientId, end - (96 - i) * 15 * minute, i === 48 || i === 49 ? null : value, i - 72);
  });
  const recent = recentGlucose.map((glucose, i) => reading(patientId, end - (24 - i) * 15 * minute, glucose, i));
  const flag = (from, to, check, severity, title, message) => ({
    start: recent[from].timestamp, end: recent[to].timestamp, check, severity, title, message,
  });
  const flags = [
    flag(5, 8, 'glucose_range', 'warning', 'High glucose', 'Peak of ' + recent[7].glucose + ' mg/dL across 45 min.'),
    ...(patientId === patients[0].id ? [
      flag(14, 15, 'glucose_range', 'warning', 'Low glucose', 'Lowest reading of 62 mg/dL across 15 min.'),
    ] : []),
    flag(17, 19, 'activity', 'info', 'Activity increase', 'Wearable activity rose during this interval.'),
  ];
  return {
    patientId, start: older[0].timestamp, end: recent.at(-1).timestamp,
    readings: [...older, ...recent], flags,
  };
}

export async function getLive(patientId) {
  return [142, 130, 119, 110, 118, 126, 142, 156].map((glucose, i) =>
    reading(patientId, end + (i + 1) * 15 * minute, glucose, i + 25)
  );
}

// Synthetic forecast for the interactive sample. Recorded forecasts come from the API.
export function samplePrediction(patientId, latest) {
  return {
    patient_id: patientId,
    based_on_time: new Date(latest.time).toISOString(),
    prediction_time: new Date(latest.time + 30 * minute).toISOString(),
    horizon_minutes: 30,
    predicted_glucose: latest.glucose - 14,
  };
}

export async function postReading(patientId, point) {
  const { glucose, time } = point.source;
  const low = glucose <= 70;
  const high = glucose >= 180;
  const critical = glucose < 54 || glucose > 250;
  const flags = low || high ? [{
    check: 'glucose_range', start: time, end: time, severity: critical ? 'critical' : 'warning',
    details: { low: Number(low), high: Number(high), critical: Number(critical) }, value: glucose, duration_min: 5,
  }] : [];
  return { flags, ongoing: [] };
}

export async function analyze(patientId, payload, { basedOn } = {}) {
  const values = payload.readings.map(point => point.glucose);
  const average = values.reduce((total, value) => total + value, 0) / values.length;
  const inRange = values.filter(value => value >= 70 && value <= 180).length;
  return {
    patient_id: patientId,
    summary: 'Across ' + values.length + ' sample readings, glucose averaged ' + whole(average) +
      ' mg/dL and ranged from ' + whole(Math.min(...values)) + ' to ' + whole(Math.max(...values)) + ' mg/dL.',
    observations: [
      {
        category: 'Glucose',
        description: inRange + ' of ' + values.length + ' readings were between 70 and 180 mg/dL.',
        severity: 'info',
      },
      ...(basedOn?.flags ? [{
        category: 'Flags',
        description: basedOn.flags + (basedOn.flags === 1 ? ' flagged period was' : ' flagged periods were') +
          ' included in this window.',
        severity: 'warning',
      }] : []),
    ],
    suggestions: [{
      category: 'General wellness',
      suggestion: 'Keep logging meals and activity so patterns are easier to spot.',
    }],
    warnings: [],
    disclaimer: 'This analysis is informational and is not a substitute for professional medical advice.',
  };
}
