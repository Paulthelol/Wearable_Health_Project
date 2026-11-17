from fastapi import APIRouter

from analysis.models import (
    HealthAnalysisRequest,
    HealthAnalysisResponse,
)
from analysis.service import analyze_health_data


router = APIRouter(
    prefix="/v1/patients",
    tags=["Health Analysis"],
)


@router.post(
    "/{patient_id}/analysis",
    response_model=HealthAnalysisResponse,
)
async def analyze_patient(
    patient_id: str,
    input_data: HealthAnalysisRequest,
) -> HealthAnalysisResponse:
    """Analyze a patient's submitted health data."""

    return await analyze_health_data(patient_id, input_data)
