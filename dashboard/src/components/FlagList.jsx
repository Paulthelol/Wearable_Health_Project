import { AlertOctagon, AlertTriangle, CheckCircle2, Info } from 'lucide-react';
import { SEVERITIES, SEVERITY_ORDER, checkLabel, countBySeverity, flagTimeText } from '../utils/flags.js';

const ICONS = { critical: AlertOctagon, warning: AlertTriangle, info: Info };

function SeverityBadge({ severity, children }) {
  const Icon = ICONS[severity];
  return (
    <span className={`flag-badge ${severity}`}>
      <Icon size={14} strokeWidth={2.4} aria-hidden="true" />
      {children}
    </span>
  );
}

// Text list of the flags set in the selected window. Numbers match the
// markers on the chart; hovering or focusing a flag highlights it there.
export default function FlagList({ flags, hours, activeFlag, onActivate }) {
  const counts = countBySeverity(flags);
  const summary = flags.length
    ? `${flags.length} ${flags.length === 1 ? 'flag' : 'flags'} set in this ${hours}-hour window`
    : `No flags set in this ${hours}-hour window`;

  return (
    <section className="flag-card" aria-labelledby="flags-heading">
      <div className="flag-header">
        <div>
          <h2 id="flags-heading">Flags</h2>
          <p role="status">{summary}</p>
        </div>
        {flags.length > 0 && (
          <div className="flag-counts">
            {SEVERITY_ORDER.filter(severity => counts[severity]).map(severity => (
              <SeverityBadge key={severity} severity={severity}>
                {counts[severity]} {SEVERITIES[severity].label.toLowerCase()}
              </SeverityBadge>
            ))}
          </div>
        )}
      </div>

      {flags.length ? (
        <ol className="flag-list">
          {flags.map(flag => (
            <li
              key={flag.number}
              className={`flag-item ${flag.severity}${activeFlag === flag.number ? ' active' : ''}`}
              tabIndex={0}
              onMouseEnter={() => onActivate(flag.number)}
              onMouseLeave={() => onActivate(null)}
              onFocus={() => onActivate(flag.number)}
              onBlur={() => onActivate(null)}
            >
              <span className="flag-number" aria-label={`Flag ${flag.number}`}>{flag.number}</span>
              <div className="flag-body">
                <div className="flag-line">
                  <SeverityBadge severity={flag.severity}>{SEVERITIES[flag.severity].label}</SeverityBadge>
                  <strong>{checkLabel(flag.check)}</strong>
                  <span className="flag-time">{flagTimeText(flag)}</span>
                </div>
                {flag.message && <p>{flag.message}</p>}
              </div>
            </li>
          ))}
        </ol>
      ) : (
        <p className="flag-none">
          <CheckCircle2 size={16} aria-hidden="true" /> Nothing was flagged for this patient in the selected time.
        </p>
      )}
    </section>
  );
}
