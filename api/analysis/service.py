
import json
import os
from statistics import mean
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from google import genai
from google.genai.errors import APIError
from google.genai import types
from pydantic import ValidationError

from api.analysis.models import (
    HealthAnalysisRequest,
    HealthAnalysisResponse,
)

import logging

logger = logging.getLogger(__name__)


SYSTEM_PROMPT = """
You are a health data analysis assistant for a demonstration health dashboard.

Your task is to analyze a patient's submitted health readings and calculated
health flags, then return a structured summary, observations, suggestions,
and warnings.

The available reading fields are:
- time
- glucose
- heart_rate
- steps
- calories

Guidelines:
1. Base your analysis only on the supplied readings, statistics, and flags.
2. Identify meaningful patterns and trends rather than simply repeating values.
3. Consider both finalized flags and ongoing flags.
4. Clearly distinguish observed data from possible interpretations.
5. Do not invent missing readings, measurements, or medical history.
6. Do not diagnose medical conditions.
7. Do not recommend insulin doses, medication changes, or treatment instructions.
8. Do not recommend exercise when readings suggest possible hypoglycemia.
9. If glucose readings or flags suggest a potentially dangerous situation,
   communicate the concern and recommend following the patient's established
   care plan or contacting an appropriate healthcare professional.
10. Suggestions should be conservative, educational, and focused on general
    wellness. Do not present lifestyle suggestions as medical treatment.

Return a structured response using the provided response schema.
"""


# Initialize the client only when it is first needed.
# This allows environment variables to be loaded before client creation.
_client: Optional[genai.Client] = None


def get_gemini_client() -> genai.Client:
    """Return the shared Gemini client, creating it when necessary."""

    global _client

    if _client is None:
        api_key = os.getenv("GEMINI_API_KEY")

        if not api_key:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Gemini API key is not configured.",
            )

        _client = genai.Client(api_key=api_key)

    return _client


def calculate_statistics(
    readings: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Calculate descriptive statistics for available numeric readings."""

    fields = ["glucose", "heart_rate", "steps", "calories"]
    statistics: Dict[str, Any] = {}

    for field in fields:
        values = [
            reading[field]
            for reading in readings
            if reading.get(field) is not None
        ]

        if not values:
            statistics[field] = None
            continue

        statistics[field] = {
            "count": len(values),
            "minimum": min(values),
            "maximum": max(values),
            "average": round(mean(values), 2),
        }

    return statistics


def summarize_readings(
    input_data: HealthAnalysisRequest,
) -> Dict[str, Any]:
    """Prepare chronological readings and descriptive statistics."""

    # Sort using datetime objects before converting them to JSON strings.
    readings = sorted(
        input_data.readings,
        key=lambda reading: reading.time,
    )

    serialized_readings = [
        reading.model_dump(mode="json")
        for reading in readings
    ]

    return {
        "reading_count": len(serialized_readings),
        "start_time": serialized_readings[0]["time"],
        "end_time": serialized_readings[-1]["time"],
        "statistics": calculate_statistics(serialized_readings),
        "readings": serialized_readings,
    }


def build_analysis_payload(
    patient_id: str,
    input_data: HealthAnalysisRequest,
) -> Dict[str, Any]:
    """Build the information sent to Gemini."""

    return {
        "patient_id": patient_id,
        "health_data": summarize_readings(input_data),
        "flags": [
            flag.model_dump(mode="json")
            for flag in input_data.flags
        ],
        "ongoing_flags": [
            flag.model_dump(mode="json")
            for flag in input_data.ongoing
        ],
    }


async def analyze_health_data(
    patient_id: str,
    input_data: HealthAnalysisRequest,
) -> HealthAnalysisResponse:
    """Analyze submitted health readings and return structured results."""

    if not input_data.readings:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one health reading is required.",
        )

    payload = build_analysis_payload(patient_id, input_data)

    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    client = get_gemini_client()

    try:
        response = await client.aio.models.generate_content(
            model=model,
            contents=json.dumps(payload, ensure_ascii=False),
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=HealthAnalysisResponse,
                temperature=0.3,
            ),
        )

    except APIError as exc:
        logger.exception(
            "Gemini API request failed. Code: %s, Message: %s",
            getattr(exc, "code", None),
            getattr(exc, "message", str(exc)),
        )

        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The Gemini API returned an error.",
        ) from exc

    # Retrieve the response parsed against the Pydantic schema.
    try:
        if response.parsed is None:
            raise ValueError("Gemini returned an empty structured response.")

        result = HealthAnalysisResponse.model_validate(response.parsed)

        # Always use the patient ID supplied in the API request.
        return result.model_copy(
            update={"patient_id": patient_id}
        )

    except (ValidationError, ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The Gemini API response did not match the expected format.",
        ) from exc
