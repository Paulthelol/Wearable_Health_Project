# Modular CGM Dashboard

React/Vite dashboard with presentation, hooks, data access and transformations separated. Uses **synthetic demo data** until a backend is connected.

## Run
```bash
npm install
npm run dev
```
Copy `.env.example` to `.env.local`, then set `VITE_DATA_SOURCE=api` to connect to a backend. Restart Vite after changing environment variables. `VITE_API_BASE_URL=/api` uses the Vite development proxy to `http://localhost:8000`; update `vite.config.js` for a different backend address. The frontend does not read raw CSVs or run normalization.

## Proposed API contract

`GET /api/patients`:
```json
[{"id":"HUPA0001P","label":"HUPA0001P"}]
```

`GET /api/patients/HUPA0001P/glucose?hours=24`:
```json
{
  "patientId": "HUPA0001P",
  "start": "2018-06-26T18:00:00Z",
  "end": "2018-06-27T18:00:00Z",
  "readings": [
    {"timestamp":"2018-06-26T18:00:00Z","glucose":115,"heartRate":82,"calories":6.4,"steps":34},
    {"timestamp":"2018-06-26T18:15:00Z","glucose":null,"heartRate":null,"calories":7.7,"steps":0}
  ]
}
```
The backend chooses the window ending at the patient's latest valid reading, applies patient-level access control, validates/normalizes measurements, and returns chronological points. Use ISO 8601 timestamps with explicit timezone (`Z` or offset); establish the source dataset timezone before conversion. Null glucose represents a missing measurement. To show gaps when a whole timestamp is absent, the backend should explicitly return null points or gap boundaries. The UI currently calculates summary cards from the returned readings (reading-weighted, not time-weighted).

`heartRate` (bpm), `calories` (kcal burned during the reading interval) and `steps` (steps during the interval) are optional and come from the dataset's `heart_rate`, `calories` and `steps` columns. The "Compare with" buttons overlay one of them on the glucose chart (left axis); null means missing.

## Layout
- `src/App.jsx`: page composition and selection
- `src/components/`: independent selector, summary cards, chart
- `src/hooks/useGlucose.js`: async loading/error/abort lifecycle
- `src/services/api.js`: backend adapter and demo switch
- `src/services/mockData.js`: synthetic data for development
- `src/utils/glucose.js`: pure parsing and summary calculations
- `src/utils/metrics.js`: wearable metrics that can be compared with glucose (label, unit, color, line/bar)
- `src/style.css`: shared styling

Never put secrets in `VITE_*` variables; they are bundled into client code. Protect patient data with backend authentication/authorization and appropriate deployment controls.
