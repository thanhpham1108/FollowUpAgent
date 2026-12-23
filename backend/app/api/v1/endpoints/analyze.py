"""Accept a v1 candidate recording and defer work to FastAPI BackgroundTasks."""

import uuid

from fastapi import APIRouter, BackgroundTasks, status

from app.analysis.contracts import AnalyzeRecording
from app.api.dependencies import Services
from app.schemas.request import CandidateAnalyzeRequest
from app.schemas.response import CandidateAnalyzeResponse

router = APIRouter()


@router.post(
    "/analyze",
    response_model=CandidateAnalyzeResponse,
    status_code=status.HTTP_202_ACCEPTED,
    name="analyze_candidate_audio",
    operation_id="analyze_candidate_audio_api_v1_candidates_analyze_post",
    summary="Analyze Candidate Audio",
)
async def submit_candidate_recording(
    request: CandidateAnalyzeRequest,
    background_tasks: BackgroundTasks,
    services: Services,
) -> CandidateAnalyzeResponse:
    command = AnalyzeRecording(
        task_id=f"TASK-{uuid.uuid4().hex[:8]}",
        ssn=request.ssn,
        candidate_name=request.candidate_name,
        audio_url=str(request.audio_url),
    )
    background_tasks.add_task(services.analyze, command)
    return CandidateAnalyzeResponse(
        task_id=command.task_id,
        status="processing",
        message="Audio received and is being processed in the background.",
    )


analyze_candidate_audio = submit_candidate_recording
