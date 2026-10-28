import { useEffect, useMemo, useState } from 'react';
import PatientSelector from './components/PatientSelector.jsx';
import TimeWindowSelector from './components/TimeWindowSelector.jsx';
import StatCards from './components/StatCards.jsx';
import GlucoseChart from './components/GlucoseChart.jsx';
import MetricSelector from './components/MetricSelector.jsx';
import FlagList from './components/FlagList.jsx';
import { usePatients, useGlucose } from './hooks/useGlucose.js';
import { isDemo } from './services/api.js';
import { fmtDate, summarize } from './utils/glucose.js';
import { METRICS, summarizeMetric } from './utils/metrics.js';
import { flagsInWindow } from './utils/flags.js';

export default function App() {
  const patients = usePatients();
  const [patientId, setPatientId] = useState('');
  const [hours, setHours] = useState(24);
  const [overlay, setOverlay] = useState(''); // wearable metric compared with glucose
  const metric = METRICS[overlay] || null;
  const [activeFlag, setActiveFlag] = useState(null); // flag number highlighted on the chart

  useEffect(() => {
    if (!patientId && patients.data.length) {
      setPatientId(patients.data[0].id);
    }
  }, [patients.data, patientId]);

  // Always retrieve the complete 24-hour window. Changing `hours` only
  // filters the readings already in memory; it does not refetch them.
  const glucose = useGlucose(patientId);

  const view = useMemo(() => {
    if (!glucose.data) return null;

    const end = Date.parse(glucose.data.end);
    const start = end - hours * 60 * 60 * 1000;
    if (!Number.isFinite(start) || !Number.isFinite(end)) return null;

    return {
      start,
      end,
      ...summarize(glucose.data.readings || [], start, end),
    };
  }, [glucose.data, hours]);

  const metricSummary = useMemo(
    () => (view && metric ? summarizeMetric(view.points, metric) : null),
    [view, metric]
  );

  const flags = useMemo(
    () => (view ? flagsInWindow(glucose.data.flags, view.start, view.end) : []),
    [glucose.data, view]
  );

  const loading = patients.loading || glucose.loading;
  const error = patients.error || glucose.error;

  return (
    <main className="shell">
      <header className="page-header">
        <div>
          <div className="eyebrow">WEARABLE HEALTH DETECTIVE</div>
          <h1>Glucose overview</h1>
          <p>Explore a patient's most recent recorded CGM data.</p>
        </div>
        <span className="tag">{isDemo ? 'Demo data' : 'Historical data'}</span>
      </header>

      <section className="toolbar" aria-label="Patient selection">
        <PatientSelector
          patients={patients.data}
          value={patientId}
          onChange={setPatientId}
          disabled={patients.loading || !patients.data.length}
        />
      </section>

      <section className="window-toolbar" aria-label="Glucose time window">
        <span className="window-label">Time window</span>
        <TimeWindowSelector hours={hours} onChange={setHours} />
      </section>

      <section className="window-toolbar" aria-label="Compare glucose with a wearable metric">
        <span className="window-label">Compare with</span>
        <MetricSelector value={overlay} onChange={setOverlay} />
      </section>

      {loading && <p role="status">Loading readings…</p>}
      {error && <p className="error" role="alert">{error}</p>}

      {view && !loading && !error && (
        <>
          <div className="meta">
            Patient <strong>{patientId}</strong> · Window ending {fmtDate(view.end)}
            {isDemo && ' · Synthetic sample readings'}
          </div>
          <StatCards summary={view} hours={hours} metric={metric} metricSummary={metricSummary} />
          <GlucoseChart
            points={view.points}
            start={view.start}
            end={view.end}
            hours={hours}
            overlay={overlay}
            flags={flags}
            activeFlag={activeFlag}
          />
          <FlagList flags={flags} hours={hours} activeFlag={activeFlag} onActivate={setActiveFlag} />
        </>
      )}

      {!view && !loading && !error && (
        <section className="empty">No glucose readings available for this patient.</section>
      )}
    </main>
  );
}
