import { useCallback, useEffect, useRef, useState } from 'react';

// Seconds between replayed readings (each one is 15 min of real time).
export const SPEEDS = { normal: { label: '1 reading/s', ms: 1000 }, fast: { label: '4 readings/s', ms: 250 } };

const EMPTY = { status: 'idle', phase: 'idle', queue: [], index: 0, readings: [], flags: [], ongoing: [], error: '' };

// Live replay: GET /live gives the readings that come after the history, and
// each one is sent to POST /readings in order, like a sensor would. The API
// answers with the flags that reading finalized and the events still going.
//
// The server remembers what it has been sent, so only readings newer than the
// history are queued (after a page reload the replay continues where it was),
// and a reading is never sent twice: pausing or changing speed waits for the
// reading in flight instead of cancelling it. The dashboard settles its
// forecast before replay sends another reading.
export function useLiveFeed(dataService, patientId, historyEnd) {
  const [state, setState] = useState(EMPTY);
  const [speed, setSpeed] = useState('normal');
  const session = useRef(0); // bumped on patient change so late answers are ignored
  const lastSent = useRef(null);

  useEffect(() => {
    const mine = ++session.current;
    lastSent.current = null;
    setState(EMPTY);
    if (!patientId || !Number.isFinite(historyEnd)) return undefined;

    const controller = new AbortController();
    setState({ ...EMPTY, status: 'loading' });
    dataService.getLive(patientId, { signal: controller.signal })
      .then(readings => {
        if (session.current !== mine) return;
        const queue = readings.filter(reading => Date.parse(reading.timestamp) > historyEnd);
        setState({ ...EMPTY, status: queue.length ? 'ready' : 'empty', queue });
      })
      .catch(error => {
        if (error.name === 'AbortError' || session.current !== mine) return;
        // No live data for this patient is not an error worth shouting about.
        setState({ ...EMPTY, status: error.status === 404 ? 'empty' : 'error', error: error.message });
      });
    return () => {
      session.current++;
      controller.abort();
    };
  }, [dataService, patientId, historyEnd]);

  const { status, phase, index, queue } = state;
  useEffect(() => {
    if (status !== 'playing' || phase !== 'idle') return undefined;
    if (index >= queue.length) {
      setState(s => ({ ...s, status: 'done' }));
      return undefined;
    }
    const mine = session.current;
    // Count time spent sending and forecasting toward the selected interval.
    const elapsed = lastSent.current === null ? 0 : performance.now() - lastSent.current;
    const delay = Math.max(0, SPEEDS[speed].ms - elapsed);
    const timer = setTimeout(async () => {
      lastSent.current = performance.now();
      setState(s => ({ ...s, phase: 'sending' }));
      const reading = queue[index];
      try {
        const result = await dataService.postReading(patientId, reading);
        if (session.current !== mine) return;
        setState(s => ({
          ...s,
          phase: 'forecast',
          index: index + 1,
          readings: [...s.readings, reading],
          flags: [...s.flags, ...(result.flags || [])],
          ongoing: result.ongoing || [],
        }));
      } catch (error) {
        if (session.current === mine) {
          setState(s => ({
            ...s,
            phase: 'idle',
            status: s.status === 'paused' ? 'paused' : 'error',
            error: error.message,
          }));
        }
      }
    }, delay);
    return () => clearTimeout(timer);
  }, [status, phase, index, queue, speed, dataService, patientId]);

  const play = useCallback(() => setState(s => (['ready', 'paused', 'error'].includes(s.status) && s.queue.length
    ? { ...s, status: 'playing', error: '' } : s)), []);
  const pause = useCallback(() => setState(s => (s.status === 'playing' ? { ...s, status: 'paused' } : s)), []);
  const forecastSettled = useCallback(() => setState(s => (
    s.phase === 'forecast' ? { ...s, phase: 'idle' } : s
  )), []);

  return { ...state, total: state.queue.length, played: state.index, speed, setSpeed, play, pause, forecastSettled };
}

// POST /analysis on demand ("Get AI insights"). Cleared when the patient changes.
export function useAnalysis(dataService, patientId, hours) {
  const [state, setState] = useState({ status: 'idle', data: null, error: '', basedOn: null });
  const controller = useRef(null);

  useEffect(() => {
    setState({ status: 'idle', data: null, error: '', basedOn: null });
    return () => controller.current?.abort();
  }, [dataService, patientId, hours]);

  const run = useCallback((payload, basedOn) => {
    controller.current?.abort();
    const request = new AbortController();
    controller.current = request;
    setState(s => ({ ...s, status: 'loading', error: '' }));
    dataService.analyze(patientId, payload, { signal: request.signal, basedOn })
      .then(data => {
        if (!request.signal.aborted) setState({ status: 'done', data, error: '', basedOn });
      })
      .catch(error => {
        if (!request.signal.aborted) setState(s => ({ ...s, status: 'error', error: error.message }));
      });
  }, [dataService, patientId]);

  return { ...state, run };
}
