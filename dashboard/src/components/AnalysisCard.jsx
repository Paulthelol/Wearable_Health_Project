
import {
  AlertOctagon,
  AlertTriangle,
  Info,
  Lightbulb,
  Sparkles,
  ChevronDown,
} from 'lucide-react';
import { fmtDate } from '../utils/glucose.js';

const ICONS = {
  critical: AlertOctagon,
  warning: AlertTriangle,
  info: Info,
};

function Severity({ severity = 'info' }) {
  const Icon = ICONS[severity] || Info;

  return (
    <span className={`flag-badge ${severity}`}>
      <Icon size={13} strokeWidth={2.4} aria-hidden="true" />
      {severity.charAt(0).toUpperCase() + severity.slice(1)}
    </span>
  );
}

// Converts plain-text URLs into compact, clickable links.
function LinkifiedText({ text }) {
  if (!text) return null;

  const urlRegex = /https?:\/\/[^\s<>"']+/gi;
  const parts = text.split(urlRegex);
  const urls = text.match(urlRegex) || [];

  return (
    <>
      {parts.map((part, i) => (
        <span key={`text-${i}`}>
          {part}
          {i < urls.length && (() => {
            // Remove punctuation accidentally captured at the end of a URL.
            const match = urls[i].match(/^(.*?)([.,;:!?)\]]*)$/);
            const url = match[1];
            const punctuation = match[2];

            let label = 'View source';

            try {
              label = new URL(url).hostname.replace(/^www\./, '');
            } catch {
              // Retain the generic label for an invalid URL.
            }

            return (
              <>
                <a
                  href={url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="analysis-link"
                  aria-label={`Open source: ${label}`}
                >
                  {label} ↗
                </a>
                {punctuation}
              </>
            );
          })()}
        </span>
      ))}
    </>
  );
}

export default function AnalysisCard({
  analysis,
  onRun,
  canRun,
  hours,
  isDemo,
}) {
  const { status, data, error, basedOn } = analysis;
  const loading = status === 'loading';

  return (
    <section
      className="flag-card analysis-card"
      aria-labelledby="analysis-heading"
    >
      <div className="flag-header">
        <div>
          <h2 id="analysis-heading">
            <Sparkles size={18} aria-hidden="true" /> AI insights
          </h2>
          <p>
            {isDemo
              ? 'Demo mode shows a fixed example. With the API connected, Gemini analyzes the readings and flags in view.'
              : `Analysis of readings and flags over the last ${hours} hours.`}
          </p>
        </div>

        <button
          type="button"
          className="analysis-button"
          onClick={onRun}
          disabled={!canRun || loading}
        >
          {loading
            ? 'Analyzing…'
            : data
              ? 'Refresh insights'
              : 'Get AI insights'}
        </button>
      </div>

      {status === 'error' && (
        <p className="error" role="alert">{error}</p>
      )}

      {data && (
        <div className="analysis-body" aria-busy={loading}>
          {basedOn && (
            <p className="analysis-meta">
              Based on {basedOn.readings} readings and {basedOn.flags}{' '}
              {basedOn.flags === 1 ? 'flag' : 'flags'}
              {basedOn.end ? `, up to ${fmtDate(basedOn.end)}` : ''}.
            </p>
          )}

          {/* Primary content: suggestions */}
          {data.suggestions?.length > 0 ? (
            <section className="analysis-section primary">
              <h3>
                <Lightbulb size={17} aria-hidden="true" />
                Suggested actions
              </h3>

              <ul className="analysis-list">
                {data.suggestions.map((item, i) => (
                  <li key={`s${i}`} className="analysis-item suggestion">
                    <div className="suggestion-content">
                      <strong>{item.category}</strong>

                      <p>
                        <LinkifiedText text={item.suggestion} />
                      </p>

                      {item.safety_note && (
                        <p className="analysis-safety">
                          <LinkifiedText text={item.safety_note} />
                        </p>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          ) : (
            <p className="analysis-empty">
              No specific suggestions were generated from the available data.
            </p>
          )}

          {/* Warnings remain visible */}
          {data.warnings?.length > 0 && (
            <section className="analysis-section">
              <h3>Warnings</h3>

              <ul className="analysis-list">
                {data.warnings.map((warning, i) => (
                  <li
                    key={`w${i}`}
                    className={`analysis-item ${warning.severity}`}
                  >
                    <Severity severity={warning.severity} />
                    <span>
                      <LinkifiedText text={warning.message} />
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {/* Secondary content */}
          {(data.observations?.length > 0 || data.summary) && (
            <details className="analysis-details">
              <summary>
                <span>More insights</span>
                <ChevronDown size={16} aria-hidden="true" />
              </summary>

              {data.observations?.length > 0 && (
                <section className="analysis-section">
                  <h3>Observations</h3>

                  <ul className="analysis-list">
                    {data.observations.map((item, i) => (
                      <li
                        key={`o${i}`}
                        className={`analysis-item ${item.severity}`}
                      >
                        <Severity severity={item.severity} />
                        <span>
                          <strong>{item.category}:</strong>{' '}
                          <LinkifiedText text={item.description} />
                        </span>
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              {data.summary && (
                <section className="analysis-section">
                  <h3>Analysis summary</h3>
                  <p className="analysis-summary">
                    <LinkifiedText text={data.summary} />
                  </p>
                </section>
              )}
            </details>
          )}

          {data.disclaimer && (
            <p className="note">
              <LinkifiedText text={data.disclaimer} />
            </p>
          )}
        </div>
      )}
    </section>
  );
}
