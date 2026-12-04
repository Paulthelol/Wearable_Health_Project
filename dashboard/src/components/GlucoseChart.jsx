import { useLayoutEffect, useMemo, useRef, useState } from 'react';
import { fmtDate, fmtTime, whole } from '../utils/glucose.js';
import { summarizeMetric } from '../utils/metrics.js';
import LiveControls from './LiveControls.jsx';
import MetricSelector from './MetricSelector.jsx';
import TimeWindowSelector from './TimeWindowSelector.jsx';
import drawGlucoseChart from './drawGlucoseChart.js';

function TooltipRow({ label, value, unit, kind = '' }) {
  const formatted = Number.isFinite(value)
    ? `${value.toLocaleString([], { maximumFractionDigits: 1 })} ${unit}`
    : 'No reading';
  return <div className={`tooltip-row ${kind}`}><span>{label}</span><strong>{formatted}</strong></div>;
}

function ChartPlot({ view, forecast, lastForecast, forecastHistory, flags, activeFlag, metric, loading }) {
  const canvas = useRef(null);
  const tooltip = useRef(null);
  const geometry = useRef(null);
  const [inspection, setInspection] = useState(null);

  useLayoutEffect(() => {
    const redraw = () => {
      geometry.current = drawGlucoseChart(canvas.current, { view, forecast, lastForecast, forecastHistory, flags, activeFlag, metric, loading });
      setInspection(null);
    };
    redraw();
    const observer = new ResizeObserver(redraw);
    observer.observe(canvas.current);
    return () => observer.disconnect();
  }, [view, forecast, lastForecast, forecastHistory, flags, activeFlag, metric, loading]);

  useLayoutEffect(() => {
    if (!inspection) return;
    const { target, pointerY } = inspection;
    const node = tooltip.current;
    const width = node.offsetWidth;
    const right = canvas.current.clientWidth - width - 4;
    const side = target.x + 12 <= right ? target.x + 12 : target.x - width - 12;
    node.style.left = Math.max(4, Math.min(side, right)) + 'px';
    node.style.top = Math.max(4, Math.min(pointerY - 11, canvas.current.clientHeight - node.offsetHeight - 4)) + 'px';
  }, [inspection]);

  function inspect(event) {
    const plot = geometry.current;
    if (!plot?.points.length) return;
    const rect = canvas.current.getBoundingClientRect();
    const x = event.clientX - rect.left;
    const y = event.clientY - rect.top;
    const { box, points } = plot;
    if (x < box.left - 1 || x > box.right + 1 || y < box.top || y > box.bottom) {
      setInspection(null);
      return;
    }
    const target = points.reduce((nearest, point) =>
      Math.abs(point.x - x) < Math.abs(nearest.x - x) ? point : nearest
    );
    setInspection({ target, box, pointerY: y });
  }

  const target = inspection?.target;
  const storedPrediction = target && !target.estimate
    ? forecastHistory.find(point => point.time === target.stamp)?.glucose
    : undefined;
  const glucoseLabel = view.latest
    ? `Latest measured glucose ${whole(view.latest.glucose)} mg/dL.` +
      (forecast ? ` Thirty-minute estimate ${whole(forecast.predicted_glucose)} mg/dL.` : '') +
      (flags.length ? ' Numbered bands match the flags list.' : '') + ' Values are also in the readings table.'
    : 'No glucose readings to plot.';
  const showEstimates = lastForecast || forecastHistory.some(point => point.time <= view.end);
  const label = showEstimates ? glucoseLabel + ' The dashed purple line shows glucose estimates.' : glucoseLabel;

  return (
    <div className="chart-frame">
      <canvas
        ref={canvas}
        role="img"
        aria-label={label}
        onPointerMove={inspect}
        onPointerDown={inspect}
        onPointerLeave={() => setInspection(null)}
        onPointerCancel={() => setInspection(null)}
      />
      {target && (
        <>
          <div className="chart-cursor" aria-hidden="true" style={{
            left: target.x, top: inspection.box.top, height: inspection.box.bottom - inspection.box.top,
          }}>
            {Number.isFinite(target.glucoseY) &&
              <i className={target.estimate ? 'estimate-dot' : undefined} style={{ top: target.glucoseY - inspection.box.top }} />}
            {Number.isFinite(target.wearableY) &&
              <i className="wearable-dot" style={{ top: target.wearableY - inspection.box.top }} />}
          </div>
          <div className="tooltip" ref={tooltip}>
            <div className="tooltip-heading">{fmtDate(target.stamp)}</div>
            <TooltipRow label={target.estimate ? 'TCN estimate' : 'Glucose'}
              value={target.glucose} unit="mg/dL" kind={target.estimate ? 'estimate' : ''} />
            {Number.isFinite(storedPrediction) && (
              <TooltipRow label="Prediction" value={storedPrediction} unit="mg/dL" kind="estimate" />
            )}
            {target.wearable && <TooltipRow {...target.wearable} kind="wearable" />}
          </div>
        </>
      )}
    </div>
  );
}

function ReadingTable({ points, metric }) {
  return (
    <details>
      <summary>View readings</summary>
      <div className="table-scroll">
        <table>
          <caption>Recorded readings in the selected window</caption>
          <thead>
            <tr><th>Time</th><th>Glucose (mg/dL)</th>{metric && <th>{metric.label} ({metric.unit})</th>}</tr>
          </thead>
          <tbody>
            {points.slice().reverse().map((point, index) => (
              <tr key={`${point.time}-${index}`}>
                <td>{fmtTime(point.time)}</td><td>{whole(point.glucose)}</td>
                {metric && <td>{whole(point[metric.key])}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

export default function GlucoseChart({ view, prediction, flags, activeFlag, loading, hours, onHours, metric, onOverlay, live }) {
  const compared = metric ? summarizeMetric(view.points, metric) : null;
  const forecast = view.latest ? prediction.forecast : null;
  const lastForecast = view.latest ? prediction.lastForecast : null;
  const forecastHistory = useMemo(() => [...prediction.forecastHistory]
    .filter(([time]) => time >= view.start)
    .sort(([a], [b]) => a - b)
    .map(([time, glucose]) => ({ time, glucose })),
  [prediction.forecastHistory, view.start, view.end]);
  return (
    <section className="panel trend" aria-labelledby="trend-title" style={{ '--metric-color': metric?.color }}>
      <div className="panel-heading">
        <div>
          <h2 id="trend-title">Glucose trend</h2>
          <p className="muted small">{view.count ? `${fmtTime(view.start)}–${fmtTime(view.end)}` : 'No readings'}</p>
        </div>
      </div>
      <div className="chart-controls">
        <TimeWindowSelector hours={hours} onChange={onHours} />
        <MetricSelector value={metric?.key ?? ''} onChange={onOverlay} />
        {metric && (
          <span className="small muted">
            {compared.count ? `${metric.summary === 'average' ? 'Average' : 'Total'} ${whole(compared.value)} ${metric.unit}` : 'No readings'}
          </span>
        )}
      </div>
      <figure aria-labelledby="trend-title">
        <figcaption className="legend chart-legend">
          <span className="legend-item"><i className="legend-line" aria-hidden="true" />Measured glucose</span>
          <span className="legend-item"><i className="legend-band" aria-hidden="true" />70–180 mg/dL</span>
          {(lastForecast || forecastHistory.some(point => point.time <= view.end)) && (
            <span className="legend-item" id="forecast-key"><i className="legend-line estimate" aria-hidden="true" />TCN estimate</span>
          )}
          {metric && (
            <span className="legend-item" id="metric-key">
              <i className={`legend-line wearable ${metric.kind === 'bar' ? 'bar' : ''}`} aria-hidden="true" />
              {metric.label}
            </span>
          )}
        </figcaption>
        <ChartPlot {...{ view, forecast, lastForecast, forecastHistory, flags, activeFlag, metric, loading }} />
      </figure>
      <div className="chart-foot">
        <ReadingTable points={view.points} metric={metric} />
        {lastForecast && (
          <span className="small muted forecast-caption">
            <span className={forecast ? undefined : 'forecast-caption-placeholder'} aria-hidden={!forecast}>
              Estimate based on the {fmtTime(view.latest.time)} reading
            </span>
            {!forecast && <span>{prediction.pending ? 'Estimating…' : prediction.error || 'Forecast unavailable'}</span>}
          </span>
        )}
      </div>
      <LiveControls live={live} />
    </section>
  );
}
