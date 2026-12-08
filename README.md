# GlucoCast — Wearable Health Project

Senior Computer Science Project.

GlucoCast combines continuous glucose monitor (CGM) readings with Fitbit
wearable data (heart rate, steps, calories) to:

- flag concerning glucose events (lows, highs, rapid changes, post-meal spikes,
  unusual readings against a personal baseline),
- forecast glucose **30 minutes ahead** with a temporal convolutional network
  (TCN), and
- generate a plain-language summary of a patient's recent data with Google
  Gemini.

A FastAPI backend serves the data, flags, forecasts, and AI summaries. A
React/Vite dashboard displays them and can replay held-out readings as if they
were arriving live. The data comes from the public HUPA-UCM diabetes dataset
(25 patients, labeled `HUPA0001P` to `HUPA0028P`).

> **Not a medical device.** GlucoCast is a research and demonstration project.
> Its flags, forecasts, and AI summaries must not be used for diagnosis or
> treatment decisions.

## Quick start (Docker dev container)

You need Docker, VS Code, and the VS Code **Dev Containers** extension.

1. Clone the repository and create the required `.env`:
   `Copy-Item .env.example .env` (macOS / Linux: `cp .env.example .env`).
2. Open the folder in VS Code and choose **Reopen in Container**. Wait for the
   first build to install everything.
3. In a VS Code terminal (inside the container), run
   `python utils/split_datasets_last_24_hrs.py`.
4. Start the API: `python -m uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload`.
5. In a second terminal, start the dashboard: `cd dashboard && npm run dev`.
6. Open http://localhost:5173 and switch **Data source** to **Recorded data**.

The full steps and a setup without Docker are in
[Installation and Setup](#installation-and-setup).

## Contents

- [Quick start (Docker dev container)](#quick-start-docker-dev-container)
- [Project Structure](#project-structure)
- [Hardware and Software Requirements](#hardware-and-software-requirements)
- [Installation and Setup](#installation-and-setup)
- [How to Run](#how-to-run)
- [Testing and Reproduction](#testing-and-reproduction)
- [Known Issues and Limitations](#known-issues-and-limitations)
- [Future Work](#future-work)

---

## Project Structure

```text
Wearable_Health_Project/
├── api/                    FastAPI backend (see api/README.md)
│   ├── main.py             App entry point; history, live, readings, prediction routes
│   ├── prediction.py       Loads the TCN checkpoint and forecasts glucose 30 min ahead
│   ├── data/data.py        HealthDataPoint schema; DataManager loads pastData/newData CSVs
│   ├── flagging/flagging.py  Flagging engine (PatientMonitor) + standalone CLI
│   ├── analysis/           /analysis route: statistics, correlations, evidence, Gemini call
│   ├── sample/*.json       Synthetic request bodies for the /analysis route
│   ├── sample_scenarios.py Regenerates api/sample/*.json
│   └── .env.example        Template for api/.env.local (Gemini key and model)
├── dashboard/              React 18 + Vite 6 front end (see dashboard/README.md)
│   ├── src/App.jsx         Page layout and selection state
│   ├── src/components/     Chart, selectors, stat cards, live controls, flags, AI card
│   ├── src/hooks/          Data loading, live replay, and forecast hooks
│   ├── src/services/       api.js (backend adapter) and mockData.js (sample data)
│   ├── src/utils/          Glucose math, flag formatting, metric definitions
│   └── .env.example        Template for dashboard/.env.local
├── datasets/
│   ├── initialData/        Early per-patient CSVs (p01.csv …), ';'-separated
│   ├── rawData/            Raw HUPA-UCM exports go here (not committed)
│   ├── processedData/
│   │   ├── alignedData/    Committed CGM + Fitbit aligned CSV per patient (main input)
│   │   ├── cgm/, fitbit/   Normalized intermediates (generated)
│   │   ├── segmentedData/  Continuous glucose segments for training (generated)
│   │   ├── pastData/       History loaded by the API at start-up (generated)
│   │   └── newData/        Last 24 h per patient, replayed as "live" (generated)
│   └── reports/            Data-quality reports written by the pipeline (generated)
├── models/                 Trained TCN checkpoints (.pt), scalers (.pkl), configs + metrics (.json)
├── notebooks/              Jupyter: dataset analysis, plotting, TCN and XGBoost training
├── utils/                  Data-processing and model-training scripts (table below)
├── tests/                  unittest suites for the prediction API and training code
├── presentation/           Final presentation slides (HTML)
├── pipeline.py             Runs the full raw → processed data pipeline
├── requirements.txt        Python dependencies
├── .env.example            PostgreSQL settings for the dev container
└── .devcontainer/          VS Code dev container (Python + Node + PostgreSQL 17)
```

### Major modules

| Module | Responsibility |
| --- | --- |
| `api/main.py` | Creates the FastAPI app. At start-up it loads `pastData` into one `PatientMonitor` per patient, loads `newData` for replay, and loads the TCN. |
| `api/flagging/flagging.py` | Rule-based checks (glucose range, time out of range, rapid rate of change, post-meal spikes, fasting range, bolus checks, personal-baseline outliers, activity relationships). Thresholds follow international CGM consensus values: 54/70/180/250 mg/dL, 15-minute minimum events. |
| `api/prediction.py` | Takes the latest 12 glucose readings in the current segment (no gap over 30 minutes) and predicts glucose 30 minutes later on the CPU. |
| `api/analysis/` | Calculates statistics, time-in-range, and activity correlations; adds curated evidence; asks Gemini for a structured summary; falls back to local findings if Gemini is unavailable. |
| `dashboard/src/` | Glucose timeline with wearable overlay, forecast band, flag list, live replay, and AI insights card. |
| `utils/` + `pipeline.py` | Normalize, align, segment, and split data; train TCN models. |

### Scripts in `utils/`

| Script | Purpose |
| --- | --- |
| `normalize_cgm.py` | Raw FreeStyle Libre / LibreLink exports → `processedData/cgm` |
| `normalize_fitbit.py` | Raw Fitbit exports → `processedData/fitbit` |
| `align_datasets.py` | Matches Fitbit metrics to CGM timestamps (±5 min) → `processedData/alignedData` |
| `segment_datasets.py` | Splits each patient into continuous segments (gap > 30 min) → `processedData/segmentedData` |
| `split_datasets_last_24_hrs.py` | `alignedData` → `pastData` (history) + `newData` (last 24 h for live replay) |
| `split_datasets.py`, `process_datasets.py` | Older helpers for `datasets/initialData` (`trainingData`/`testingData` split) |
| `tcn_prepare_data.py`, `tcn_training.py` | Original glucose-only TCN (6-step-ahead) |
| `tcn_training_fallback.py` | 30-minute glucose-only TCN with persistence-fallback training labels (**the model the API uses**) |
| `tcn_training_multimodal.py` | 30-minute TCN using glucose + Fitbit + insulin/carb channels |
| `clean.py` | Deletes generated CSVs and reports (asks for confirmation) |
| `check_db.py` | Checks the dev-container PostgreSQL connection |

Every script runs from the repository root, has sensible default paths, and
accepts `--help`.

---

## Hardware and Software Requirements

### Hardware

No hardware is needed to run the project. It uses recorded data from these
devices in the HUPA-UCM dataset:

| Device | Data |
| --- | --- |
| FreeStyle Libre 2 CGM | Glucose every 15 min (plus scanned and strip readings), insulin and carbohydrate entries |
| Fitbit Ionic smartwatch | Heart rate, steps, calories |

Any modern laptop works. A GPU is not needed: the bundled models run on the
CPU, and retraining takes minutes on the CPU. The dev container needs about
10 GB of free disk space: a 3 GB image plus about 6 GB of Python packages,
mostly PyTorch and its CUDA libraries.

### Software

**Recommended: the Docker dev container.** You only need these on your
computer; the container provides Python, Node.js, every package, and
PostgreSQL.

| Requirement | Version | Notes |
| --- | --- | --- |
| Docker | Docker Desktop (Windows/macOS) or Docker Engine (Linux), with Compose v2 | Verified with Docker 29.10 / Compose 5.8 on Windows 11 |
| Visual Studio Code | Any recent version | Verified with 1.149 |
| VS Code **Dev Containers** extension | `ms-vscode-remote.remote-containers` | Builds, starts, and connects to the container, and forwards its ports |
| Git | Any recent version | To clone the repository; `tcn_training_multimodal.py` also needs the full history |
| Google Gemini API key | Optional | Only for AI summaries; without one the API returns local findings |

What the container provides (`.devcontainer/`):

| Component | Version / source |
| --- | --- |
| OS | Debian 13 (trixie), image `mcr.microsoft.com/devcontainers/python:3-3.14-trixie` |
| Python | 3.14 (verified with 3.14.7) |
| Node.js / npm | Current LTS from the dev container feature `node:1` (verified with Node 26.14 / npm 11.21) |
| PostgreSQL | 17 (separate `db` service; set up but not used by the app yet) |
| Python packages | `requirements.txt`, installed automatically |
| Dashboard packages | `dashboard/package.json`, installed automatically |
| Forwarded ports | 5173 (dashboard), 8000 (API), 5432 (PostgreSQL) |

**Without Docker** you need Python 3.11 or later (tested with 3.13.1) and
Node.js 18, 20, or 22+ (Vite 6 requirement; tested with Node 23.8.0 /
npm 11.8.0) on Windows, macOS, or Linux.

**Python packages** (`requirements.txt`, unpinned). These versions were tested:

| Package | Tested version | Used for |
| --- | --- | --- |
| fastapi[standard] | 0.165.0 | REST API |
| uvicorn | 0.55.0 | ASGI server |
| pydantic | 2.14.4 | Request/response validation |
| pandas | 3.1.2 | Data processing |
| numpy | 2.5.5 | Numerics |
| torch | 2.15.0 | TCN training and inference |
| scikit-learn | 1.9.1 | Scalers |
| xgboost | 3.4.1 | XGBoost notebook |
| google-genai | 3.6.1 | Gemini client |
| python-dotenv | 1.2.4 | `.env` loading |
| matplotlib, jupyter, ipykernel, tabulate | latest | Notebooks |
| psycopg[binary] | latest | `utils/check_db.py` only |

**Dashboard packages** (`dashboard/package.json`, locked by
`package-lock.json`): react 18.3, react-dom 18.3, lucide-react 0.468,
vite 6, @vitejs/plugin-react 4.3.

---

## Installation and Setup

### Option 1 (recommended): Docker dev container

The dev container installs everything for you. You create one settings file,
open the folder in VS Code, and wait for the first build.

**1. Clone the repository** (on your computer):

```powershell
git clone https://github.com/Paulthelol/Wearable_Health_Project.git
```

```powershell
cd Wearable_Health_Project
```

**2. Create the `.env` file. This is required:** the database service reads
it, and the container will not start without it. The example values work as
they are.

```powershell
Copy-Item .env.example .env
```

(macOS / Linux: `cp .env.example .env`)

**3. Optional: add a Gemini API key** for AI summaries. Copy the template, then
set `GEMINI_API_KEY` in `api/.env.local` (get a key at
https://aistudio.google.com):

```powershell
Copy-Item api\.env.example api\.env.local
```

You can also do this later from inside the container, because the repository
folder is shared with it.

**4. Open the project in the container.** Start Docker, then open the folder in
VS Code:

```powershell
code .
```

When VS Code offers **Reopen in Container**, click it. Otherwise press `F1`
and run **Dev Containers: Reopen in Container**. On the first build, VS Code:

1. builds the Python 3.14 image and starts it next to a PostgreSQL 17
   container,
2. adds Node.js LTS,
3. runs `pip install --user -r requirements.txt` and then `npm install` in
   `dashboard/`,
4. forwards ports 5173, 8000, and 5432 to your computer.

The first build downloads several GB (mostly PyTorch) and took about 5 minutes
when tested on a fast connection. Later starts reuse the built container and
take seconds. Setup is finished when the `postCreateCommand` log in the
terminal ends with npm's `found 0 vulnerabilities`. npm may also warn that
esbuild's install script has not been approved; this is harmless, and the
dashboard still runs.

**5. Prepare the data.** Open a terminal in VS Code (**Terminal → New
Terminal**). It runs inside the container, in the repository folder
(`/workspaces/Wearable_Health_Project`). Run:

```bash
python utils/split_datasets_last_24_hrs.py
```

This writes `datasets/processedData/pastData/` (history) and
`datasets/processedData/newData/` (the last 24 hours, replayed as "live")
from the committed `alignedData`. Because the folder is shared, you only need
to run it once.

**6. Optional: check the setup.**

```bash
python -m unittest discover -s tests
```

```bash
python utils/check_db.py
```

The tests should report 16 tests run, with 4 known failures (see
[Known Issues](#known-issues-and-limitations)). `check_db.py` prints the
PostgreSQL version.

**Day to day:** open the folder in VS Code and choose **Reopen in Container**.
After changing `requirements.txt`, `package.json`, or `.devcontainer/`, run
**Dev Containers: Rebuild Container**. Closing the VS Code window stops the
containers.

> If you made `pastData`/`newData` with an older version of the scripts, run
> `python utils/split_datasets_last_24_hrs.py` again so your results match the
> expected values in this README.

> Running `docker compose up` on `.devcontainer/docker-compose.yml` by itself
> is **not** enough: Node.js, the package installs, and the port forwarding
> come from VS Code's Dev Containers extension.

### Option 2: Local install (without Docker)

Use this if you can't use Docker. Run these from the repository root.

Windows (PowerShell):

```powershell
python -m venv .venv
```

```powershell
.venv\Scripts\Activate.ps1
```

```powershell
python -m pip install -r requirements.txt
```

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

To use the smaller CPU-only PyTorch build, install it before the rest of
`requirements.txt`:

```powershell
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
```

Then install the dashboard packages and prepare the data:

```powershell
npm ci --prefix dashboard
```

```powershell
python utils/split_datasets_last_24_hrs.py
```

Activate the virtual environment in every new terminal before you run Python
commands.

### Configuration reference

| File | Copy from | Required? | Settings |
| --- | --- | --- | --- |
| `.env` | `.env.example` | **Yes, for the dev container** | `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `DB_HOST`, `DB_PORT` |
| `api/.env.local` | `api/.env.example` | Optional (AI summaries) | `GEMINI_API_KEY`, `GEMINI_MODEL` (default `gemini-3.5-flash-lite`) |
| `dashboard/.env.local` | `dashboard/.env.example` | Optional | `VITE_DATA_SOURCE=mock` (sample data, the default) or `api` (recorded data); `VITE_API_BASE_URL=/api`; `VITE_API_PROXY_TARGET=http://localhost:8000`; `VITE_PATIENT_IDS` (optional list) |

Never commit `.env` or `.env.local` files, and never put secrets in `VITE_*`
variables: they are bundled into the browser code.

### Optional: rebuild the data from raw files

Download the HUPA-UCM dataset (Mendeley Data) and place each patient folder
under `datasets/rawData/`, for example
`datasets/rawData/HUPA0001P/free_style_sensor/*.csv` and
`datasets/rawData/HUPA0001P/fitbit/*.csv`. Then run:

```bash
python pipeline.py
```

This runs normalize CGM → normalize Fitbit → align → segment → split and writes
data-quality reports to `datasets/reports/`.

### Hardware setup

None. All data comes from recorded files; no devices need to be connected.

---

## How to Run

Run these commands in a VS Code terminal inside the dev container. With the
local install, run them from the repository root with the virtual environment
active. To open a second terminal, click **+** in the terminal panel. The ports
are forwarded, so open the links in your normal browser.

### Option A — Dashboard only (sample data, no backend)

```bash
cd dashboard && npm run dev
```

Open http://localhost:5173. **Expected output:** a 24-hour glucose chart with
stat cards (average, time in range, and others), a **Compare with** wearable
overlay, a forecast band, flags, and an AI insights card, all with synthetic
data. Press `Ctrl+C` to stop.

### Option B — Full system (recorded patient data)

**Terminal 1: API** (from the repository root):

```bash
python -m uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload
```

Expected log: `Uvicorn running on http://0.0.0.0:8000` and
`Application startup complete.` The interactive API docs are at
http://localhost:8000/docs.

**Terminal 2: dashboard:**

```bash
cd dashboard && npm run dev
```

Open http://localhost:5173 and switch **Data source** to **Recorded data**. To
make that the default, set `VITE_DATA_SOURCE=api` in `dashboard/.env.local` and
restart the dashboard. Then choose a patient (for example `HUPA0001P`):

- the chart shows the patient's last 24 hours of history,
- **Live replay** sends the held-out `newData` readings to the API one at a time
  at the chosen rate; new flags appear and the 30-minute forecast updates after
  each reading,
- **AI insights** sends the selected window to Gemini and shows a summary,
  observations, suggestions, and warnings.

Press `Ctrl+C` in each terminal to stop.

### API reference

| Method and path | Input | Output |
| --- | --- | --- |
| `GET /v1/patients/{id}/history` | Patient ID, e.g. `HUPA0001P` | Readings from the last 24 h of `pastData` |
| `GET /v1/patients/{id}/live` | Patient ID | `newData` readings available for replay |
| `POST /v1/patients/{id}/readings` | One `HealthDataPoint` JSON (`time` required; `glucose`, `heart_rate`, `steps`, `calories`, insulin and carbohydrate fields optional) | `{ "flags": [...], "ongoing": [...] }` |
| `GET /v1/patients/{id}/prediction` | Patient ID | `predicted_glucose` (mg/dL) for `prediction_time` = last reading + 30 min |
| `POST /v1/patients/{id}/analysis` | `{ "readings": [...], "flags": [...], "ongoing": [...] }` | Summary, observations, suggestions, warnings, disclaimer |

Examples, run in a second container terminal while the API is running (in
Windows PowerShell on your computer, type `curl.exe` instead of `curl`):

```bash
curl http://localhost:8000/v1/patients/HUPA0001P/prediction
```

Expected output, from a fresh `split_datasets_last_24_hrs.py` run before any
replay (the last digits can vary slightly between machines):

```json
{"patient_id":"HUPA0001P","based_on_time":"2018-06-26T16:07:00","prediction_time":"2018-06-26T16:37:00","horizon_minutes":30,"predicted_glucose":233.28,"model":"tcn_model_all_eligible_users_persistence_fallback"}
```

```bash
curl -X POST http://localhost:8000/v1/patients/HUPA0001P/analysis -H "Content-Type: application/json" -d "@api/sample/low.json"
```

The full endpoint documentation, including error codes, is in
[api/README.md](api/README.md). The dashboard configuration is described in
[dashboard/README.md](dashboard/README.md).

### Standalone flagging (batch mode)

Run every flag check over a folder of CSVs and write one CSV per check plus a
per-patient summary:

```bash
python api/flagging/flagging.py -i datasets/processedData/alignedData -o datasets/processedData/flags
```

Add `--live` (or `--live N`) to feed the data N readings at a time, the same
way the API does. **Expected output:** a per-patient table (days, composite
score, % low / in range / high, counts by severity and check) and a final line
such as `23481 flags total, summary -> datasets/processedData/flags/summary.csv`.

### Data pipeline and training

| Command | Configuration parameters | Output |
| --- | --- | --- |
| `python pipeline.py` | `-i` raw dir, `-o` processed dir, `--reports` | `cgm/`, `fitbit/`, `alignedData/`, `segmentedData/`, `pastData/`, `newData/` |
| `python utils/split_datasets_last_24_hrs.py` | `-i`, `-o` | `pastData/`, `newData/` |
| `python utils/tcn_training_fallback.py` | `--patients`, `--validation-patient`, `--test-patient`, `--history-length` (12), `--horizon-minutes` (30), `--tolerance-minutes` (2), `--epochs` (50), `--batch-size` (32), `--patience` (10), `--seed` (42), `--save-model` | `.pt`, `_scaler.pkl`, `_config.json` with metrics |
| `python utils/tcn_training_multimodal.py` | Same as above, plus `--missing-target skip\|persistence` and `--output-dir` | Multimodal and glucose-only comparison models |
| `jupyter notebook notebooks/` | — | Exploratory analysis, TCN and XGBoost notebooks |

#### 30-minute TCN with persistence fallback

The model predicts the glucose reading nearest to 30 minutes after the last
input reading, within ±2 minutes. If no reading in the same continuous segment
matches, the **training** label is the window's last glucose value. Validation
and test scores use only windows with an observed target, so these fallback
labels are never scored as ground truth. The script compares the new model with
the original `models/tcn_model.pt` and a persistence baseline on the same
windows.

#### Multimodal TCN

`utils/tcn_training_multimodal.py` reads the aligned CSVs from Git commit
`300b9da3d27da7f7fe33878cdc3bdaa1ca8ee649` (so the Git history must be
available). It uses glucose, heart rate, steps, calories, rapid and long
insulin, carbohydrate grams, and carbohydrate portions, with a "recorded" mask
per channel. Event channels add up the events since the previous reading in the
same segment. Sensor gaps are filled with the training-set median. The scaler is
fitted on the training patients only. With `--missing-target skip` (the default)
a window is kept only if it has an observed target. With `persistence`, training
windows use the fallback label described above. A glucose-only TCN is trained
on the same windows for comparison. The script refuses to overwrite existing
files; use `--output-dir` to choose another folder.

---

## Testing and Reproduction

### 1. Automated tests

In a dev container terminal (or with the local virtual environment active),
from the repository root:

```bash
python -m unittest discover -s tests -v
```

| Suite | What it covers |
| --- | --- |
| `tests/test_prediction_api.py` | The 12-reading window and 30-minute gap rule, invalid and duplicate rows, forecasts updating only after a reading is accepted, 404/409/503 responses, history still served if the model fails to load, and the committed CPU model returning a finite value |
| `tests/test_tcn_training_fallback.py` | Explicit validation/test patient holdouts |
| `tests/test_tcn_training_multimodal.py` | Window building, persistence fallback, segment gaps, train-only scaling, negative-event rejection |

**Current result:** 16 tests run; 12 pass and 4 in
`test_tcn_training_multimodal.py` fail. See
[Known Issues](#known-issues-and-limitations).

### 2. Manual API check

Start the API as shown in [How to Run](#option-b--full-system-recorded-patient-data), open
http://localhost:8000/docs, and use **Try it out** on each route with patient
`HUPA0001P`. Expected results:

| Request | Expected result |
| --- | --- |
| `GET /history` | `200`, about 100 readings (last 24 h of `pastData`) |
| `GET /live` | `200`, the held-out readings (115 for HUPA0001P) |
| `GET /prediction` | `200`, `horizon_minutes: 30`, a finite `predicted_glucose` |
| `POST /readings` with the first `/live` item as the body | `200` with `flags` and `ongoing` lists (HUPA0001P is high at that point, so an ongoing `glucose_range` warning appears) |
| `POST /analysis` with a body from `api/sample/` | `200` with a summary; it starts with `AI summary unavailable.` if no Gemini key is set |
| `GET /history` for `UNKNOWN` | `404` |

### 3. Sample inputs

- **`api/sample/*.json`**: synthetic 24-hour `/analysis` bodies (288 readings
  every 5 minutes, not real patient data):

  | File | Scenario | What it is designed to trigger |
  | --- | --- | --- |
  | `stable.json` | In range, around 110 mg/dL | None of note |
  | `exercise_eligible.json` | Steady around 150 mg/dL | Activity suggestions allowed |
  | `low.json` | Falls 5 mg/dL per reading to 62 | Low glucose warning |
  | `high.json` | Climbs gradually to 290 | High / very high warning |
  | `rapid_fall.json` | Falls 15 mg/dL per reading | Rapid rate-of-change warning |
  | `variable.json` | Large swings (±78 mg/dL) | High variability |
  | `activity_link.json` | Glucose falls after more steps | Steps–glucose correlation |

  To regenerate them (the timestamps end at the current time), run
  `python sample_scenarios.py` from inside `api/`.
- **`api/test_request.json`**: a small `/analysis` body for `curl`.
- **`datasets/processedData/alignedData/`**: the real per-patient input data.
- **The dashboard in sample mode** (`VITE_DATA_SOURCE=mock`) needs no backend.

### 4. Reproducing the reported forecasting results

The presentation reports an average forecast error of about 15 mg/dL on
patients the model has never seen. The deployed model's metrics are stored in
`models/tcn_model_all_eligible_users_persistence_fallback_config.json`
(validation patient `11P`, test patient `15P`, observed 30-minute targets only):

| Model (30-min horizon) | Val MAE | Val RMSE | Test MAE | Test RMSE |
| --- | --- | --- | --- | --- |
| **Deployed TCN** (20 training patients, persistence fallback) | 18.35 | 24.68 | **16.44** | **22.47** |
| TCN, persistence fallback (6 training patients) | 18.57 | 25.16 | 16.48 | 22.57 |
| Multimodal TCN (6 training patients) | 18.81 | 25.60 | 17.57 | 23.69 |
| Glucose-only TCN, same windows | 18.48 | 25.12 | 16.06 | 22.23 |
| Persistence baseline (last value) | 22.04 | 30.00 | 20.99 | 29.81 |

All values are in mg/dL; the test set has 1,138 observed windows and the
validation set 4,364.

To display the saved metrics:

```bash
python -c "import json; print(json.dumps(json.load(open('models/tcn_model_all_eligible_users_persistence_fallback_config.json'))['metrics'], indent=2))"
```

To retrain the deployed model from the committed data and compare. Pass a new
`--save-model` path so the committed checkpoint is not overwritten:

```bash
python utils/tcn_training_fallback.py --patients "1,2,3,4,5,6,7,11,14,15,16,17,18,19,20,21,22,23,24,25,26,28" --validation-patient 11P --test-patient 15P --save-model models/repro/tcn_all_eligible_repro.pt
```

The script prints validation and test MAE/RMSE for the new model, the original
TCN, and the persistence baseline, and saves them in
`models/repro/tcn_all_eligible_repro_config.json`. The seed is fixed (`--seed 42`),
but PyTorch CPU results can differ slightly between versions and machines, so
expect values close to the table rather than identical.

To reproduce the 6-patient and multimodal rows:

```bash
python utils/tcn_training_fallback.py --save-model models/repro/tcn_fallback_6p.pt
```

```bash
python utils/tcn_training_multimodal.py --output-dir models/repro
```

---

## Known Issues and Limitations

**Bugs and failing tests**

- 4 of the 16 unit tests fail, all in `tests/test_tcn_training_multimodal.py`
  (`test_windows_skip_missing_targets...`, `test_persistence_fallback...`,
  `test_explicit_patient_holdouts...`, `test_training_median_and_scaler...`).
  Their sample data, sampled every 5 minutes, produces no window with an
  observed target within the ±2-minute tolerance. `build_windows` therefore
  raises `ValueError`, so the test data and the window-selection code disagree.
  The training script itself still runs on the real data.
- `tests/` has no `__init__.py`. Run the tests with
  `python -m unittest discover -s tests`; `-t .` fails with "Start directory is
  not importable".
- The container and your computer share `dashboard/node_modules`. Packages
  installed in one cannot run in the other. For example, after the dev
  container installs Linux packages, `npm run dev` on Windows fails with
  `Cannot find module @rollup/rollup-win32-x64-msvc`. The same can happen the
  other way round with `@rollup/rollup-linux-*`. Pick one environment, or
  delete `dashboard/node_modules` and run `npm ci` in the environment you
  switch to.

**Incomplete features**

- The API has no patient-list endpoint, so the dashboard uses a hard-coded list
  of the 25 HUPA IDs (override with `VITE_PATIENT_IDS`).
- `/history` returns readings only, so flags appear only for readings replayed
  through `POST /readings`, not for the history already on the chart.
- Patient state is kept **in memory**. A restart forgets replayed readings, and
  state is not shared between Uvicorn workers; run a single worker.
- PostgreSQL (dev container, `utils/check_db.py`) is set up but not used by the
  application.
- There is no authentication or authorization. Run the API only locally or on a
  trusted network.
- The multimodal model is a research artifact and is not served by the API.
  Wearable features did not beat the glucose-only model on the test patient.

**External dependencies and special conditions**

- **Dev container:** you must create `.env` from `.env.example` before opening
  the container; without it Docker Compose stops with `env file ... .env not
  found`. Docker must be running. The first build needs internet access and
  about 10 GB of disk space. The Linux PyTorch package from PyPI includes CUDA
  libraries, even though the project runs on the CPU. Port forwarding needs the
  VS Code Dev Containers extension, because the compose file publishes no
  ports.
- **Run everything from the repository root.** The API finds `pastData` and
  `newData` relative to the current working directory, and `api.main` must be
  importable as a package. `flagging.py`'s built-in defaults
  (`../../datasets/...`) assume you run it from `api/flagging/`, so pass `-i`
  and `-o` when you run it from the root.
- Run `python utils/split_datasets_last_24_hrs.py` before starting the API.
  Without `pastData`, every patient returns `404`.
- AI summaries need a valid `GEMINI_API_KEY`, network access, and Gemini quota.
  Without them `/analysis` still returns `200`, with local findings and a
  summary that starts with `AI summary unavailable.`
- Forecasts need PyTorch and the committed files in `models/`. If either is
  missing, `/prediction` returns `503` and the other routes still work. A
  forecast also needs at least 12 glucose readings with no gap over 30 minutes
  (otherwise `409`).
- `tcn_training_multimodal.py` needs the full Git history (it reads commit
  `300b9da…`); a shallow clone will not work.
- Rebuilding from raw data needs the HUPA-UCM dataset, which is not in the
  repository, in `datasets/rawData/HUPA####P/{free_style_sensor,fitbit}/`.

**Data and model limitations**

- 25 patients (22 with enough continuous data for the forecasting models) over
  about 14 days each. Metrics come from a **single** held-out test patient
  (`15P`) and validation patient (`11P`), so they may not generalize.
- The CGM records every 15 minutes, so the 30-minute forecast uses about 3
  hours of history (12 readings).
- Recorded timestamps have no time zone. The original Fitbit exports behind the
  multimodal snapshot are unavailable, so their time-zone alignment cannot be
  checked independently.
- Insulin and carbohydrate entries are self-reported. A zero with a "recorded"
  mask of 0 means nothing was recorded, not that nothing happened.
- Flags, forecasts, and AI output are for information and demonstration only;
  they are **not** clinical decision tools.

---

## Future Work

### More data

The biggest limitation is how little data is available: 25 patients, most with
only about two weeks of records. More patients and longer records would help
every model, at short and long forecast horizons.

### Patient-specific models

Training models for individual patients may also improve performance. Health
metrics are hard to generalize from one person to another, which may partly
explain why the multimodal model did not beat the glucose-only model. A
personalized model could start from the general model and then be fine-tuned
on one patient's own data.

### Longer forecast horizons

A 30-minute forecast is somewhat helpful, but models that look further ahead
could help patients manage their glucose better. We experimented with horizons
beyond 30 minutes, but the results were not accurate enough to give users
useful information. More data and patient-specific training would give the
best chance of improving both short- and long-horizon forecasts.

### Other model types

The ML team did not have time to implement and study other model types by
hand. Further research with AI agents suggests that lower MAE and RMSE are
possible with the same general datasets. Early experiments with a different
gradient-boosting technique reached:

| Forecast horizon | MAE (mg/dL) |
| --- | --- |
| 30 minutes | 13.16 |
| 60 minutes | 24.05 |

These results suggest that this technique could outperform both the TCN the
app uses now and the XGBoost model we tested. They come from early
experiments, scored on a different set of held-out patients from the results
in [Testing and Reproduction](#testing-and-reproduction), so they should be
confirmed before the model is adopted.
