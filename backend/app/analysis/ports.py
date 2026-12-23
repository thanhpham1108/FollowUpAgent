"""Application dependencies. Keep HTTP clients, sessions and ORM rows in adapters."""

from collections.abc import Awaitable, Callable
from typing import AsyncContextManager, Protocol

from app.analysis.contracts import AnalysisResult, AnalyzeRecording, ModelResponse, Transcript
from app.followup.schedule import FollowUpPlan

Completion = Callable[[dict], Awaitable[ModelResponse]]
TraceCallback = Callable[[dict], None]


class Reasoner(Protocol):
    @property
    def model_name(self) -> str: ...

    def session(self) -> AsyncContextManager[Completion]:
        """Reuse one provider connection across validation and evidence retries."""
        ...


class AnalysisStore(Protocol):
    async def start(self) -> None: ...
    async def save_transcript(self, text: str) -> None: ...
    async def save_decision(self, analysis: AnalysisResult) -> None: ...
    async def save_schedule(self, analysis: AnalysisResult, plan: FollowUpPlan) -> None: ...
    async def mark_webhook_failed(self) -> None: ...
    async def mark_failed(self, error: str) -> None: ...


class ClassifyTranscript(Protocol):
    async def __call__(
        self,
        transcript: str,
        contact_name: str,
        *,
        audio_duration_seconds: float | None,
    ) -> AnalysisResult: ...


StoreFactory = Callable[[AnalyzeRecording], AsyncContextManager[AnalysisStore]]
TranscribeRecording = Callable[[str, str], Awaitable[Transcript]]
WebhookSender = Callable[[dict], Awaitable[bool]]
