import { useEffect, useMemo, useState } from 'react';
import PatientSelector from './components/PatientSelector.jsx';
import TimeWindowSelector from './components/TimeWindowSelector.jsx';
import StatCards from './components/StatCards.jsx';
import GlucoseChart from './components/GlucoseChart.jsx';
import MetricSelector from './components/MetricSelector.jsx';
import FlagList from './components/FlagList.jsx';
import LiveControls from './components/LiveControls.jsx';
import AnalysisCard from './components/AnalysisCard.jsx';
import { usePatients, useGlucose } from './hooks/useGlucose.js';
import { useAnalysis, useLiveFeed } from './hooks/useLive.js';
import { isDemo } from './services/api.js';
import { fmtDate, summarize } from './utils/glucose.js';
import { METRICS, summarizeMetric } from './utils/metrics.js';
import { flagsInWindow } from './utils/flags.js';
import { fromApiFlags } from './utils/apiFlags.js';

const overlaps = (flag, start, end) => Date.parse(flag.end ?? flag.start) >= start && Date.parse(flag.start) <= end;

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

  // Newer readings replayed through the API add to the history and move the
  // window forward with them.
  const historyEnd = glucose.data ? Date.parse(glucose.data.end) : NaN;
  const live = useLiveFeed(patientId, historyEnd);
  const analysis = useAnalysis(patientId);

  const readings = useMemo(
    () => [...(glucose.data?.readings || []), ...live.readings],
    [glucose.data, live.readings]
  );

  const view = useMemo(() => {
    if (!glucose.data) return null;

    const latestLive = live.readings.length ? Date.parse(live.readings.at(-1).timestamp) : NaN;
    const end = Number.isFinite(latestLive) ? Math.max(latestLive, historyEnd) : historyEnd;
    const start = end - hours * 60 * 60 * 1000;
    if (!Number.isFinite(start) || !Number.isFinite(end)) return null;

    return {
      start,
      end,
      ...summarize(readings, start, end),
    };
  }, [glucose.data, live.readings, readings, historyEnd, hours]);

  const metricSummary = useMemo(
    () => (view && metric ? summarizeMetric(view.points, metric) : null),
    [view, metric]
  );

  const flags = useMemo(
    () => (view
      ? flagsInWindow([...(glucose.data.flags || []), ...fromApiFlags(live.flags, live.ongoing)], view.start, view.end)
      : []),
    [glucose.data, live.flags, live.ongoing, view]
  );

  // Sends the readings and API flags in view to POST /analysis.
  const readingsInView = view
    ? readings.filter(r => r.glucose != null && Date.parse(r.timestamp) >= view.start && Date.parse(r.timestamp) <= view.end)
    : [];
  const runAnalysis = () => {
    analysis.run(
      {
        readings: readingsInView.map(r => ({
          time: r.timestamp, glucose: r.glucose, heart_rate: r.heartRate, steps: r.steps, calories: r.calories,
        })),
        flags: live.flags.filter(f => overlaps(f, view.start, view.end)),
        ongoing: live.ongoing.filter(f => overlaps(f, view.start, view.end)),
      },
      { readings: readingsInView.length, flags: flags.length, end: view.end }
    );
  };

  const loading = patients.loading || glucose.loading;
  const error = patients.error || glucose.error;

  return (
    <main className="shell">
      <header className="page-header">
        <div>
          <div className="eyebrow">WEARABLE HEALTH DETECTIVE</div>
          <h1>Glucose overview</h1>
          <p>Explore a patient's most recent recorded CGM data, then play newer readings in live.</p>
        </div>
        <span className="tag">{isDemo ? 'Demo data' : live.status === 'playing' ? 'Live replay' : 'Recorded data'}</span>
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
          <LiveControls live={live} />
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
          <AnalysisCard
            analysis={analysis}
            onRun={runAnalysis}
            canRun={readingsInView.length > 0}
            hours={hours}
            isDemo={isDemo}
          />
        </>
      )}

      {!view && !loading && !error && (
        <section className="empty">No glucose readings available for this patient.</section>
      )}
    </main>
  );
}
