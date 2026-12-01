// Flags from the API (POST /readings) carry numbers, not sentences:
//   { check, start, end, severity, details: { low: 1, high: 0, ... }, value, duration_min }
// This turns them into the dashboard's flag shape ({ check, start, end,
// severity, message }) and merges back-to-back flags for the same thing
// (glucose_range sets one flag per reading) into one event.

const SEVERITY_RANK = { info: 1, warning: 2, critical: 3 };
const MERGE_GAP_MS = 30 * 60_000; // flags this close together count as one event

const round = value => (value == null || !Number.isFinite(Number(value)) ? null : Math.round(Number(value)));

function durationText(ms) {
  const minutes = Math.round(ms / 60_000);
  if (minutes < 60) return `${minutes} min`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h} h ${m} min` : `${h} h`;
}

// What a flag is about, beyond its check. Flags only merge when this matches,
// so a high is never merged into a low. These details only make an event more
// serious, so they don't stop a merge (they're combined instead).
const SEVERITY_DETAILS = new Set(['critical', 'very_fast', 'heading_low', 'during_low_glucose', 'recent_bolus', 'glucose_falling', 'low_risk']);
function kindOf(flag) {
  const d = flag.details || {};
  return Object.keys(d).filter(key => !SEVERITY_DETAILS.has(key) && d[key] === 1).sort().join('+');
}

// Lowest value for "low"/"falling" kinds, highest for everything else.
const keepsLowest = flag => {
  const d = flag.details || {};
  return d.low === 1 || d.falling === 1 || d.low_after_bolus === 1;
};

function describe(flag) {
  const d = flag.details || {};
  const value = round(flag.value);
  const span = flag.endMs - flag.startMs;
  const forHowLong = span > 0 ? ` for ${durationText(span)}` : '';

  switch (flag.check) {
    case 'glucose_range':
      if (d.low) return span > 0 ? `Low glucose${forHowLong}, down to ${value} mg/dL` : `Low glucose reading of ${value} mg/dL`;
      return span > 0 ? `High glucose${forHowLong}, up to ${value} mg/dL` : `High glucose reading of ${value} mg/dL`;
    case 'time_out_of_range':
      return `Outside 70–180 mg/dL for about ${durationText((value || 0) * 60_000)} that day`
        + (d.within_targets ? ' (within the daily targets)' : ' (missed a daily target)');
    case 'fasting_glucose':
      return `Fasting glucose around ${value} mg/dL, ${d.high ? 'above' : 'below'} the 80–130 mg/dL target`;
    case 'postprandial_spikes':
      return `Glucose rose ${value} mg/dL after a meal` + (d.no_bolus_near_meal ? ', with no insulin logged near the meal' : '');
    case 'rapid_change':
      return `Glucose ${d.falling ? 'falling' : 'rising'} quickly${forHowLong}`
        + (flag.value != null ? ` (up to ${Math.abs(Number(flag.value)).toFixed(1)} mg/dL per min)` : '')
        + (d.heading_low ? ', heading low' : '');
    case 'cardiovascular':
      return `Heart rate up to ${value} bpm while resting` + (d.during_low_glucose ? ', during low glucose' : '');
    case 'activity':
      if (d.low_activity_day) return `Less active day than usual (${value} kcal)`;
      if (d.high_activity_day) return `More active day than usual (${value} kcal)`;
      return `High activity${forHowLong} (${value} kcal)`
        + (d.low_risk ? ' with recent insulin and falling glucose: watch for a low' : '');
    case 'insulin_timing':
      if (d.no_bolus_recorded) return 'No insulin doses recorded for this patient';
      if (d.missed_bolus) return `High glucose (up to ${value} mg/dL) with no insulin in the 3 hours before`;
      return `Low glucose (down to ${value} mg/dL) within 3 hours of insulin`;
    case 'insulin_resistance':
      return d.no_effect_or_rise
        ? 'A correction dose did not lower glucose'
        : 'A correction dose lowered glucose much less than usual';
    default:
      return value == null ? '' : `Value ${value}`;
  }
}

// API flags (finalized + still-in-progress) -> merged dashboard flags.
// `ongoing` flags are the API's events that may still change; a merged
// event that includes one is marked as still in progress.
export function fromApiFlags(finalized = [], ongoing = []) {
  const all = [
    ...finalized.map(flag => ({ ...flag, ongoing: false })),
    ...ongoing.map(flag => ({ ...flag, ongoing: true })),
  ]
    .map(flag => ({ ...flag, startMs: Date.parse(flag.start), endMs: Date.parse(flag.end ?? flag.start), kind: kindOf(flag) }))
    .filter(flag => Number.isFinite(flag.startMs))
    .sort((a, b) => a.startMs - b.startMs);

  const merged = [];
  all.forEach(flag => {
    const open = merged.findLast(event => event.check === flag.check && event.kind === flag.kind);
    if (open && flag.startMs - open.endMs <= MERGE_GAP_MS && flag.check !== 'time_out_of_range' && !flag.details?.low_activity_day && !flag.details?.high_activity_day) {
      open.endMs = Math.max(open.endMs, flag.endMs);
      open.end = open.endMs === flag.endMs ? flag.end : open.end;
      if (SEVERITY_RANK[flag.severity] > SEVERITY_RANK[open.severity]) open.severity = flag.severity;
      if (flag.value != null) {
        open.value = open.value == null ? flag.value
          : keepsLowest(flag) ? Math.min(open.value, flag.value) : Math.max(open.value, flag.value);
      }
      Object.entries(flag.details || {}).forEach(([key, on]) => { open.details[key] = Math.max(open.details[key] || 0, on); });
      open.ongoing = open.ongoing || flag.ongoing;
      return;
    }
    merged.push({ ...flag, details: { ...flag.details } });
  });

  return merged.map(event => ({
    check: event.check,
    kind: event.kind,
    start: event.start,
    end: event.end,
    severity: event.severity,
    title: event.check === 'glucose_range' ? (event.details.low ? 'Low glucose' : 'High glucose') : undefined,
    message: describe(event) + (event.ongoing ? ' (still in progress)' : ''),
  }));
}
