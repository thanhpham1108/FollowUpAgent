"""Compose the v1 app. Only this module selects the online adapters."""

import logging
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.analysis.contracts import Transcript
from app.analysis.pipeline import analyze_recording
from app.api.dependencies import ApiServices
from app.api.errors import register_exception_handlers
from app.api.v1.api_router import api_router
from app.audio.download import download_recording
from app.audio.phowhisper import default_transcriber
from app.audio.transcription import normalized_transcript, transcribe_remote_recording
from app.classification.ollama import OllamaReasoner
from app.classification.reasoning import TranscriptClassifier
from app.core.clock import utc_now_naive
from app.core.config import settings
from app.core.telemetry import configure_application_logging
from app.crm.webhook import deliver_hr_callback
from app.persistence.analyses import get_analysis_status, open_analysis_store
from app.persistence.session import ensure_tables

logger = logging.getLogger(__name__)


def _decode(path: Path) -> Transcript:
    return normalized_transcript(default_transcriber.transcribe_recording(path))


def build_dependencies() -> ApiServices:
    provider = OllamaReasoner(settings.OLLAMA_API_BASE_URL, settings.OLLAMA_MODEL_NAME)
    classifier = TranscriptClassifier(provider)
    transcribe = partial(transcribe_remote_recording, download=download_recording, transcribe=_decode)

    async def startup() -> None:
        logger.info("Starting FollowUpAgent API (env=%s)", settings.APP_ENV)
        await ensure_tables()
        provider.probe_server()

    return ApiServices(
        analyze=partial(
            analyze_recording,
            open_store=open_analysis_store,
            transcribe=transcribe,
            classify=classifier.classify_candidate_transcript,
            send=deliver_hr_callback,
            utc_now=utc_now_naive,
        ),
        lookup=get_analysis_status,
        is_ready=provider.is_ready,
        startup=startup,
    )


@asynccontextmanager
async def application_lifespan(app: FastAPI):
    await app.state.services.startup()
    yield


def create_app(services: ApiServices | None = None) -> FastAPI:
    configure_application_logging(settings.LOG_LEVEL)

    app = FastAPI(
        title="FollowUpAgent API",
        description="API for processing candidate audio via background tasks.",
        version="1.0.0",
        lifespan=application_lifespan,
    )
    app.state.services = services or build_dependencies()
    register_exception_handlers(app)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(api_router, prefix="/api/v1")

    @app.get("/")
    def root():
        return {"message": "Welcome to FollowUpAgent API"}

    return app
