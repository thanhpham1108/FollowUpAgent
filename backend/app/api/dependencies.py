"""Resolve v1 services from the app, without creating sessions for background work."""

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends, Header, HTTPException, Request, status

from app.analysis.contracts import AnalyzeRecording, TaskSnapshot
from app.core.config import Settings, settings

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.classification.llm import LLMService


@dataclass(frozen=True)
class ApiServices:
    analyze: Callable[[AnalyzeRecording], Awaitable[None]]
    lookup: Callable[[str], Awaitable[TaskSnapshot | None]]
    is_ready: Callable[[], bool]
    startup: Callable[[], Awaitable[None]]


def get_services(request: Request) -> ApiServices:
    return request.app.state.services


Services = Annotated[ApiServices, Depends(get_services)]


def get_settings() -> Settings:
    return settings


def get_llm_service() -> "LLMService":
    from app.classification.llm import llm_service

    return llm_service


async def get_db_session() -> AsyncIterator["AsyncSession"]:
    """Legacy request dependency. The background use case opens its own session."""
    from app.persistence.session import get_session_factory

    factory = get_session_factory()
    async with factory() as session:
        yield session


def verify_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """
    Auth dependency đơn giản dựa trên header X-API-Key, so sánh với
    settings.SECRET_KEY.

    ⚠️ Lưu ý: settings hiện dùng chung SECRET_KEY cho việc này — nếu cần
    tách riêng khóa API cho CRM gọi vào (khác với secret dùng nội bộ,
    ví dụ ký JWT sau này), nên thêm field `API_KEY` riêng trong
    core/config.py rồi đổi so sánh bên dưới cho tương ứng.
    """
    if not settings.SECRET_KEY or settings.SECRET_KEY == "change-me":
        # Chưa cấu hình secret thật trong .env -> coi như auth đang tắt (dev mode)
        return

    if x_api_key != settings.SECRET_KEY:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key không hợp lệ hoặc thiếu header X-API-Key.",
        )
