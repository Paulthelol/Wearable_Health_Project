// Flags come from the flagging algorithm (flagging.py): a stretch of time worth
// pointing out, with a severity and a plain-language message.
export const SEVERITIES = {
  critical: { label: 'Critical', color: '#c92a2a', rank: 3 },
  warning: { label: 'Warning', color: '#c76b00', rank: 2 },
  info: { label: 'Info', color: '#4f6478', rank: 1 },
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

export function countBySeverity(flags) {
  const counts = { critical: 0, warning: 0, info: 0 };
  flags.forEach(flag => { counts[flag.severity] += 1; });
  return counts;
}

const fmtDayTime = ms => new Date(ms).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
const fmtClock = ms => new Date(ms).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });

// "Jan 21, 6:00 PM – 7:30 PM", or one time for a flag at a single reading.
export function flagTimeText(flag) {
  if (flag.end === flag.start) return fmtDayTime(flag.start);
  const sameDay = new Date(flag.start).toDateString() === new Date(flag.end).toDateString();
  return `${fmtDayTime(flag.start)} – ${sameDay ? fmtClock(flag.end) : fmtDayTime(flag.end)}`;
}
