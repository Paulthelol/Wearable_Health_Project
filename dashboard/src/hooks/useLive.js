import { useCallback, useEffect, useRef, useState } from 'react';
import { dataService } from '../services/api.js';

// Seconds between replayed readings (each one is 15 min of real time).
export const SPEEDS = { normal: { label: '1 reading / sec', ms: 1000 }, fast: { label: '4 readings / sec', ms: 250 } };

const EMPTY = { status: 'idle', queue: [], index: 0, readings: [], flags: [], ongoing: [], error: '' };

// Live replay: GET /live gives the readings that come after the history, and
// each one is sent to POST /readings in order, like a sensor would. The API
// answers with the flags that reading finalized and the events still going.
//
// The server remembers what it has been sent, so only readings newer than the
// history are queued (after a page reload the replay continues where it was),
// and a reading is never sent twice: pausing or changing speed waits for the
// reading in flight instead of cancelling it.
export function useLiveFeed(patientId, historyEnd) {
  const [state, setState] = useState(EMPTY);
  const [speed, setSpeed] = useState('normal');
  const session = useRef(0); // bumped on patient change so late answers are ignored
  const inFlight = useRef(false);

  useEffect(() => {
    const mine = ++session.current;
    inFlight.current = false;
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
    return () => controller.abort();
  }, [patientId, historyEnd]);

  const { status, index, queue } = state;
  useEffect(() => {
    if (status !== 'playing' || inFlight.current) return undefined;
    if (index >= queue.length) {
      setState(s => ({ ...s, status: 'done' }));
      return undefined;
    }
    const mine = session.current;
    const timer = setTimeout(async () => {
      inFlight.current = true;
      const reading = queue[index];
      try {
        const result = await dataService.postReading(patientId, reading);
        if (session.current !== mine) return;
        setState(s => (s.index !== index ? s : {
          ...s,
          index: index + 1,
          readings: [...s.readings, reading],
          flags: [...s.flags, ...(result.flags || [])],
          ongoing: result.ongoing || [],
        }));
      } catch (error) {
        if (session.current === mine) setState(s => ({ ...s, status: 'error', error: error.message }));
      } finally {
        if (session.current === mine) inFlight.current = false;
      }
    }, SPEEDS[speed].ms);
    return () => clearTimeout(timer);
  }, [status, index, queue, speed, patientId]);

  const play = useCallback(() => setState(s => (['ready', 'paused', 'error'].includes(s.status) && s.queue.length
    ? { ...s, status: 'playing', error: '' } : s)), []);
  const pause = useCallback(() => setState(s => (s.status === 'playing' ? { ...s, status: 'paused' } : s)), []);

  return { ...state, total: state.queue.length, played: state.index, speed, setSpeed, play, pause };
}

// POST /analysis on demand ("Get AI insights"). Cleared when the patient changes.
export function useAnalysis(patientId) {
  const [state, setState] = useState({ status: 'idle', data: null, error: '', basedOn: null });
  const controller = useRef(null);

  useEffect(() => {
    setState({ status: 'idle', data: null, error: '', basedOn: null });
    return () => controller.current?.abort();
  }, [patientId]);

  const run = useCallback((payload, basedOn) => {
    controller.current?.abort();
    controller.current = new AbortController();
    setState(s => ({ ...s, status: 'loading', error: '' }));
    dataService.analyze(patientId, payload, { signal: controller.current.signal })
      .then(data => setState({ status: 'done', data, error: '', basedOn }))
      .catch(error => {
        if (error.name !== 'AbortError') setState(s => ({ ...s, status: 'error', error: error.message }));
      });
  }, [patientId]);

  return { ...state, run };
}
