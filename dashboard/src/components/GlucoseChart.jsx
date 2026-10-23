import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  ReferenceArea,
} from 'recharts';

import { fmtTime, fmtDate } from '../utils/glucose.js';

const MAX_TIME_LABELS = 13;
const MIN_GLUCOSE = 0;
const MAX_GLUCOSE = 400;
const EDGE_PADDING_PERCENT = 0.015;

export default function GlucoseChart({
  points,
  start,
  end,
  hours,
}) {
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
          <h2>Blood glucose</h2>
          <p>
            Latest recorded {hours}-hour window · mg/dL
          </p>
        </div>

        <span className="legend">
          <i /> Glucose
        </span>
      </div>

      <div className="chart">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart
            data={chartPoints}
            margin={{
              top: 14,
              right: 12,
              left: 12,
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
              orientation="right"
              domain={[MIN_GLUCOSE, MAX_GLUCOSE]}
              ticks={[0, 40, 70, 180, 300, 400]}
              tick={{ fontSize: 12 }}
              tickMargin={10}
              width={50}
              allowDataOverflow
            />

            <Tooltip
              labelFormatter={fmtDate}
              formatter={(value, name, item) => [
                item.payload.glucose == null
                  ? 'No reading'
                  : `${item.payload.glucose} mg/dL`,
                'Glucose',
              ]}
            />

            {/* Illustrative glucose target range */}
            <ReferenceArea
              x1={displayStart}
              x2={displayEnd}
              y1={70}
              y2={180}
              fill="#e2f3eb"
              fillOpacity={0.7}
            />

            {/* Plot individual readings without connecting lines */}
            <Line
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
          </LineChart>
        </ResponsiveContainer>
      </div>

      <p className="note">
        Shaded band: illustrative 70–180 mg/dL range,
        not an individualized clinical target.
        Values outside 0–400 mg/dL are displayed at the nearest
        chart boundary. Missing glucose values are not interpolated.
        For exploration, not medical decision-making.
      </p>
    </section>
  );
}