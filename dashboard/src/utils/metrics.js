// Wearable metrics that can be compared against glucose on the chart.
// `key` matches the field name on each reading returned by the API.
// `kind`: 'line' for continuous values (heart rate), 'bar' for amounts per
// reading interval (calories, steps). `summary`: how the stat card sums it up.
export const METRICS = {
  heartRate: { key: 'heartRate', label: 'Heart rate', unit: 'bpm', color: '#d9485f', kind: 'line', summary: 'average' },
  calories: { key: 'calories', label: 'Calories burned', unit: 'kcal', color: '#e8912d', kind: 'bar', summary: 'total' },
  steps: { key: 'steps', label: 'Steps', unit: 'steps', color: '#4c6ef5', kind: 'bar', summary: 'total' },
};

export const METRIC_KEYS = Object.keys(METRICS);

// Average (heart rate) or total (calories, steps) over the points in view.
// Missing values are skipped, not counted as zero.
export function summarizeMetric(points, metric) {
  const values = points.map(point => point[metric.key]).filter(value => value !== null);
  if (!values.length) return { value: null, count: 0 };
  const total = values.reduce((a, b) => a + b, 0);
  return { value: metric.summary === 'average' ? total / values.length : total, count: values.length };
}
