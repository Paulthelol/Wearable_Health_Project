import { fmtTime, whole } from '../utils/glucose.js';

function Stat({ label, value, unit, children, className = '' }) {
  return (
    <div className={className ? `summary-item ${className}` : 'summary-item'}>
      <div className="stat-label">{label}</div>
      <div className="stat-head"><strong className="number">{value}</strong><span className="unit">{unit}</span></div>
      {children}
    </div>
  );
}

export default function StatCards({ view, latest, hours, prediction, loading }) {
  const { average, count, inRange, below, inside, above } = view;
  const { forecast, hasResult, note, error, pending, refresh } = prediction;
  const forecastNote = hasResult && view.latest && error && !pending ? 'Unavailable' : note;
  const range = [
    { count: below, color: '#b4172b' },
    { count: inside, color: '#0a7f72' },
    { count: above, color: '#a66d00' },
  ];

  return (
    <section className="summary" aria-label="Glucose summary">
      <Stat label="Latest glucose" value={whole(latest?.glucose)} unit="mg/dL">
        <div className="stat-note">{latest && `Recorded at ${fmtTime(latest.time)}`}</div>
      </Stat>
      <Stat label={`${hours}-hour average`} value={whole(average)} unit="mg/dL">
        <div className="stat-note">{count ? `${count} valid readings` : 'No readings'}</div>
      </Stat>
      <Stat label="Readings in range" value={count ? `${whole(inRange)}%` : '—'} unit="70–180 mg/dL">
        <div className="stat-note">{count ? `${below} below · ${above} above` : 'No readings'}</div>
        <div className="range-bar" aria-hidden="true">
          {range.filter(part => part.count > 0).map(part => (
            <span key={part.color} style={{ flexGrow: part.count, '--shade': part.color }} />
          ))}
        </div>
      </Stat>
      <Stat label="30-minute forecast" value={whole(forecast?.predicted_glucose)} unit="mg/dL" className="forecast">
        <div className="stat-actions">
          <span className="stat-note" role="status">{forecastNote}</span>
          <button type="button" className="text-button" onClick={refresh} disabled={!latest || pending || loading}>
            {hasResult ? 'Refresh' : 'Get forecast'}
          </button>
        </div>
      </Stat>
    </section>
  );
}
