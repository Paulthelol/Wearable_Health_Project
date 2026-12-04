import { fmtTime as time, whole as number } from '../utils/glucose.js';
import { SEVERITIES } from '../utils/flags.js';

const minute = 60_000;

// Paint the data layers in chart coordinates. Return geometry for pointer inspection.
export default function drawGlucoseChart(canvas, { view, forecast, lastForecast, flags, activeFlag, metric, loading }) {
  const ctx = canvas.getContext('2d');
  const latest = view.latest;
  const theme = getComputedStyle(canvas);
  const palette = {
    ink: '#152437', muted: '#526176', grid: '#e1e8ef', plot: '#203d5a',
    teal: '#08645a', band: '#e3f4ef',
    forecast: theme.getPropertyValue('--forecast').trim(), future: theme.getPropertyValue('--forecast-soft').trim(),
    critical: '#a11a31', warning: '#795000', info: '#1b469d',
    criticalFill: 'rgba(192, 42, 68, .08)', warningFill: 'rgba(191, 124, 0, .09)', infoFill: 'rgba(36, 89, 195, .08)'
  };
  const { width, height } = canvas.getBoundingClientRect();
  if (!width || !height) return;
  const pixelRatio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * pixelRatio);
  canvas.height = Math.round(height * pixelRatio);
  ctx.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
  ctx.lineJoin = 'round';
  ctx.lineCap = 'round';
  if (!view.valid.length) {
    write(loading ? 'Loading readings…' : 'No glucose readings in this window.',
      width / 2, height / 2, { fill: palette.muted, align: 'center', size: 13 });
    return null;
  }
  // Keep the horizon and scale from the last successful estimate while the next one is pending.
  const forecastTime = lastForecast
    ? latest.time + (Date.parse(lastForecast.prediction_time) - Date.parse(lastForecast.based_on_time))
    : view.end;
  const end = Math.max(view.end, forecastTime);
  const narrow = width < 480;
  const axisSize = narrow ? 13 : 14;
  const valueSize = narrow ? 18 : 20;
  const box = {
    left: metric ? 58 : narrow ? 17 : 25,
    right: width - 53,
    top: 34,
    bottom: height - 55
  };
  const min = Math.min(40, Math.floor(Math.min(...view.valid.map(p => p.glucose), lastForecast?.predicted_glucose ?? 40) / 10) * 10);
  const max = Math.max(240, Math.ceil(Math.max(...view.valid.map(p => p.glucose), lastForecast?.predicted_glucose ?? 240) / 40) * 40);
  const x = ms => box.left + (ms - view.start) / (end - view.start) * (box.right - box.left);
  const y = value => box.bottom - (value - min) / (max - min) * (box.bottom - box.top);
  const lastX = x(latest.time);
  const lastTime = time(latest.time);
  const timeBaseline = box.bottom + 22;
  if (lastForecast) {
    ctx.fillStyle = palette.future;
    ctx.fillRect(lastX, box.top, box.right - lastX, box.bottom - box.top);
  }
  ctx.fillStyle = palette.band;
  ctx.fillRect(box.left, y(180), x(view.end) - box.left, y(70) - y(180));
  line([[box.right, box.top], [box.right, box.bottom]], palette.grid, 1);
  write('mg/dL', box.right + 6, 20, { size: axisSize, weight: 700, fill: palette.plot });
  for (const tick of [...new Set([min, 70, 120, 180, max])].sort((a, b) => a - b)) {
    const threshold = tick === 70 || tick === 180;
    line([[box.left, y(tick)], [box.right, y(tick)]], threshold ? '#79a99e' : palette.grid, 1, threshold ? [3, 4] : []);
    line([[box.right, y(tick)], [box.right + 3, y(tick)]], threshold ? '#79a99e' : '#b6c3d2', 1);
    write(String(tick), box.right + 8, y(tick) + 4,
      { fill: threshold ? palette.teal : palette.muted, size: axisSize, weight: threshold ? 700 : 500 });
  }
  const measuredRight = x(view.end);
  const tickCount = Math.max(2, Math.min(6, Math.floor((measuredRight - box.left) / 108)));
  const forecastTimeLabel = lastForecast ? time(forecastTime) : '';
  const forecastTimeX = x(forecastTime) + 8;
  ctx.font = chartFont(axisSize, 700);
  const lastTimeHalf = ctx.measureText(lastTime).width / 2;
  const forecastTimeLeft = forecastTimeX - ctx.measureText(forecastTimeLabel).width;
  const lastTimeRight = lastX + lastTimeHalf;
  const stackForecastTime = forecastTimeLeft < lastTimeRight + 10;
  let previousTickRight = -Infinity;
  for (let i = 0; i < tickCount; i++) {
    const ms = view.start + (view.end - view.start) * i / tickCount;
    const tx = x(ms);
    const label = time(ms);
    ctx.font = chartFont(axisSize, 500);
    const labelWidth = ctx.measureText(label).width;
    const labelLeft = i ? tx - labelWidth / 2 : tx;
    const labelRight = labelLeft + labelWidth;
    const overlapsLatest = labelLeft < lastTimeRight + 10 && labelRight > lastX - lastTimeHalf - 10;
    const overlapsForecast = lastForecast && !stackForecastTime &&
      labelLeft < forecastTimeX + 10 && labelRight > forecastTimeLeft - 10;
    if (labelLeft < previousTickRight + 10 || overlapsLatest || overlapsForecast) continue;
    write(label, tx, timeBaseline, { fill: palette.muted, size: axisSize, weight: 500, align: i ? 'center' : 'left' });
    previousTickRight = labelRight;
  }
  const bandLabels = new Map();
  for (const flag of flags) {
    let startX = Math.max(box.left, x(flag.start));
    let endX = Math.min(measuredRight, x(flag.end));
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
  const metricY = metric ? drawMetric(view, metric, box, x, axisSize) : null;
  const hover = {
    box,
    points: view.points.map(reading => ({
      stamp: reading.time, x: x(reading.time), glucose: reading.glucose,
      glucoseY: Number.isFinite(reading.glucose) ? y(reading.glucose) : null,
      wearable: metric ? { label: metric.label, unit: metric.unit, value: reading[metric.key] } : null,
      wearableY: metricY && Number.isFinite(reading[metric.key]) ? metricY(reading[metric.key]) : null
    }))
  };
  let previous = null;
  for (const reading of view.valid) {
    const p = [x(reading.time), y(reading.glucose)];
    if (previous && reading.time - previous.time <= 30 * minute) line([previous.point, p], palette.plot, 2.6);
    circle(...p, narrow ? 2.4 : 2.7, palette.plot);
    previous = { time: reading.time, point: p };
  }
  const lastY = y(latest.glucose);
  const lastValueY = Math.max(box.top + valueSize, lastY - 13);
  circle(lastX, lastY, 6.5, palette.plot, '#fff', 2);
  write(number(latest.glucose), lastX - 8, lastValueY,
    { align: 'right', fill: palette.plot, size: valueSize, weight: 750, halo: true });
  write(lastTime, lastX, timeBaseline,
    { align: 'center', fill: palette.plot, size: axisSize, weight: 700 });
  if (forecast) {
    const fx = x(forecastTime);
    const fy = y(forecast.predicted_glucose);
    line([[lastX + 3, lastY], [fx, fy]], palette.forecast, 2.1, [4, 5]);
    ctx.beginPath();
    ctx.moveTo(fx, fy - 6); ctx.lineTo(fx + 6, fy); ctx.lineTo(fx, fy + 6); ctx.lineTo(fx - 6, fy); ctx.closePath();
    ctx.fillStyle = '#fff'; ctx.fill(); ctx.lineWidth = 2; ctx.strokeStyle = palette.forecast; ctx.stroke();
    const forecastValue = number(forecast.predicted_glucose);
    ctx.font = chartFont(valueSize, 750);
    let forecastValueY = Math.min(box.bottom - 4, fy + valueSize + 6);
    const valueSpacing = valueSize + 4;
    if (fx - lastX < ctx.measureText(forecastValue).width + 4 && Math.abs(forecastValueY - lastValueY) < valueSpacing) {
      forecastValueY = lastValueY + valueSpacing <= box.bottom - 4 ? lastValueY + valueSpacing : lastValueY - valueSpacing;
    }
    write(forecastValue, fx - 8, forecastValueY,
      { align: 'right', fill: palette.forecast, size: valueSize, weight: 750, halo: true });
    hover.points.push({ stamp: forecastTime, x: fx, glucose: forecast.predicted_glucose,
      glucoseY: fy, wearable: null, wearableY: null, estimate: true });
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
      const at = Math.max(box.left + halfWidth, Math.min(center, box.right - halfWidth));
      let row = 0;
      while (placed.some(item => item.row === row && Math.abs(item.at - at) < item.halfWidth + halfWidth + 4)) row++;
      const top = box.top + 5 + row * 24;
      if (top + 20 > box.bottom) continue;
      placed.push({ at, halfWidth, row });
      ctx.beginPath();
      ctx.roundRect(at - halfWidth, top, halfWidth * 2, 20, 4);
      ctx.fillStyle = active ? color : '#fff';
      ctx.fill();
      ctx.strokeStyle = color;
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.textAlign = 'center';
      ctx.fillStyle = active ? '#fff' : color;
      ctx.fillText(label, at, top + 15, halfWidth * 2 - 6);
    }
  }
  function drawMetric(view, metric, box, x, axisSize) {
    const points = view.points.filter(p => Number.isFinite(p[metric.key]));
    if (!points.length) return null;
    const values = points.map(p => p[metric.key]);
    const min = (metric.kind === 'line') ? Math.max(0, Math.floor(Math.min(...values) / 10) * 10 - 10) : 0;
    const max = Math.max(min + 10, Math.ceil(Math.max(...values) * 1.08 / 10) * 10);
    const y = value => box.bottom - (value - min) / (max - min) * (box.bottom - box.top);
    const measuredRight = x(view.end);
    const barWidth = Math.min(8, Math.max(2, (measuredRight - box.left) * .55 / points.length));
    write(metric.unit, box.left - 8, 20, { align: 'right', size: axisSize, weight: 700, fill: metric.color });
    for (const value of [min, max]) {
      write(number(value), box.left - 8, y(value) + 4, { align: 'right', size: axisSize, weight: 550, fill: metric.color });
    }
    let last = null;
    for (const p of points) {
      const at = [x(p.time), y(p[metric.key])];
      if (metric.kind === 'line') {
        if (last && p.time - last.time <= 30 * minute) line([last.at, at], metric.color, 2.4);
        else circle(...at, 2.2, metric.color);
        last = { time: p.time, at };
      } else {
        const left = Math.max(box.left, at[0] - barWidth / 2);
        const right = Math.min(measuredRight, at[0] + barWidth / 2);
        ctx.fillStyle = metric.color;
        ctx.fillRect(left, at[1], right - left, box.bottom - at[1]);
      }
    }
    return y;
  }
  function line(points, color, width, dash = []) {
    ctx.beginPath();
    ctx.strokeStyle = color; ctx.lineWidth = width; ctx.setLineDash(dash);
    points.forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
    ctx.stroke(); ctx.setLineDash([]);
  }
  function circle(x, y, r, fill, stroke, width = 1) {
    ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fillStyle = fill; ctx.fill();
    if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = width; ctx.stroke(); }
  }
  function chartFont(size, weight) {
    return weight + ' ' + size + 'px "Segoe UI", system-ui, sans-serif';
  }
  function write(text, x, y, { fill = palette.ink, align = 'left', size = 12, weight = 400, halo = false } = {}) {
    ctx.font = chartFont(size, weight);
    ctx.textAlign = align; ctx.fillStyle = fill;
    if (halo) { ctx.strokeStyle = '#fff'; ctx.lineWidth = 3.5; ctx.strokeText(text, x, y); }
    ctx.fillText(text, x, y);
  }
}
