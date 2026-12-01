# Wearable Health Detective — Backend API

A RESTful backend for the Wearable Health Detective project, built with **Python and FastAPI**. The API processes wearable health readings, identifies potentially concerning patterns through a flagging system, and uses Google's Gemini API to generate structured summaries and observations of patient health data.

## Table of Contents

- [Overview](#overview)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Getting Started](#getting-started)
  - [Prerequisites](#prerequisites)
  - [Installation](#installation)
  - [Environment Configuration](#environment-configuration)
  - [Running the Server](#running-the-server)
- [API Endpoints](#api-endpoints)
  - [Get Patient History](#get-patient-history)
  - [Get Glucose Prediction](#get-glucose-prediction)
  - [Submit Health Readings](#submit-health-readings)
  - [Generate Health Analysis](#generate-health-analysis)
- [Gemini Integration](#gemini-integration)
- [Testing](#testing)
- [Implementation Notes](#implementation-notes)

## Overview

The backend provides three primary capabilities:

1. **Health Data Management:** Accepts and maintains patient health readings.
2. **Health Flagging:** Evaluates incoming readings to identify events that may warrant attention, including finalized and ongoing events.
3. **AI-Powered Analysis:** Sends patient readings, calculated statistics, and health flags to Google's Gemini API to generate a structured health analysis.

The health analysis uses the following data fields:

| Field | Description |
|---|---|
| `time` | Timestamp of the reading |
| `glucose` | Blood glucose measurement |
| `heart_rate` | Heart rate measurement |
| `steps` | Step count |
| `calories` | Calories burned |

Missing optional sensor measurements are represented as `null`.

## Tech Stack

- **Python** — Backend programming language
- **FastAPI** — REST API framework
- **Uvicorn** — ASGI server
- **Pydantic** — Request and response validation
- **Pandas** — Health data processing
- **Google Gen AI SDK** (`google-genai`) — Gemini API integration
- **python-dotenv** — Environment variable management

## Project Structure

```text
UTDesignWearableHealthDetective/
├── api/
│   ├── .env.local
│   ├── main.py
│   ├── analysis/
│   │   ├── __init__.py
│   │   ├── models.py
│   │   ├── routes.py
│   │   └── service.py
│   ├── data/
│   │   ├── __init__.py
│   │   └── data.py
│   └── flagging/
│       ├── __init__.py
│       └── flagging.py
├── datasets/
├── utils/
└── README.md
```

### Module Responsibilities

| Module | Responsibility |
|---|---|
| `main.py` | Initializes the FastAPI application, loads environment variables, and registers API routers |
| `data/data.py` | Defines health data point models |
| `flagging/flagging.py` | Evaluates incoming readings and manages health flags |
| `analysis/models.py` | Defines request and response schemas for health analysis |
| `analysis/routes.py` | Defines health analysis API endpoints |
| `analysis/service.py` | Prepares health data, calculates statistics, communicates with Gemini, and validates its response |

## Getting Started

### Prerequisites

- Python 3.11 or later
- pip
- A Google Gemini API key for AI-generated summaries

### Installation

From the project root, create and activate a virtual environment:

**Windows (PowerShell):**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

**Linux / macOS:**

```bash
python -m venv .venv
source .venv/bin/activate
```

Install the required packages:

```bash
pip install fastapi uvicorn pandas pydantic python-dotenv google-genai
```

### Environment Configuration

Create an `.env.local` file inside the `api/` directory:

```text
api/.env.local
```

Add the following environment variables:

```env
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite
```

| Variable | Description |
|---|---|
| `GEMINI_API_KEY` | API key used to authenticate requests to Google Gemini |
| `GEMINI_MODEL` | Gemini model used for health analysis |

The model defaults to `gemini-3.5-flash-lite` in the service if `GEMINI_MODEL` is not configured. You can change this value to another model supported by your Gemini API access.

**Important:** Keep `.env.local` out of version control. Never commit API keys or other credentials.

### Running the Server

Run the following command from the project root:

```bash
uvicorn api.main:app --reload
```

The `--reload` option automatically restarts the development server when source files change.

Once running, the API is available at:

```text
http://127.0.0.1:8000
```

## API Endpoints

All endpoints use the `/v1` API prefix.

### Get Patient History

```http
GET /v1/patients/{patient_id}/history
```

Retrieves the patient's most recent 24 hours of available health history.

**Path Parameters:**

| Parameter | Type | Description |
|---|---|---|
| `patient_id` | string | Identifier of the patient |

**Responses:**

- `200 OK` — Patient history returned successfully.
- `404 Not Found` — Patient monitor does not exist.

### Get Glucose Prediction

```http
GET /v1/patients/{patient_id}/prediction
```

Forecasts glucose 30 minutes after the patient's latest usable glucose reading.
It uses the latest 12 distinct glucose readings in the current segment. A gap
greater than 30 minutes starts a new segment. Replay readings become available to
the forecast after they are accepted by `POST /readings`.

The route uses the committed glucose-only TCN trained on 20 patients. Its CPU
inference dependencies (`torch` and `scikit-learn`) are in `requirements.txt`.

```bash
curl http://127.0.0.1:8000/v1/patients/HUPA0001P/prediction
```

**Successful response (`200 OK`):**

```json
{
  "patient_id": "HUPA0001P",
  "based_on_time": "2018-06-25T08:00:00",
  "prediction_time": "2018-06-25T08:30:00",
  "horizon_minutes": 30,
  "predicted_glucose": 124.7,
  "model": "tcn_model_all_eligible_users_persistence_fallback"
}
```

`based_on_time` is the last input reading's timestamp. `prediction_time` is the
time being predicted, and `predicted_glucose` is the model estimate in mg/dL.
`model` identifies the checkpoint used.

- `404 Not Found` — The patient has no monitor.
- `409 Conflict` — The current glucose segment has fewer than 12 usable readings.
- `503 Service Unavailable` — The model or its dependencies could not be loaded.

### Submit Health Readings

```http
POST /v1/patients/{patient_id}/readings
```

Submits new health readings for a patient and evaluates them using the flagging system.

The endpoint creates a patient monitor if one does not already exist, processes the submitted readings, and returns any finalized or ongoing flags.

**Path Parameters:**

| Parameter | Type | Description |
|---|---|---|
| `patient_id` | string | Identifier of the patient |

**Responses:**

- `200 OK` — Readings processed successfully, with resulting flags.
- `422 Unprocessable Entity` — Request validation failed.

### Generate Health Analysis

```http
POST /v1/patients/{patient_id}/analysis
```

Generates an AI-assisted analysis of submitted patient health data using Google's Gemini API.

**Path Parameters:**

| Parameter | Type | Description |
|---|---|---|
| `patient_id` | string | Identifier of the patient |

**Request Body:**

The request contains three components:

| Field | Description |
|---|---|
| `readings` | Health readings to analyze |
| `flags` | Previously finalized health events |
| `ongoing` | Health events that are still in progress |

Example request:

```json
{
  "readings": [
    {
      "time": "2026-11-15T08:00:00",
      "glucose": 115.0,
      "heart_rate": 68.0,
      "steps": 150.0,
      "calories": 12.0
    },
    {
      "time": "2026-11-15T09:00:00",
      "glucose": 128.0,
      "heart_rate": 75.0,
      "steps": 850.0,
      "calories": 45.0
    }
  ],
  "flags": [],
  "ongoing": []
}
```

At least one reading is required. Optional sensor values may be `null`.

**Successful Response (`200 OK`):**

The analysis endpoint returns a structured response:

```json
{
  "patient_id": "HUPA0001",
  "summary": "Summary of the patient's health readings.",
  "observations": [
    {
      "category": "Glucose",
      "description": "An observed pattern in glucose readings.",
      "severity": "warning"
    }
  ],
  "suggestions": [
    {
      "category": "General wellness",
      "suggestion": "A conservative educational suggestion.",
      "safety_note": null
    }
  ],
  "warnings": [
    {
      "severity": "warning",
      "message": "A relevant safety concern."
    }
  ],
  "disclaimer": "This analysis is informational and is not a substitute for professional medical advice."
}
```

**Response Components:**

| Field | Description |
|---|---|
| `patient_id` | Patient identifier supplied in the request URL |
| `summary` | High-level summary of the submitted health data |
| `observations` | Patterns and trends identified in the readings |
| `suggestions` | General educational and wellness suggestions |
| `warnings` | Potential safety concerns identified during analysis |
| `disclaimer` | Medical disclaimer accompanying the analysis |

**Possible Responses:**

- `200 OK` — Analysis results. If the Gemini API key is missing, the Gemini
  request fails, or the response is invalid, the service returns local
  findings and a summary beginning with `AI summary unavailable.`
- `400 Bad Request` — No health readings provided.
- `422 Unprocessable Entity` — Request validation failed.

## Gemini Integration

The analysis service uses Google's official `google-genai` Python SDK to communicate with Gemini.

The analysis workflow is:

1. Receive health readings and health flags through the API.
2. Sort readings chronologically.
3. Calculate descriptive statistics for available measurements:
   - Count
   - Minimum
   - Maximum
   - Average
4. Combine readings, statistics, health flags, glucose range counts, local
   findings, activity correlations, and curated evidence into the payload.
   The patient ID stays on the server.
5. Submit the payload to Gemini along with a system prompt defining analysis and safety guidelines.
6. Request and validate structured JSON using the `GroundedAnalysis` schema.
7. Filter activity advice when the local exercise checks fail, add citations,
   and combine the model output and local findings into a `HealthAnalysisResponse`.

### Analysis Guidelines

Gemini is instructed to:

- Identify meaningful patterns and trends in the submitted data.
- Consider finalized and ongoing health flags.
- Distinguish observed measurements from possible interpretations.
- Avoid inventing missing measurements or medical history.
- Avoid diagnosing medical conditions.
- Avoid recommending insulin doses, medication changes, or treatment instructions.
- Provide conservative, educational suggestions.
- Communicate potentially dangerous situations without replacing the patient's established care plan or healthcare professional.

The AI-generated analysis is intended for demonstration and informational purposes, not medical diagnosis or treatment.

## Testing

### Swagger UI

FastAPI automatically generates interactive API documentation.

With the server running, navigate to:

```text
http://127.0.0.1:8000/docs
```

From Swagger UI, you can:

1. Expand an endpoint.
2. Click **Try it out**.
3. Enter the required path parameters.
4. Provide a JSON request body.
5. Click **Execute**.
6. Inspect the HTTP response and response body.

### Testing the Analysis Endpoint with cURL

You can also test the analysis endpoint using a JSON file.

Create `test_request.json` in the project root and populate it with the example request body above.

Then run:

```bash
curl -X POST \
  http://localhost:8000/v1/patients/HUPA0001/analysis \
  -H "Content-Type: application/json" \
  -H "Accept: application/json" \
  -d @test_request.json
```

A successful request returns the analysis response as JSON.

### Troubleshooting

| Status | Possible Cause |
|---|---|
| `200` with `AI summary unavailable.` | The service returned local findings after Gemini setup, request, or response processing failed |
| `400` | Required health readings were not provided |
| `422` | Request body does not match the expected Pydantic schema |

Check the Uvicorn logs for the cause of the Gemini fallback.

## Implementation Notes

- **In-memory patient state:** Patient monitors are currently stored in application memory. Their state is lost when the server restarts.
- **Single-process state:** In-memory monitors are not shared between multiple Uvicorn worker processes.
- **Gemini availability:** AI-generated analysis depends on the availability and quota of the configured Gemini model.
- **Missing sensor values:** Optional sensor measurements may be omitted from descriptive statistics when their values are `null`.
- **Structured AI responses:** The service validates Gemini output before building the API response.
- **Data loading:** Patient dataset initialization and loading should be completed as part of the application lifecycle before relying on preloaded patient history.

---

**Project:** UTDesign Wearable Health Detective  
**Backend:** FastAPI / Python  
**AI Integration:** Google Gemini
