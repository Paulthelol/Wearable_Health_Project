import {
  ComposedChart,
  Line,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  ReferenceArea,
} from 'recharts';

import { fmtTime, fmtDate } from '../utils/glucose.js';
import { METRICS } from '../utils/metrics.js';
import { SEVERITIES } from '../utils/flags.js';

const MAX_TIME_LABELS = 13;
const MIN_GLUCOSE = 0;
const MAX_GLUCOSE = 400;
const EDGE_PADDING_PERCENT = 0.015;

export default function GlucoseChart({
  points,
  start,
  end,
  hours,
  overlay = '',
  flags = [],
  activeFlag = null,
}) {
  // Optional wearable metric drawn on its own scale (left axis).
  const metric = METRICS[overlay];

  // Generate 13 evenly spaced timestamps across the actual selected window.
  const timeTicks = Array.from(
    { length: MAX_TIME_LABELS },
    (_, i) =>
      start + (i * (end - start)) / (MAX_TIME_LABELS - 1)
  );

  // Extend the displayed time domain slightly so points at the beginning
  // and end of the selected window are not clipped by the graph edges.
  const edgePadding = (end - start) * EDGE_PADDING_PERCENT;
  const displayStart = start - edgePadding;
  const displayEnd = end + edgePadding;

  // Flagged periods, kept inside the visible window. A flag at a single
  // reading still gets a thin band so it can be seen.
  const minBand = (end - start) * 0.006;
  const flagBands = flags.map((flag) => {
    const from = Math.max(flag.start, displayStart);
    const to = Math.min(flag.end, displayEnd);
    const middle = (from + to) / 2;
    return to - from < minBand
      ? { ...flag, x1: middle - minBand / 2, x2: middle + minBand / 2 }
      : { ...flag, x1: from, x2: to };
  });

  // One number label per time span ("1, 2" when flags cover the same span),
  // stacked a row lower when it would sit on top of a nearby label.
  const labelGap = (end - start) * 0.05;
  const placed = [];
  flagBands.forEach((band) => {
    const same = placed.find((label) => label.x1 === band.x1 && label.x2 === band.x2);
    if (same) {
      same.text += `, ${band.number}`;
      band.label = null;
      return;
    }
    const center = (band.x1 + band.x2) / 2;
    const taken = placed.filter((label) => Math.abs(label.center - center) < labelGap).map((label) => label.row);
    let row = 0;
    while (taken.includes(row)) row += 1;
    band.label = { x1: band.x1, x2: band.x2, center, row, text: String(band.number) };
    placed.push(band.label);
  });

  // Cap only the plotted glucose value. The original glucose measurement
  // remains available for statistics and tooltip display.
  const chartPoints = points.map((point) => ({
    ...point,
    displayGlucose:
      point.glucose == null
        ? null
        : Math.max(
            MIN_GLUCOSE,
            Math.min(MAX_GLUCOSE, point.glucose)
          ),
  }));

  return (
    <section className="chart-card">
      <div className="chart-title">
        <div>
          <h2>Blood glucose{metric && ` vs ${metric.label.toLowerCase()}`}</h2>
          <p>
            Latest recorded {hours}-hour window · mg/dL
          </p>
        </div>

        <span className="legend">
          <span className="legend-item"><i /> Glucose</span>
          {flags.length > 0 && (
            <span className="legend-item"><i className="flag-swatch" /> Flagged period</span>
          )}
          {metric && (
            <span className="legend-item">
              <i className={metric.kind} style={{ background: metric.color }} />
              {metric.label.toLowerCase().includes(metric.unit) ? metric.label : `${metric.label} (${metric.unit})`}
            </span>
          )}
        </span>
      </div>

      <div className="chart">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart
            data={chartPoints}
            margin={{
              top: 14,
              right: 12,
              left: metric ? 0 : 12,
              bottom: 10,
            }}
          >
            <CartesianGrid
              stroke="#e9edf2"
              vertical={false}
            />

            <XAxis
              dataKey="time"
              type="number"
              scale="time"
              domain={[displayStart, displayEnd]}
              ticks={timeTicks}
              tickFormatter={fmtTime}
              tick={{ fontSize: 12 }}
              tickMargin={10}
              minTickGap={5}
              allowDataOverflow
            />

            <YAxis
              yAxisId="glucose"
              orientation="right"
              domain={[MIN_GLUCOSE, MAX_GLUCOSE]}
              ticks={[0, 40, 70, 180, 300, 400]}
              tick={{ fontSize: 12 }}
              tickMargin={10}
              width={50}
              allowDataOverflow
            />

            {metric && (
              <YAxis
                yAxisId="metric"
                orientation="left"
                domain={metric.kind === 'line' ? ['dataMin - 10', 'dataMax + 10'] : [0, 'auto']}
                allowDecimals={false}
                tick={{ fontSize: 12, fill: metric.color }}
                tickMargin={6}
                width={50}
              />
            )}

            <Tooltip
              labelFormatter={fmtDate}
              formatter={(value, name, item) => {
                if (metric && item.dataKey === metric.key) {
                  return [value == null ? 'No reading' : `${value.toLocaleString()} ${metric.unit}`, metric.label];
                }
                return [
                  item.payload.glucose == null
                    ? 'No reading'
                    : `${item.payload.glucose} mg/dL`,
                  'Glucose',
                ];
              }}
            />

            {/* Illustrative glucose target range */}
            <ReferenceArea
              yAxisId="glucose"
              x1={displayStart}
              x2={displayEnd}
              y1={70}
              y2={180}
              fill="#e2f3eb"
              fillOpacity={0.7}
            />

            {/* Flagged periods, numbered to match the flag list */}
            {flagBands.map((flag) => {
              const { color } = SEVERITIES[flag.severity];
              const active = activeFlag === flag.number;
              return (
                <ReferenceArea
                  key={flag.number}
                  yAxisId="glucose"
                  x1={flag.x1}
                  x2={flag.x2}
                  y1={MIN_GLUCOSE}
                  y2={MAX_GLUCOSE}
                  fill={color}
                  fillOpacity={active ? 0.26 : 0.1}
                  stroke={color}
                  strokeOpacity={active ? 0.9 : 0.35}
                  strokeDasharray={active ? undefined : '4 3'}
                  ifOverflow="hidden"
                  className={`flag-band ${flag.severity}${active ? ' active' : ''}`}
                  label={flag.label && {
                    value: flag.label.text,
                    position: 'insideTop',
                    offset: 5 + flag.label.row * 18,
                    fill: color,
                    fontSize: 12,
                    fontWeight: 800,
                  }}
                />
              );
            })}

            {/* Compared metric sits behind the glucose readings */}
            {metric?.kind === 'bar' && (
              <Bar
                yAxisId="metric"
                dataKey={metric.key}
                fill={metric.color}
                fillOpacity={0.35}
                maxBarSize={8}
                isAnimationActive={false}
              />
            )}
            {metric?.kind === 'line' && (
              <Line
                yAxisId="metric"
                type="monotone"
                dataKey={metric.key}
                stroke={metric.color}
                strokeWidth={2}
                strokeOpacity={0.8}
                dot={false}
                connectNulls={false}
                isAnimationActive={false}
              />
            )}

            {/* Plot individual readings without connecting lines */}
            <Line
              yAxisId="glucose"
              type="linear"
              dataKey="displayGlucose"
              stroke="#167d68"
              strokeWidth={0}
              dot={{
                r: 3,
                fill: '#167d68',
                strokeWidth: 0,
              }}
              activeDot={{
                r: 5,
              }}
              connectNulls={false}
              isAnimationActive={false}
              legendType="circle"
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>

      <p className="note">
        Shaded band: illustrative 70–180 mg/dL range,
        not an individualized clinical target.
        Values outside 0–400 mg/dL are displayed at the nearest
        chart boundary. Missing glucose values are not interpolated.
        For exploration, not medical decision-making.
        {flags.length > 0 && ' Numbered bands are flagged periods; details are listed below the chart.'}
        {metric && ` ${metric.label} uses the left axis${metric.kind === 'bar' ? ' (amount per reading interval)' : ''}.`}
      </p>
    </section>
  );
}