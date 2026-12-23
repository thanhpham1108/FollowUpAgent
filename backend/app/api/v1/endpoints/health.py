"""Expose the v1 readiness flag and uptime."""

import time

from fastapi import APIRouter

from app.api.dependencies import Services
from app.schemas.response import HealthResponse

router = APIRouter()
_START_TIME = time.time()


@router.get("/health", response_model=HealthResponse)
async def health_check(services: Services) -> HealthResponse:
    """
    Kiểm tra trạng thái tổng thể của service:
      - Server có đang chạy không (luôn true nếu endpoint trả lời được)
      - LLM model (GGUF) đã được load vào bộ nhớ hay chưa
    """
    uptime_seconds = time.time() - _START_TIME

    llm_ready = services.is_ready()

    overall_status = "ok" if llm_ready else "degraded"

    return HealthResponse(status=overall_status, uptime_seconds=round(uptime_seconds, 2), llm_ready=llm_ready)
