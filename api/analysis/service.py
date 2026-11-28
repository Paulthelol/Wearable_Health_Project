
import json
import os
import re
from statistics import mean
from typing import Any, Dict, List, Literal, Optional

from fastapi import HTTPException, status
from google import genai
from google.genai import types
from pydantic import BaseModel

from api.analysis.correlations import activity_correlations
from api.analysis.evidence import EVIDENCE
from api.analysis.guidance import assess_glucose
from api.analysis.models import (
    HealthAnalysisRequest,
    HealthAnalysisResponse,
    Observation,
    Suggestion,
    Warning,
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

Evidence rules:
11. The "evidence" list is your only source of clinical thresholds and goals.
    Do not use thresholds from memory.
12. Add an evidence ID to an item only if that entry's claim directly supports
    it, and respect the entry's limits. Items that only describe the supplied
    readings need no ID.
13. Do not forecast future glucose values or the chance of future events.
14. Counts of readings are not percent of time. Do not judge time-in-range
    goals from them.
15. Findings from research studies describe study groups. Do not use them to
    label this patient's readings normal or abnormal.
16. "rule_findings" are already shown to the user. Do not repeat or
    contradict them. Explain the patterns around them.
17. "activity_correlations" are calculated by the application and already
    shown. Do not calculate or claim other links between glucose and heart
    rate, steps or calories, and never describe a link as cause and effect.
18. Do not say a 24-hour coefficient of variation meets or misses a clinical
    target.

Return a structured response using the provided response schema.
"""


# Final check on model output, used when exercise is not considered safe.
ACTIVITY_WORDS = re.compile(
    r"\b(exercis\w*|walk\w*|run|running|jog\w*|cycl(e|ing)|bik(e|ing)|swim\w*|"
    r"hik(e|ing)|danc(e|ing)|gym|work(ing)?[ -]?out\w*|physical\w* activ\w*|"
    r"activity|active|sports?|strength|weight ?lifting|yoga|stretch\w*|"
    r"moving|move more|(more|daily|\d+) steps)\b",
    re.IGNORECASE,
)
ADVICE_CUES = re.compile(
    r"\b(should|could|may want|might want|try|consider\w*|recommend\w*|advis\w*|"
    r"encourag\w*|aim|start|begin|go|take|get|add|increase|do|keep|stay|"
    r"help\w*|benefit\w*)\b|"
    r"^\W*(walk|run|jog|cycle|bike|swim|hike|dance|exercise|stretch|move)\b",
    re.IGNORECASE,
)
SUMMARY_FALLBACK = "See the observations, suggestions and warnings below."


def recommends_activity(text: str) -> bool:
    """True if any sentence pairs an activity with advice."""

    return any(
        ACTIVITY_WORDS.search(sentence) and ADVICE_CUES.search(sentence)
        for sentence in re.split(r"(?<=[.!?;])\s+|\n+", text)
    )


# Restricts citations to IDs that exist in evidence.py.
EvidenceId = Literal[tuple(EVIDENCE)]


DISCLAIMER = (
    "This demonstration summary is AI-generated and is not medical advice "
    "or a diagnosis. Follow your care plan and contact a "
    "healthcare professional with concerns."
)


class GroundedObservation(Observation):
    evidence_ids: List[EvidenceId]


class GroundedSuggestion(Suggestion):
    evidence_ids: List[EvidenceId]


class GroundedWarning(Warning):
    evidence_ids: List[EvidenceId]


class GroundedAnalysis(BaseModel):
    """Shape requested from Gemini, before conversion to the API response."""

    summary: str
    observations: List[GroundedObservation]
    suggestions: List[GroundedSuggestion]
    warnings: List[GroundedWarning]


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


def count_glucose_ranges(
    readings: List[Dict[str, Any]],
) -> Dict[str, int]:
    """Count readings per glucose range (mg/dL), so the model need not."""

    values = [r["glucose"] for r in readings if r.get("glucose") is not None]

    return {
        "total": len(values),
        "below_54": sum(v < 54 for v in values),
        "from_54_to_below_70": sum(54 <= v < 70 for v in values),
        "from_70_to_180": sum(70 <= v <= 180 for v in values),
        "above_180": sum(v > 180 for v in values),
    }


def add_citations(text: str, evidence_ids: List[str]) -> str:
    """Append readable citations, taken from our records, not the model."""

    sources = [
        f"{EVIDENCE[i]['title']}, {EVIDENCE[i]['locator']}, "
        f"{EVIDENCE[i]['url']}"
        for i in dict.fromkeys(evidence_ids)
    ]

    if not sources:
        return text

    return f"{text} (Source: {'; '.join(sources)})"


def build_analysis_payload(
    patient_id: str,
    input_data: HealthAnalysisRequest,
) -> Dict[str, Any]:
    """Build the information sent to Gemini."""

    health_data = summarize_readings(input_data)

    # patient_id is not sent: the model does not need it.
    return {
        "health_data": health_data,
        "glucose_range_counts": count_glucose_ranges(health_data["readings"]),
        "evidence": [
            {"id": key, "claim": e["claim"], "limits": e["limits"]}
            for key, e in EVIDENCE.items()
        ],
        "flags": [
            flag.model_dump(mode="json")
            for flag in input_data.flags
        ],
        "ongoing_flags": [
            flag.model_dump(mode="json")
            for flag in input_data.ongoing
        ],
    }


def remove_activity_advice(result: "GroundedAnalysis") -> "GroundedAnalysis":
    """Drop activity recommendations from every generated field."""

    summary = " ".join(
        sentence
        for sentence in re.split(r"(?<=[.!?;])\s+|\n+", result.summary)
        if not recommends_activity(sentence)
    )
    cleaned = result.model_copy(update={
        "summary": summary or SUMMARY_FALLBACK,
        "observations": [
            i for i in result.observations
            if not recommends_activity(f"{i.category}. {i.description}")
        ],
        # Any mention of activity in a suggestion counts as recommending it.
        "suggestions": [
            i for i in result.suggestions
            if not ACTIVITY_WORDS.search(
                f"{i.category}. {i.suggestion} {i.safety_note or ''}"
            )
        ],
        "warnings": [
            i for i in result.warnings
            if not recommends_activity(i.message)
        ],
    })

    if cleaned != result:
        logger.warning("Removed activity advice from the model output.")

    return cleaned


def build_fallback_response(
    patient_id: str,
    input_data: HealthAnalysisRequest,
    observations: List[Observation],
    warnings: List[Warning],
    suggestions: List[Suggestion],
) -> HealthAnalysisResponse:
    """Return the application's own results when Gemini cannot be used."""

    summary = (
        "AI summary unavailable. The results below come from the application's "
        "own rules and calculations."
    )
    flags = input_data.flags + input_data.ongoing

    if any(f.severity == "critical" for f in flags):
        warnings = warnings + [Warning(
            severity="critical",
            message="A critical health flag was reported. Follow your care plan "
            "and contact a healthcare professional if needed.",
        )]

    return HealthAnalysisResponse(
        patient_id=patient_id,
        summary=summary,
        observations=observations,
        suggestions=suggestions,
        warnings=warnings,
        disclaimer=DISCLAIMER,
    )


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

    rule_warnings, rule_suggestions = assess_glucose(
        input_data.readings,
        input_data.flags + input_data.ongoing,
    )
    exercise_allowed = any(x.category == "exercise" for x in rule_suggestions)
    correlations = activity_correlations(input_data.readings)
    payload["activity_correlations"] = [c.description for c in correlations]
    payload["rule_findings"] = {
        "warnings": [w.model_dump() for w in rule_warnings],
        "suggestions": [x.model_dump() for x in rule_suggestions],
    }

    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

    try:
        client = get_gemini_client()
        response = await client.aio.models.generate_content(
            model=model,
            contents=json.dumps(payload, ensure_ascii=False),
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=GroundedAnalysis,
                temperature=0.2,
            ),
        )

        # Retrieve the response parsed against the Pydantic schema.
        if response.parsed is None:
            raise ValueError("Gemini returned an empty structured response.")

        grounded = GroundedAnalysis.model_validate(response.parsed)

        # Model-written activity advice is kept only if the safety checks pass.
        if not exercise_allowed:
            grounded = remove_activity_advice(grounded)

        return HealthAnalysisResponse(
            patient_id=patient_id,
            summary=grounded.summary,
            observations=correlations + [
                Observation(
                    category=i.category,
                    description=add_citations(i.description, i.evidence_ids),
                    severity=i.severity,
                )
                for i in grounded.observations
            ],
            suggestions=rule_suggestions + [
                Suggestion(
                    category=i.category,
                    suggestion=add_citations(i.suggestion, i.evidence_ids),
                    safety_note=i.safety_note,
                )
                for i in grounded.suggestions
            ],
            warnings=rule_warnings + [
                Warning(
                    severity=i.severity,
                    message=add_citations(i.message, i.evidence_ids),
                )
                for i in grounded.warnings
            ],
            disclaimer=DISCLAIMER,
        )

    # Broad on purpose for the demo: configuration, network, API and response
    # format problems all fall back. The cause is logged.
    except Exception:
        logger.exception("Gemini analysis failed; returning fallback results.")

        return build_fallback_response(
            patient_id,
            input_data,
            correlations,
            rule_warnings,
            rule_suggestions,
        )
