import { useEffect, useState } from 'react';

const LOADING_PATIENTS = { data: [], loading: true, error: '' };

export function usePatients(dataService) {
  const [state, setState] = useState(LOADING_PATIENTS);
  useEffect(() => {
    const controller = new AbortController();
    dataService.listPatients({ signal: controller.signal })
      .then(data => {
        if (!controller.signal.aborted) setState({ dataService, data, loading: false, error: '' });
      })
      .catch(error => {
        if (!controller.signal.aborted) setState({ dataService, data: [], loading: false, error: error.message });
      });
    return () => controller.abort();
  }, [dataService]);
  return state.dataService === dataService ? state : LOADING_PATIENTS;
}
export function useGlucose(dataService, patientId) {
  const [state, setState] = useState({ data: null, loading: false, error: '' });
  useEffect(() => {
    if (!patientId) { setState({ data: null, loading: false, error: '' }); return; }
    const controller = new AbortController();
    setState({ data: null, loading: true, error: '' });
    dataService.getGlucose(patientId, { signal: controller.signal })
      .then(data => {
        if (!controller.signal.aborted) setState({ data, loading: false, error: '' });
      })
      .catch(error => {
        if (!controller.signal.aborted) setState({ data: null, loading: false, error: error.message });
      });
    return () => controller.abort();
  }, [dataService, patientId]);
  return state;
}
