// Wearable metrics that can be compared against glucose on the chart.
// `key` matches the field name on each reading returned by the API.
// `kind`: 'line' for continuous values (heart rate), 'bar' for amounts per
// reading interval (calories, steps). `summary`: how the stat card sums it up.
export const METRICS = {
  heartRate: { key: 'heartRate', label: 'Heart rate', unit: 'bpm', color: '#c23151', kind: 'line', summary: 'average' },
  steps: { key: 'steps', label: 'Steps', unit: 'steps', color: '#5146b5', kind: 'bar', summary: 'total' },
  calories: { key: 'calories', label: 'Calories burned', unit: 'kcal', color: '#aa5207', kind: 'bar', summary: 'total' },
};

export const METRIC_KEYS = Object.keys(METRICS);

// Average (heart rate) or total (calories, steps) over the points in view.
// Missing values are skipped, not counted as zero.
export function summarizeMetric(points, metric) {
  const values = points.map(point => point[metric.key]).filter(Number.isFinite);
  if (!values.length) return { value: null, count: 0 };
  const total = values.reduce((a, b) => a + b, 0);
  return { value: metric.summary === 'average' ? total / values.length : total, count: values.length };
}
