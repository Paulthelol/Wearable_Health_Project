# Modular CGM Dashboard

React/Vite dashboard with presentation, hooks, data access and transformations separated. Uses **synthetic demo data** until a backend is connected.

## Run
```bash
npm install
npm run dev
```
Copy `.env.example` to `.env.local`, then set `VITE_DATA_SOURCE=api` to connect to the backend. Restart Vite after changing environment variables. `VITE_API_BASE_URL=/api` goes through the Vite development proxy to `VITE_API_PROXY_TARGET` (default `http://localhost:8000`), which strips the `/api` prefix. The frontend does not read raw CSVs or run normalization.

### With the backend (api/)
From the project root:
```bash
python utils/split_datasets_last_2_days.py   # creates datasets/processedData/pastData + newData
uvicorn api.main:app --reload                # http://localhost:8000
```
Then in `dashboard/`, set `VITE_DATA_SOURCE=api` in `.env.local` and run `npm run dev`. AI insights need `GEMINI_API_KEY` in `api/.env.local`; without it the card says the key isn't configured.

## Endpoints the dashboard uses

| Dashboard feature | Endpoint |
|---|---|
| Chart, stat cards (last 24 h) | `GET /v1/patients/{id}/history` |
| Live replay: readings to play | `GET /v1/patients/{id}/live` |
| Live replay: send one reading, get flags | `POST /v1/patients/{id}/readings` |
| AI insights | `POST /v1/patients/{id}/analysis` |

- **Patients:** there's no list endpoint yet, so the selector shows the HUPA patients in `datasets/processedData` (override with `VITE_PATIENT_IDS`).
- **Readings** arrive in snake_case (`time`, `glucose`, `heart_rate`, `calories`, `steps`) and are mapped to the chart's fields in `services/api.js`. Timestamps have no timezone, so they display as recorded.
- **Live replay** plays only the `live` readings newer than the history. The server remembers every reading it's sent (in memory, until restart), so after a page reload the replay continues where it stopped, and a reading is never sent twice.
- **Flags** come back as numbers (`details`, `value`); `utils/apiFlags.js` writes them as sentences and merges back-to-back flags for the same thing (glucose_range sets one per reading) into one event. "Still in progress" marks the API's `ongoing` events.
- **History flags:** `/history` returns readings only, so flags appear for replayed readings. A flags endpoint for the history would let the chart show those too.
- **AI insights** sends the readings in the selected window plus their flags. Errors: 503 = no Gemini key, 502 = Gemini error.

`heartRate` (bpm), `calories` (kcal burned during the reading interval) and `steps` (steps during the interval) are optional. The "Compare with" buttons overlay one of them on the glucose chart (left axis); null means missing.

## Layout
- `src/App.jsx`: page composition and selection
- `src/components/`: independent selector, summary cards, chart
- `src/hooks/useGlucose.js`: async loading/error/abort lifecycle
- `src/hooks/useLive.js`: live replay (one reading at a time) and AI insights requests
- `src/services/api.js`: backend adapter and demo switch
- `src/services/mockData.js`: synthetic data for development (including demo live readings and a fixed AI example)
- `src/utils/glucose.js`: pure parsing and summary calculations
- `src/utils/apiFlags.js`: API flags to readable, merged events
- `src/utils/metrics.js`: wearable metrics that can be compared with glucose (label, unit, color, line/bar)
- `src/style.css`: shared styling

Never put secrets in `VITE_*` variables; they are bundled into client code. Protect patient data with backend authentication/authorization and appropriate deployment controls.
