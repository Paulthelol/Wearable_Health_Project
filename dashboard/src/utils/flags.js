import { fmtDay, fmtTime } from './glucose.js';

// Flags come from the flagging algorithm (flagging.py): a stretch of time worth
// pointing out, with a severity and a plain-language message.
export const SEVERITIES = {
  critical: { label: 'Critical', rank: 3 },
  warning: { label: 'Warning', rank: 2 },
  info: { label: 'Info', rank: 1 },
};
export const SEVERITY_ORDER = ['critical', 'warning', 'info'];

// flagging.py's INFO / WARNING / CRITICAL constants, in case the API sends numbers.
const SEVERITY_BY_NUMBER = { 1: 'info', 2: 'warning', 3: 'critical' };

const CHECK_LABELS = {
  glucose_range: 'Glucose range',
  time_out_of_range: 'Time out of range',
  fasting_glucose: 'Fasting glucose',
  postprandial_spikes: 'After-meal spike',
  rapid_change: 'Rapid glucose change',
  cardiovascular: 'Heart rate',
  activity: 'Activity',
  insulin_timing: 'Insulin timing',
  insulin_resistance: 'Insulin resistance',
};

export const checkLabel = check =>
  CHECK_LABELS[check] || (check ? check.charAt(0).toUpperCase() + check.slice(1).replace(/_/g, ' ') : 'Flag');

function normalizeFlag(raw) {
  const start = Date.parse(raw?.start);
  if (!Number.isFinite(start)) return null;
  const parsedEnd = raw.end == null ? start : Date.parse(raw.end);
  const end = Number.isFinite(parsedEnd) ? Math.max(start, parsedEnd) : start;
  const name = typeof raw.severity === 'number' ? SEVERITY_BY_NUMBER[raw.severity] : String(raw.severity || '').toLowerCase();
  return {
    check: raw.check || '',
    start,
    end,
    title: raw.title,
    id: [raw.check, start, raw.kind ?? raw.title, raw.id].join('|'),
    severity: SEVERITIES[name] ? name : 'info',
    message: raw.message || '',
  };
}

// Flags that overlap [start, end], oldest first, numbered so the list and the
// chart markers can refer to each other.
export function flagsInWindow(flags, start, end) {
  return (flags || [])
    .map(normalizeFlag)
    .filter(flag => flag && flag.end >= start && flag.start <= end)
    .sort((a, b) => a.start - b.start || SEVERITIES[b.severity].rank - SEVERITIES[a.severity].rank)
    .map((flag, i) => ({ ...flag, number: i + 1 }));
}

export function flagTimeText(flag, windowStart, windowEnd) {
  const sameDay = (a, b) => new Date(a).toDateString() === new Date(b).toDateString();
  const start = sameDay(windowStart, windowEnd) && sameDay(flag.start, flag.end)
    ? fmtTime(flag.start) : `${fmtDay(flag.start)} · ${fmtTime(flag.start)}`;
  if (flag.end === flag.start) return start;
  const end = sameDay(flag.start, flag.end) ? fmtTime(flag.end) : `${fmtDay(flag.end)} · ${fmtTime(flag.end)}`;
  return `${start} – ${end}`;
}
