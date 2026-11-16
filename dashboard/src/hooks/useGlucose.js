import { useEffect, useState } from 'react';
import { dataService } from '../services/api.js';
export function usePatients() {
  const [state, setState] = useState({ data: [], loading: true, error: '' });
  useEffect(() => {
    const controller = new AbortController();
    dataService.listPatients({ signal: controller.signal })
      .then(data => setState({ data, loading: false, error: '' }))
      .catch(error => { if (error.name !== 'AbortError') setState({ data: [], loading: false, error: error.message }); });
    return () => controller.abort();
  }, []);
  return state;
}
export function useGlucose(patientId) {
  const [state, setState] = useState({ data: null, loading: false, error: '' });
  useEffect(() => {
    if (!patientId) { setState({ data: null, loading: false, error: '' }); return; }
    const controller = new AbortController();
    setState({ data: null, loading: true, error: '' });
    dataService.getGlucose(patientId, { signal: controller.signal })
      .then(data => setState({ data, loading: false, error: '' }))
      .catch(error => { if (error.name !== 'AbortError') setState({ data: null, loading: false, error: error.message }); });
    return () => controller.abort();
  }, [patientId]);
  return state;
}
