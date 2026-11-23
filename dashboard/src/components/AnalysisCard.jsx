import { AlertOctagon, AlertTriangle, Info, Lightbulb, Sparkles } from 'lucide-react';
import { fmtDate } from '../utils/glucose.js';

const ICONS = { critical: AlertOctagon, warning: AlertTriangle, info: Info };

function Severity({ severity }) {
  const Icon = ICONS[severity] || Info;
  return (
    <span className={`flag-badge ${severity}`}>
      <Icon size={13} strokeWidth={2.4} aria-hidden="true" /> {severity.charAt(0).toUpperCase() + severity.slice(1)}
    </span>
  );
}

// "AI insights": sends what's on screen to POST /analysis (Gemini) and shows
// the summary, observations, suggestions and warnings it returns.
export default function AnalysisCard({ analysis, onRun, canRun, hours, isDemo }) {
  const { status, data, error, basedOn } = analysis;
  const loading = status === 'loading';

  return (
    <section className="flag-card analysis-card" aria-labelledby="analysis-heading">
      <div className="flag-header">
        <div>
          <h2 id="analysis-heading"><Sparkles size={18} aria-hidden="true" /> AI insights</h2>
          <p>
            {isDemo
              ? 'Demo mode shows a fixed example. With the API connected, Gemini summarizes the readings and flags in view.'
              : `Summarizes the readings and flags in this ${hours}-hour window with Gemini.`}
          </p>
        </div>
        <button type="button" className="analysis-button" onClick={onRun} disabled={!canRun || loading}>
          {loading ? 'Analyzing…' : data ? 'Refresh insights' : 'Get AI insights'}
        </button>
      </div>

      {status === 'error' && <p className="error" role="alert">{error}</p>}

      {data && (
        <div className="analysis-body" aria-busy={loading}>
          {basedOn && (
            <p className="analysis-meta">
              Based on {basedOn.readings} readings and {basedOn.flags} {basedOn.flags === 1 ? 'flag' : 'flags'}
              {basedOn.end ? `, up to ${fmtDate(basedOn.end)}` : ''}.
            </p>
          )}
          <p className="analysis-summary">{data.summary}</p>

          {data.warnings?.length > 0 && (
            <ul className="analysis-list">
              {data.warnings.map((warning, i) => (
                <li key={`w${i}`} className={`analysis-item ${warning.severity}`}>
                  <Severity severity={warning.severity} /> <span>{warning.message}</span>
                </li>
              ))}
            </ul>
          )}

          {data.observations?.length > 0 && (
            <>
              <h3>Observations</h3>
              <ul className="analysis-list">
                {data.observations.map((item, i) => (
                  <li key={`o${i}`} className={`analysis-item ${item.severity}`}>
                    <Severity severity={item.severity} />
                    <span><strong>{item.category}:</strong> {item.description}</span>
                  </li>
                ))}
              </ul>
            </>
          )}

          {data.suggestions?.length > 0 && (
            <>
              <h3>Suggestions</h3>
              <ul className="analysis-list">
                {data.suggestions.map((item, i) => (
                  <li key={`s${i}`} className="analysis-item suggestion">
                    <Lightbulb size={15} aria-hidden="true" className="analysis-bulb" />
                    <span>
                      <strong>{item.category}:</strong> {item.suggestion}
                      {item.safety_note && <em className="analysis-safety"> {item.safety_note}</em>}
                    </span>
                  </li>
                ))}
              </ul>
            </>
          )}

          <p className="note">{data.disclaimer}</p>
        </div>
      )}
    </section>
  );
}
