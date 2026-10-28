export default function StatCards({ summary, hours = 24, metric = null, metricSummary = null }) {
  const { latest, average, inRange, count = 0 } = summary;
  const glucoseText = (value) => value == null ? '—' : Math.round(value).toLocaleString();
  const percentText = (value) => value == null ? '—' : `${Math.round(value)}%`;

  return (
    <section className={metric && metricSummary ? 'stats with-metric' : 'stats'} aria-label={`${hours}-hour glucose summary`}>
      <article className="stat-card">
        <span className="stat-label">Latest glucose</span>
        <span className="stat-value">{glucoseText(latest)} <span className="stat-unit">{latest == null ? '' : 'mg/dL'}</span></span>
      </article>
      <article className="stat-card">
        <span className="stat-label">{hours}-hour average</span>
        <span className="stat-value">{glucoseText(average)} <span className="stat-unit">{average == null ? '' : 'mg/dL'}</span></span>
      </article>
      <article className="stat-card">
        <span className="stat-label">Readings in 70–180 mg/dL</span>
        <span className="stat-value">{percentText(inRange)}</span>
        <span className="stat-unit">{count} valid {count === 1 ? 'reading' : 'readings'}</span>
      </article>
      {metric && metricSummary && (
        <article className="stat-card">
          <span className="stat-label">{hours}-hour {metric.summary} {metric.label.toLowerCase()}</span>
          <span className="stat-value" style={{ color: metric.color }}>
            {glucoseText(metricSummary.value)} <span className="stat-unit">{metricSummary.value == null ? '' : metric.unit}</span>
          </span>
        </article>
      )}
    </section>
  );
}
