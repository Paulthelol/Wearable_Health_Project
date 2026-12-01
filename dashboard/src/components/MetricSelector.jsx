import { METRICS, METRIC_KEYS } from '../utils/metrics.js';

export default function MetricSelector({ value, onChange }) {
  return (
    <label className="control-group">
      <span className="control-label">Compare with</span>
      <select id="metric-selector" value={value} onChange={event => onChange(event.target.value)}>
        <option value="">None</option>
        {METRIC_KEYS.map(key => <option key={key} value={key}>{METRICS[key].label}</option>)}
      </select>
    </label>
  );
}
