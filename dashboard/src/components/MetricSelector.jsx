import { METRICS, METRIC_KEYS } from '../utils/metrics.js';

// "Compare with": overlay one wearable metric on the glucose chart.
export default function MetricSelector({ value, onChange }) {
  return (
    <div className="time-window metric-selector">
      <button
        type="button"
        className={value === '' ? 'active' : ''}
        onClick={() => onChange('')}
      >
        None
      </button>
      {METRIC_KEYS.map((key) => (
        <button
          key={key}
          type="button"
          className={value === key ? 'active' : ''}
          onClick={() => onChange(key)}
        >
          <i style={{ background: METRICS[key].color }} /> {METRICS[key].label}
        </button>
      ))}
    </div>
  );
}
