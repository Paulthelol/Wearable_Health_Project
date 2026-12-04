import { fmtTime as time, whole as number } from '../utils/glucose.js';
import { SEVERITIES } from '../utils/flags.js';

const MAX_CONNECTED_GAP_MS = 30 * 60_000;
const FORECAST_DASH = [4, 5];

// Paint the chart and return the point positions used by the hover tooltip.
export default function drawGlucoseChart(
  canvas,
  { view, forecast, lastForecast, forecastHistory, flags, activeFlag, metric, loading }
) {
  const ctx = canvas.getContext('2d');
  const latest = view.latest;
  const theme = getComputedStyle(canvas);
  const palette = {
    ink: '#152437', muted: '#526176', grid: '#e1e8ef', plot: '#203d5a',
    teal: '#08645a', band: '#e3f4ef',
    forecast: theme.getPropertyValue('--forecast').trim(),
    future: theme.getPropertyValue('--forecast-soft').trim(),
    critical: '#a11a31', warning: '#795000', info: '#1b469d',
    criticalFill: 'rgba(192, 42, 68, .08)',
    warningFill: 'rgba(191, 124, 0, .09)',
    infoFill: 'rgba(36, 89, 195, .08)',
  };
  const { width, height } = canvas.getBoundingClientRect();
  if (!width || !height) return;

  // Use CSS pixels for layout and device pixels for a sharp canvas.
  const pixelRatio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * pixelRatio);
  canvas.height = Math.round(height * pixelRatio);
  ctx.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
  ctx.lineJoin = 'round';
  ctx.lineCap = 'round';

  // Keep the horizon and scale from the last successful estimate while the next one is pending.
  const forecastTime = lastForecast
    ? latest.time + (Date.parse(lastForecast.prediction_time) - Date.parse(lastForecast.based_on_time))
    : view.end;
  const plotEnd = Math.max(view.end, forecastTime);

  // Include saved forecasts in the shaded area and use the live result for its target time.
  const estimates = forecastHistory.filter(point => point.time <= plotEnd &&
    (!lastForecast || point.time !== forecastTime));
  if (forecast) {
    estimates.push({ time: forecastTime, glucose: forecast.predicted_glucose });
    estimates.sort((a, b) => a.time - b.time);
  }
  if (!latest && !estimates.length) {
    write(loading ? 'Loading readings…' : 'No glucose readings in this window.',
      width / 2, height / 2, { fill: palette.muted, align: 'center', size: 13 });
    return null;
  }

  const isNarrow = width < 480;
  const axisSize = isNarrow ? 13 : 14;
  const valueSize = isNarrow ? 18 : 20;
  const box = {
    left: metric ? 58 : isNarrow ? 17 : 25,
    right: width - 53,
    top: 34,
    bottom: height - 55,
  };
  const glucoseValues = [...view.valid, ...estimates].map(point => point.glucose);
  const minGlucose = Math.min(
    40,
    Math.floor(Math.min(...glucoseValues, lastForecast?.predicted_glucose ?? 40) / 10) * 10
  );
  const maxGlucose = Math.max(
    240,
    Math.ceil(Math.max(...glucoseValues, lastForecast?.predicted_glucose ?? 240) / 40) * 40
  );
  const timeToX = ms => box.left + (ms - view.start) / (plotEnd - view.start) * (box.right - box.left);
  const glucoseToY = value => box.bottom - (value - minGlucose) / (maxGlucose - minGlucose) * (box.bottom - box.top);
  const latestX = latest && timeToX(latest.time);
  const latestTimeLabel = latest ? time(latest.time) : '';
  const timeBaseline = box.bottom + 22;

  // Paint the forecast area and glucose target range before drawing the data.
  if (lastForecast) {
    ctx.fillStyle = palette.future;
    ctx.fillRect(latestX, box.top, box.right - latestX, box.bottom - box.top);
  }
  ctx.fillStyle = palette.band;
  ctx.fillRect(box.left, glucoseToY(180), timeToX(view.end) - box.left, glucoseToY(70) - glucoseToY(180));
  line([[box.right, box.top], [box.right, box.bottom]], palette.grid, 1);
  write('mg/dL', box.right + 6, 20, { size: axisSize, weight: 700, fill: palette.plot });
  const glucoseTicks = [...new Set([minGlucose, 70, 120, 180, maxGlucose])].sort((a, b) => a - b);
  for (const tick of glucoseTicks) {
    const isThreshold = tick === 70 || tick === 180;
    const tickY = glucoseToY(tick);
    line([[box.left, tickY], [box.right, tickY]], isThreshold ? '#79a99e' : palette.grid, 1, isThreshold ? [3, 4] : []);
    line([[box.right, tickY], [box.right + 3, tickY]], isThreshold ? '#79a99e' : '#b6c3d2', 1);
    write(String(tick), box.right + 8, tickY + 4, {
      fill: isThreshold ? palette.teal : palette.muted,
      size: axisSize,
      weight: isThreshold ? 700 : 500,
    });
  }

  // Give the latest reading and forecast time priority when axis labels compete for space.
  const measuredRight = timeToX(view.end);
  const tickCount = Math.max(2, Math.min(6, Math.floor((measuredRight - box.left) / 108)));
  const forecastTimeLabel = lastForecast ? time(forecastTime) : '';
  const forecastTimeX = timeToX(forecastTime) + 8;
  ctx.font = chartFont(axisSize, 700);
  const latestLabelHalfWidth = ctx.measureText(latestTimeLabel).width / 2;
  const forecastTimeLeft = forecastTimeX - ctx.measureText(forecastTimeLabel).width;
  const latestLabelRight = latestX + latestLabelHalfWidth;
  const stackForecastTime = forecastTimeLeft < latestLabelRight + 10;
  let previousTickRight = -Infinity;
  for (let index = 0; index < tickCount; index++) {
    const tickTime = view.start + (view.end - view.start) * index / tickCount;
    const tickX = timeToX(tickTime);
    const label = time(tickTime);
    ctx.font = chartFont(axisSize, 500);
    const labelWidth = ctx.measureText(label).width;
    const labelLeft = index ? tickX - labelWidth / 2 : tickX;
    const labelRight = labelLeft + labelWidth;
    const overlapsLatest = latest && labelLeft < latestLabelRight + 10 &&
      labelRight > latestX - latestLabelHalfWidth - 10;
    const overlapsForecast = lastForecast && !stackForecastTime &&
      labelLeft < forecastTimeX + 10 && labelRight > forecastTimeLeft - 10;
    if (labelLeft < previousTickRight + 10 || overlapsLatest || overlapsForecast) continue;
    write(label, tickX, timeBaseline, { fill: palette.muted, size: axisSize, weight: 500, align: index ? 'center' : 'left' });
    previousTickRight = labelRight;
  }

  // Group flags that share a band and give single-timestamp flags a visible width.
  const bandLabels = new Map();
  for (const flag of flags) {
    let startX = Math.max(box.left, timeToX(flag.start));
    let endX = Math.min(measuredRight, timeToX(flag.end));
    if (endX - startX < 4) {
      startX = Math.max(box.left, Math.min(measuredRight - 4, (startX + endX) / 2 - 2));
      endX = startX + 4;
    }
    const highlight = flag.number === activeFlag;
    const color = palette[flag.severity];
    ctx.fillStyle = palette[flag.severity + 'Fill'];
    ctx.fillRect(startX, box.top, endX - startX, box.bottom - box.top);
    if (highlight) {
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.5;
      ctx.strokeRect(startX, box.top, endX - startX, box.bottom - box.top);
    }
    const key = startX + ':' + endX;
    const band = bandLabels.get(key) ?? { center: (startX + endX) / 2, flags: [], active: false };
    band.flags.push(flag);
    band.active ||= highlight;
    bandLabels.set(key, band);
  }
  // Wearables use their own vertical scale. Record both scales for the tooltip.
  const metricToY = metric ? drawWearableMetric(view, metric, box, timeToX, axisSize) : null;
  const hover = {
    box,
    points: view.points.map(reading => ({
      stamp: reading.time,
      x: timeToX(reading.time),
      glucose: reading.glucose,
      glucoseY: Number.isFinite(reading.glucose) ? glucoseToY(reading.glucose) : null,
      wearable: metric ? { label: metric.label, unit: metric.unit, value: reading[metric.key] } : null,
      wearableY: metricToY && Number.isFinite(reading[metric.key]) ? metricToY(reading[metric.key]) : null,
    })),
  };

  // Break the measured trace at gaps longer than 30 minutes.
  let previousReading = null;
  for (const reading of view.valid) {
    const point = [timeToX(reading.time), glucoseToY(reading.glucose)];
    if (previousReading && reading.time - previousReading.time <= MAX_CONNECTED_GAP_MS) {
      line([previousReading.point, point], palette.plot, 2.6);
    }
    circle(...point, isNarrow ? 2.4 : 2.7, palette.plot);
    previousReading = { time: reading.time, point };
  }

  const latestY = latest && glucoseToY(latest.glucose);
  // Continue a recent forecast path through the shaded area. If there's a gap
  // before that area, start the projection from the latest measured point.
  const estimateSegments = [];
  let previousEstimateTime = -Infinity;
  for (const { time, glucose } of estimates) {
    const isFutureEstimate = lastForecast && time > latest.time;
    const continuesProjection = isFutureEstimate && previousEstimateTime >= latest.time - MAX_CONNECTED_GAP_MS;
    if (!continuesProjection && time - previousEstimateTime > MAX_CONNECTED_GAP_MS) {
      estimateSegments.push(isFutureEstimate ? [[latestX + 3, latestY]] : []);
    }
    estimateSegments.at(-1).push([timeToX(time), glucoseToY(glucose)]);
    previousEstimateTime = time;
  }
  for (const segment of estimateSegments) {
    if (segment.length > 1) line(segment, palette.forecast, 2.1, FORECAST_DASH);
    else circle(...segment[0], 3, palette.forecast);
  }

  const latestValueY = latest && Math.max(box.top + valueSize, latestY - 13);
  if (latest) {
    circle(latestX, latestY, 6.5, palette.plot, '#fff', 2);
    write(number(latest.glucose), latestX - 8, latestValueY, {
      align: 'right', fill: palette.plot, size: valueSize, weight: 750, halo: true,
    });
    write(latestTimeLabel, latestX, timeBaseline, { align: 'center', fill: palette.plot, size: axisSize, weight: 700 });
  }

  // Mark the newest estimate at the end of the projection.
  if (forecast) {
    const forecastX = timeToX(forecastTime);
    const forecastY = glucoseToY(forecast.predicted_glucose);
    ctx.beginPath();
    ctx.moveTo(forecastX, forecastY - 6);
    ctx.lineTo(forecastX + 6, forecastY);
    ctx.lineTo(forecastX, forecastY + 6);
    ctx.lineTo(forecastX - 6, forecastY);
    ctx.closePath();
    ctx.fillStyle = '#fff';
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = palette.forecast;
    ctx.stroke();

    // Move the forecast value label if it would cover the latest measured value.
    const forecastValueLabel = number(forecast.predicted_glucose);
    ctx.font = chartFont(valueSize, 750);
    let forecastValueY = Math.min(box.bottom - 4, forecastY + valueSize + 6);
    const valueSpacing = valueSize + 4;
    if (
      forecastX - latestX < ctx.measureText(forecastValueLabel).width + 4 &&
      Math.abs(forecastValueY - latestValueY) < valueSpacing
    ) {
      forecastValueY = latestValueY + valueSpacing <= box.bottom - 4
        ? latestValueY + valueSpacing
        : latestValueY - valueSpacing;
    }
    write(forecastValueLabel, forecastX - 8, forecastValueY, {
      align: 'right', fill: palette.forecast, size: valueSize, weight: 750, halo: true,
    });
    hover.points.push({
      stamp: forecastTime,
      x: forecastX,
      glucose: forecast.predicted_glucose,
      glucoseY: forecastY,
      wearable: null,
      wearableY: null,
      estimate: true,
    });
  }
  if (lastForecast) {
    write(forecastTimeLabel, forecastTimeX, timeBaseline + (stackForecastTime ? 19 : 0),
      { align: 'right', fill: palette.forecast, size: axisSize, weight: 700 });
  }
  drawFlagLabels(bandLabels.values(), box);
  return hover;

  function drawFlagLabels(bands, box) {
    const placed = [];
    for (const { center, flags, active } of bands) {
      const label = flags.map(flag => flag.number).join(', ');
      const severity = flags.reduce((highest, flag) =>
        SEVERITIES[flag.severity].rank > SEVERITIES[highest].rank ? flag.severity : highest, 'info');
      const color = palette[severity];
      ctx.font = chartFont(13, 750);
      const halfWidth = Math.min((box.right - box.left) / 2, Math.max(10, ctx.measureText(label).width / 2 + 6));
      const labelX = Math.max(box.left + halfWidth, Math.min(center, box.right - halfWidth));

      // Stack labels onto the first row with enough horizontal space.
      let row = 0;
      while (placed.some(item => item.row === row && Math.abs(item.x - labelX) < item.halfWidth + halfWidth + 4)) {
        row++;
      }
      const top = box.top + 5 + row * 24;
      if (top + 20 > box.bottom) continue;
      placed.push({ x: labelX, halfWidth, row });

      ctx.beginPath();
      ctx.roundRect(labelX - halfWidth, top, halfWidth * 2, 20, 4);
      ctx.fillStyle = active ? color : '#fff';
      ctx.fill();
      ctx.strokeStyle = color;
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.textAlign = 'center';
      ctx.fillStyle = active ? '#fff' : color;
      ctx.fillText(label, labelX, top + 15, halfWidth * 2 - 6);
    }
  }

  function drawWearableMetric(view, metric, box, timeToX, axisSize) {
    const points = view.points.filter(reading => Number.isFinite(reading[metric.key]));
    if (!points.length) return null;

    // The heart-rate line has a data-dependent lower bound. Bars start at zero.
    const values = points.map(reading => reading[metric.key]);
    const min = metric.kind === 'line' ? Math.max(0, Math.floor(Math.min(...values) / 10) * 10 - 10) : 0;
    const max = Math.max(min + 10, Math.ceil(Math.max(...values) * 1.08 / 10) * 10);
    const metricToY = value => box.bottom - (value - min) / (max - min) * (box.bottom - box.top);
    const measuredRight = timeToX(view.end);
    const barWidth = Math.min(8, Math.max(2, (measuredRight - box.left) * .55 / points.length));
    write(metric.unit, box.left - 8, 20, { align: 'right', size: axisSize, weight: 700, fill: metric.color });
    for (const value of [min, max]) {
      write(number(value), box.left - 8, metricToY(value) + 4, {
        align: 'right', size: axisSize, weight: 550, fill: metric.color,
      });
    }

    let previousReading = null;
    for (const reading of points) {
      const point = [timeToX(reading.time), metricToY(reading[metric.key])];
      if (metric.kind === 'line') {
        if (previousReading && reading.time - previousReading.time <= MAX_CONNECTED_GAP_MS) {
          line([previousReading.point, point], metric.color, 2.4);
        } else {
          circle(...point, 2.2, metric.color);
        }
        previousReading = { time: reading.time, point };
      } else {
        const [barX, barTop] = point;
        const left = Math.max(box.left, barX - barWidth / 2);
        const right = Math.min(measuredRight, barX + barWidth / 2);
        ctx.fillStyle = metric.color;
        ctx.fillRect(left, barTop, right - left, box.bottom - barTop);
      }
    }
    return metricToY;
  }

  function line(points, color, width, dash = []) {
    ctx.beginPath();
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.setLineDash(dash);
    points.forEach(([x, y], index) => {
      if (index === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
    ctx.setLineDash([]);
  }

  function circle(x, y, radius, fill, stroke, width = 1) {
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, Math.PI * 2);
    ctx.fillStyle = fill;
    ctx.fill();
    if (stroke) {
      ctx.strokeStyle = stroke;
      ctx.lineWidth = width;
      ctx.stroke();
    }
  }

  function chartFont(size, weight) {
    return weight + ' ' + size + 'px "Segoe UI", system-ui, sans-serif';
  }

  function write(text, x, y, { fill = palette.ink, align = 'left', size = 12, weight = 400, halo = false } = {}) {
    ctx.font = chartFont(size, weight);
    ctx.textAlign = align;
    ctx.fillStyle = fill;
    if (halo) {
      ctx.strokeStyle = '#fff';
      ctx.lineWidth = 3.5;
      ctx.strokeText(text, x, y);
    }
    ctx.fillText(text, x, y);
  }
}
