import { AlertOctagon, AlertTriangle, Info } from 'lucide-react';
import { fmtDate } from '../utils/glucose.js';
import { SEVERITIES } from '../utils/flags.js';

const ICONS = { critical: AlertOctagon, warning: AlertTriangle, info: Info };

function Severity({ level }) {
  const Icon = ICONS[level] || Info;
  const severity = SEVERITIES[level] ? level : 'info';
  return (
    <span className={`severity ${severity}`}>
      <Icon aria-hidden="true" />{SEVERITIES[severity].label}
    </span>
  );
}

function LinkifiedText({ text }) {
  if (!text) return null;
  const parts = text.split(/(https?:\/\/[^\s<>"']+)/gi);
  return parts.map((part, index) => {
    if (index % 2 === 0) return part;

    const [, url, punctuation] = part.match(/^(.*?)([.,;:!?)\]]*)$/);
    try {
      const label = new URL(url).hostname.replace(/^www\./, '');
      return <span key={index}><a href={url} target="_blank" rel="noreferrer">{label}</a>{punctuation}</span>;
    } catch {
      return part;
    }
  });
}

function InsightList({ title, items, render, className }) {
  if (!items?.length) return null;
  return (
    <section className={className}>
      <h3>{title}</h3>
      <ul className="insight-list">{items.map((item, index) => <li key={index}>{render(item)}</li>)}</ul>
    </section>
  );
}

export default function AnalysisCard({ analysis, onRun, canRun, hours, isDemo }) {
  const { status, data, error, basedOn } = analysis;
  const loading = status === 'loading';
  return (
    <section className="panel insight" aria-labelledby="analysis-heading">
      <div className="panel-heading">
        <h2 id="analysis-heading">AI insights</h2>
        <button type="button" onClick={onRun} disabled={!canRun || loading}>
          {loading ? 'Analyzing…' : data ? 'Refresh insights' : 'Get AI insights'}
        </button>
      </div>
      <div className="insight-content">
        <div className="insight-text" aria-live="polite" aria-busy={loading}>
          {error && <p role="alert">{error}</p>}
          {!data && !error && (
            <p>{isDemo ? 'See an example analysis of the sample readings and flags.' :
              `Analyze readings and flags in this ${hours}-hour window.`}</p>
          )}
          {data && (
            <>
              {basedOn && (
                <p className="insight-meta">
                  {isDemo ? 'Sample · ' : ''}{basedOn.readings} readings and {basedOn.flags}{' '}
                  {basedOn.flags === 1 ? 'flag' : 'flags'} through {fmtDate(basedOn.end)}.
                </p>
              )}
              <div className="insight-groups">
                {data.suggestions?.length ? (
                  <InsightList title="Suggested actions" className="insight-actions" items={data.suggestions} render={item => (
                    <>
                      <strong>{item.category}</strong>
                      <p><LinkifiedText text={item.suggestion} /></p>
                      {item.safety_note && <p className="insight-safety"><LinkifiedText text={item.safety_note} /></p>}
                    </>
                  )} />
                ) : <p className="muted">No specific suggestions were generated from the available data.</p>}
                <InsightList title="Warnings" className="insight-warnings" items={data.warnings} render={item => (
                  <><Severity level={item.severity} /><p><LinkifiedText text={item.message} /></p></>
                )} />
              </div>
              {(data.observations?.length > 0 || data.summary) && (
                <details className="insight-details">
                  <summary>More insights</summary>
                  <div className="insight-groups">
                    <InsightList title="Observations" items={data.observations} render={item => (
                      <>
                        <Severity level={item.severity} />
                        <strong>{item.category}</strong>
                        <p><LinkifiedText text={item.description} /></p>
                      </>
                    )} />
                    {data.summary && (
                      <section className="insight-summary">
                        <h3>Analysis summary</h3>
                        <p><LinkifiedText text={data.summary} /></p>
                      </section>
                    )}
                  </div>
                </details>
              )}
              {data.disclaimer && <p className="insight-disclaimer"><LinkifiedText text={data.disclaimer} /></p>}
            </>
          )}
        </div>
      </div>
    </section>
  );
}
