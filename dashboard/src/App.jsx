import { useLayoutEffect, useMemo, useState } from 'react';
import PatientSelector from './components/PatientSelector.jsx';
import StatCards from './components/StatCards.jsx';
import GlucoseChart from './components/GlucoseChart.jsx';
import FlagList from './components/FlagList.jsx';
import AnalysisCard from './components/AnalysisCard.jsx';
import { usePatients, useGlucose } from './hooks/useGlucose.js';
import { useAnalysis, useLiveFeed } from './hooks/useLive.js';
import usePrediction from './hooks/usePrediction.js';
import { dataSources, defaultSource } from './services/api.js';
import { fmtDay, normalizeReadings, summarize } from './utils/glucose.js';
import { METRICS } from './utils/metrics.js';
import { flagsInWindow } from './utils/flags.js';
import { fromApiFlags } from './utils/apiFlags.js';

const HOUR = 60 * 60 * 1000;
const EMPTY_READINGS = [];
const overlaps = (flag, start, end) => Date.parse(flag.end ?? flag.start) >= start && Date.parse(flag.start) <= end;

function DashboardFooter() {
  return (
    <footer className="source-note">
      <p>Forecasts are model estimates. Use measured readings for care decisions.</p>
      <details>
        <summary>About this dashboard</summary>
        <p>Sample readings and forecasts use synthetic data. Recorded data comes from the connected backend.</p>
        <ul>
          <li><a href="https://pmc.ncbi.nlm.nih.gov/articles/PMC6973648/" target="_blank" rel="noreferrer">International consensus on CGM reporting</a></li>
          <li><a href="https://pmc.ncbi.nlm.nih.gov/articles/PMC12690178/" target="_blank" rel="noreferrer">ADA Standards of Care, 2026</a></li>
          <li><a href="https://productstore.clarity.dexcom.com/Documentation/en/Dexcom_Clarity_User_Guide_Home_User.pdf" target="_blank" rel="noreferrer">Dexcom Clarity user guide</a></li>
        </ul>
        <p>Range summaries count valid readings in the selected window.</p>
      </details>
    </footer>
  );
}

function DashboardSession({ source, dataService, patients, patientId, onRecordingDate, settings, onSettings }) {
  const { hours, overlay, severity } = settings;
  const [selectedFlag, setSelectedFlag] = useState(null);
  const [hoveredFlag, setHoveredFlag] = useState(null);
  const [focusedFlag, setFocusedFlag] = useState(null);
  const glucose = useGlucose(dataService, patientId);
  const historyEnd = Date.parse(glucose.data?.end);
  const live = useLiveFeed(dataService, patientId, historyEnd);
  const analysis = useAnalysis(dataService, patientId, hours);

  const readings = useMemo(() =>
    [...(glucose.data?.readings ?? EMPTY_READINGS), ...live.readings],
  [glucose.data, live.readings]);
  const normalized = useMemo(() => normalizeReadings(readings), [readings]);
  const latest = normalized.findLast(reading => reading.glucose !== null);
  const liveEnd = Date.parse(live.readings.at(-1)?.timestamp);
  const end = Number.isFinite(liveEnd) ? Math.max(liveEnd, historyEnd) : historyEnd;
  const start = end - hours * HOUR;
  const recordingDate = Number.isFinite(end) ? fmtDay(end) : '';
  useLayoutEffect(() => onRecordingDate(recordingDate), [recordingDate, onRecordingDate]);
  const view = useMemo(() => ({ start, end, ...summarize(normalized, start, end) }), [normalized, start, end]);
  const prediction = usePrediction(dataService, patientId, latest, {
    afterReading: live.phase === 'forecast',
    onSettled: live.forecastSettled,
    whenPaused: live.status === 'paused' && live.phase === 'idle',
  });
  const flags = useMemo(() => flagsInWindow(
    [...(glucose.data?.flags ?? []), ...fromApiFlags(live.flags, live.ongoing)], start, end
  ), [glucose.data, live.flags, live.ongoing, start, end]);
  const visibleFlags = useMemo(() => severity === 'all' ? flags : flags.filter(flag => flag.severity === severity),
    [flags, severity]);
  const activeFlag = visibleFlags.find(flag => flag.id === (hoveredFlag ?? focusedFlag ?? selectedFlag))?.number;

  function changeHours(nextHours) {
    setHoveredFlag(null);
    setFocusedFlag(null);
    onSettings(previous => ({ ...previous, hours: nextHours }));
  }

  function changeSeverity(nextSeverity) {
    setSelectedFlag(null);
    setHoveredFlag(null);
    setFocusedFlag(null);
    onSettings(previous => ({ ...previous, severity: nextSeverity }));
  }

  function runAnalysis() {
    const points = readings.filter(point => {
      const time = Date.parse(point.timestamp);
      return Number.isFinite(point.glucose) && time >= start && time <= end;
    });
    analysis.run(
      {
        readings: points.map(point => ({
          time: point.timestamp,
          glucose: point.glucose,
          heart_rate: point.heartRate,
          steps: point.steps,
          calories: point.calories,
        })),
        flags: live.flags.filter(flag => overlaps(flag, start, end)),
        ongoing: live.ongoing.filter(flag => overlaps(flag, start, end)),
      },
      { readings: points.length, flags: flags.length, end }
    );
  }

  const loading = patients.loading || glucose.loading || Boolean(patientId && !glucose.data && !glucose.error);
  const error = patients.error || glucose.error;

  return (
    <>
      <p className="status-text" role="status">{loading ? 'Loading patient history…' : error}</p>
      <StatCards view={view} latest={latest} hours={hours} prediction={prediction} loading={loading} />
      <div className="workspace">
        <GlucoseChart
          view={view} prediction={prediction} flags={visibleFlags} activeFlag={activeFlag}
          loading={loading} hours={hours} onHours={changeHours} metric={METRICS[overlay] ?? null}
          onOverlay={nextOverlay => onSettings(previous => ({ ...previous, overlay: nextOverlay }))} live={live}
        />
        <FlagList
          flags={visibleFlags} view={view} severity={severity} onSeverityChange={changeSeverity}
          selected={selectedFlag} onSelect={setSelectedFlag} onHover={setHoveredFlag} onFocus={setFocusedFlag}
        />
        <AnalysisCard analysis={analysis} onRun={runAnalysis} canRun={view.count > 0}
          hours={hours} isDemo={source === 'mock'} />
      </div>
    </>
  );
}

export default function App() {
  const [source, setSource] = useState(defaultSource);
  const [settings, setSettings] = useState({ hours: 6, overlay: '', severity: 'all' });
  const [selectedPatient, setSelectedPatient] = useState('');
  const [recordingDate, setRecordingDate] = useState('');
  const dataService = dataSources[source];
  const patients = usePatients(dataService);
  const patientId = selectedPatient || patients.data[0]?.id || '';

  function changeSource(event) {
    setSelectedPatient('');
    setSource(event.target.value);
  }

  return (
    <main className="wrap">
      <header className="page-heading">
        <div>
          <h1>Glucose overview</h1>
          {recordingDate && <p className="muted">{recordingDate}</p>}
        </div>
        <div className="page-controls">
          <label>
            Patient
            <PatientSelector patients={patients.data} value={patientId}
              onChange={setSelectedPatient} disabled={patients.loading || !patients.data.length} />
          </label>
          <label>
            Data source
            <select value={source} onChange={changeSource}>
              <option value="mock">Sample data</option>
              <option value="api">Recorded data</option>
            </select>
          </label>
        </div>
      </header>
      <DashboardSession key={source + ':' + patientId} source={source} dataService={dataService}
        patients={patients} patientId={patientId} onRecordingDate={setRecordingDate}
        settings={settings} onSettings={setSettings} />
      <DashboardFooter />
    </main>
  );
}
