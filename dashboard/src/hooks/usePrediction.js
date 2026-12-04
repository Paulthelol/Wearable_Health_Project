import { useCallback, useEffect, useRef, useState } from 'react';
import { fmtTime } from '../utils/glucose.js';

const FORECAST_ERRORS = {
  409: 'Needs 12 readings in this segment.',
  503: 'Model unavailable.',
};

function readForecastHistory(key) {
  if (!key) return new Map();
  try {
    const entries = JSON.parse(sessionStorage.getItem(key) ?? '[]');
    return new Map(entries.filter(entry =>
      Array.isArray(entry) && Number.isFinite(entry[0]) && Number.isFinite(entry[1])
    ));
  } catch {
    return new Map();
  }
}

export default function usePrediction(
  dataService, patientId, latest, { afterReading, onSettled, whenPaused }
) {
  const isSample = Boolean(dataService.samplePrediction);
  const historyKey = patientId ? `glucose-forecast-history:${isSample ? 'sample' : 'recorded'}:${patientId}` : null;
  const [lastSuccessfulForecast, setLastSuccessfulForecast] = useState(null);
  const [requestPending, setRequestPending] = useState(false);
  const [forecastError, setForecastError] = useState('');
  const [forecastHistory, setForecastHistory] = useState(() => readForecastHistory(historyKey));
  const inFlightRequest = useRef(null);
  const lastRequestedTime = useRef(null);

  useEffect(() => () => inFlightRequest.current?.controller.abort(), []);

  const needsSampleForecast = isSample && latest &&
    Date.parse(lastSuccessfulForecast?.based_on_time) !== latest.time;
  // The last successful estimate keeps the chart's forecast area in place.
  const lastForecast = needsSampleForecast
    ? dataService.samplePrediction(patientId, latest)
    : lastSuccessfulForecast;

  // Show "Estimating…" as soon as replay accepts a reading, before the request effect runs.
  const waitingToRequest = afterReading && latest != null && lastRequestedTime.current !== latest.time;
  const estimating = requestPending || waitingToRequest;
  const matchesLatest = latest && lastForecast && Date.parse(lastForecast.based_on_time) === latest.time;
  const forecast = matchesLatest && !estimating && !forecastError ? lastForecast : null;

  const targetTime = Date.parse(forecast?.prediction_time);
  const forecastValue = forecast?.predicted_glucose;
  useEffect(() => {
    if (!Number.isFinite(targetTime) || !Number.isFinite(forecastValue)) return;
    setForecastHistory(previous => previous.get(targetTime) === forecastValue
      ? previous
      : new Map(previous).set(targetTime, forecastValue));
  }, [targetTime, forecastValue]);

  useEffect(() => {
    if (!historyKey || !forecastHistory.size) return;
    try {
      sessionStorage.setItem(historyKey, JSON.stringify([...forecastHistory]));
    } catch {
      // Keep the current page's history in memory if storage is unavailable.
    }
  }, [historyKey, forecastHistory]);

  const refresh = useCallback(async () => {
    if (!latest) return;

    // Share a pending request for the same reading. Cancel it if a newer reading needs an estimate.
    const currentRequest = inFlightRequest.current;
    if (currentRequest?.time === latest.time && !currentRequest.controller.signal.aborted) {
      return currentRequest.promise;
    }
    currentRequest?.controller.abort();

    const nextRequest = { controller: new AbortController(), time: latest.time };
    const { signal } = nextRequest.controller;
    inFlightRequest.current = nextRequest;
    lastRequestedTime.current = latest.time;
    setRequestPending(true);
    setForecastError('');

    async function loadForecast() {
      try {
        const data = isSample
          ? dataService.samplePrediction(patientId, latest)
          : await dataService.getPrediction(patientId, { signal });
        if (signal.aborted) return;

        const basedOnTime = Date.parse(data.based_on_time);
        const predictionTime = Date.parse(data.prediction_time);
        if (
          data.patient_id !== patientId ||
          !(predictionTime > basedOnTime) ||
          !Number.isFinite(data.predicted_glucose)
        ) {
          throw new Error('Invalid forecast response');
        }
        setLastSuccessfulForecast(data);
      } catch (error) {
        if (!signal.aborted) {
          setForecastError(FORECAST_ERRORS[error.status] ?? 'Forecast could not load.');
        }
      } finally {
        if (!signal.aborted) setRequestPending(false);
        if (inFlightRequest.current === nextRequest) inFlightRequest.current = null;
      }
    }

    nextRequest.promise = loadForecast();
    return nextRequest.promise;
  }, [dataService, latest, patientId, isSample]);

  useEffect(() => {
    if (!afterReading) return;

    // Replay can send its next reading once this request succeeds or fails.
    let cancelled = false;
    refresh().then(() => {
      if (!cancelled) onSettled();
    });
    return () => { cancelled = true; };
  }, [afterReading, onSettled, refresh]);

  useEffect(() => {
    // Pausing before the first replayed reading can still trigger a forecast from history.
    if (whenPaused && latest && lastRequestedTime.current !== latest.time) refresh();
  }, [whenPaused, latest, refresh]);

  let note = 'From the latest reading';
  if (estimating) {
    note = 'Estimating…';
  } else if (forecastError) {
    note = forecastError;
  } else if (forecast) {
    note = `For ${fmtTime(Date.parse(forecast.prediction_time))}`;
  } else if (lastSuccessfulForecast) {
    note = 'New reading available.';
  }

  return {
    forecast,
    lastForecast,
    forecastHistory,
    note,
    error: forecastError,
    pending: estimating,
    hasResult: Boolean(lastForecast),
    refresh,
  };
}
