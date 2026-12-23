"""Keep existing LLMService call sites while new consumers inject a classifier."""

from datetime import datetime
from functools import partial

import httpx

from app.analysis.contracts import AnalysisResult
from app.analysis.errors import ClassificationNeedsReview as ClassificationNeedsReview
from app.analysis.errors import LLMProcessingError as LLMProcessingError
from app.analysis.ports import TraceCallback
from app.classification.decision import LEGACY_REASON_CODE_ALIASES as _LEGACY_REASON_CODE_ALIASES
from app.classification.decision import parse_interview_date as _appointment_date
from app.classification.decision import resolve_follow_up_days as _follow_up_days
from app.classification.evidence import has_matching_quote as _candidate_quote_is_supported
from app.classification.evidence import normalize_evidence_text as _plain_text
from app.classification.evidence import requires_refusal_recheck as _needs_refusal_recheck
from app.classification.evidence import requires_start_recheck as _needs_success_recheck
from app.classification.model_output import ANALYSIS_OUTPUT_SCHEMA as _ANALYSIS_OUTPUT_SCHEMA
from app.classification.model_output import parse_model_json
from app.classification.ollama import OLLAMA_READ_TIMEOUT as OLLAMA_READ_TIMEOUT
from app.classification.ollama import OllamaReasoner
from app.classification.ollama import OllamaUnavailable as OllamaUnavailable
from app.classification.ollama import translate_ollama_error as _ollama_request_error
from app.classification.reasoning import VIETNAM_TZ as VIETNAM_TZ
from app.classification.reasoning import TranscriptClassifier
from app.core.config import settings

__all__ = [
    "LLMService",
    "llm_service",
    "LLMProcessingError",
    "ClassificationNeedsReview",
    "OllamaUnavailable",
    "OLLAMA_READ_TIMEOUT",
    "VIETNAM_TZ",
    "_LEGACY_REASON_CODE_ALIASES",
    "_ANALYSIS_OUTPUT_SCHEMA",
    "_appointment_date",
    "_follow_up_days",
    "_candidate_quote_is_supported",
    "_plain_text",
    "_needs_refusal_recheck",
    "_needs_success_recheck",
    "_ollama_request_error",
]


class LLMService:
    _instance = None
    _safe_parse_json = staticmethod(parse_model_json)

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    @staticmethod
    def _provider() -> OllamaReasoner:
        return OllamaReasoner(settings.OLLAMA_API_BASE_URL, settings.OLLAMA_MODEL_NAME)

    def load_model(self) -> None:
        self._provider().probe_server()

    def is_ready(self) -> bool:
        return self._provider().is_ready()

    async def check_model_available(self) -> None:
        await self._provider().require_model()

    async def _post_analysis(self, client: httpx.AsyncClient, payload: dict) -> httpx.Response:
        return await self._provider().request_completion(client, payload)

    async def _request_analysis(
        self,
        client: httpx.AsyncClient,
        payload: dict,
        *,
        trace_callback: TraceCallback | None = None,
        attempt: int = 1,
    ) -> dict:
        provider = self._provider()
        return await TranscriptClassifier(provider).request_candidate_decision(
            partial(provider.complete, client),
            payload,
            trace_callback=trace_callback,
            attempt=attempt,
        )

    async def analyze_audio(
        self,
        transcript: str,
        contact_name: str,
        context_type: str = "hr",
        *,
        reference_datetime: datetime | None = None,
        audio_duration_seconds: float | None = None,
        trace_callback: TraceCallback | None = None,
    ) -> AnalysisResult:
        return await TranscriptClassifier(self._provider()).classify_candidate_transcript(
            transcript,
            contact_name,
            context_type,
            reference_datetime=reference_datetime,
            audio_duration_seconds=audio_duration_seconds,
            trace_callback=trace_callback,
        )


llm_service = LLMService()
