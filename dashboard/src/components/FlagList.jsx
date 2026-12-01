import { SEVERITIES, SEVERITY_ORDER, checkLabel, flagTimeText } from '../utils/flags.js';

export default function FlagList({
  flags, view, severity, onSeverityChange, selected, onSelect, onHover, onFocus,
}) {
  return (
    <section className="panel flags-panel" aria-labelledby="flags-title">
      <div className="panel-heading">
        <h2 id="flags-title">Flags</h2>
        <select aria-label="Filter flags by severity" value={severity} onChange={event => onSeverityChange(event.target.value)}>
          <option value="all">All severities</option>
          {SEVERITY_ORDER.map(level => <option key={level} value={level}>{SEVERITIES[level].label}</option>)}
        </select>
      </div>
      <ol className="flag-list" role="list">
        {flags.slice().reverse().map(flag => (
          <li key={flag.id}>
            <button
              type="button"
              className="flag"
              aria-pressed={selected === flag.id}
              onPointerEnter={event => { if (event.pointerType !== 'touch') onHover(flag.id); }}
              onPointerLeave={() => onHover(null)}
              onFocus={event => { if (event.currentTarget.matches(':focus-visible')) onFocus(flag.id); }}
              onBlur={() => onFocus(null)}
              onClick={() => onSelect(selected === flag.id ? null : flag.id)}
            >
              <span className={`flag-badge ${flag.severity}`}>
                <strong className="flag-number">{flag.number}</strong>
                <span>{SEVERITIES[flag.severity].label}</span>
              </span>
              <span className="flag-body">
                <span className="flag-title">{flag.title || checkLabel(flag.check)}</span>
                <time className="flag-time" dateTime={new Date(flag.start).toISOString()}>
                  {flagTimeText(flag, view.start, view.end)}
                </time>
                {flag.message && <span className="flag-detail">{flag.message}</span>}
              </span>
            </button>
          </li>
        ))}
      </ol>
      <p className="flags-note">
        {flags.length ? 'Select a flag to highlight its numbered band on the chart.' :
          severity === 'all' ? 'No flags in the selected window.' : 'No flags match this severity.'}
      </p>
    </section>
  );
}
