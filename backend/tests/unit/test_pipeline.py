import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from app.analysis.contracts import AnalysisResult, AnalyzeRecording, Transcript
from app.analysis.pipeline import analyze_recording
from app.analysis.ports import AnalysisStore
from app.classification.codes import ReasonCode

COMMAND = AnalyzeRecording("TASK-abcd0123", "S", "Candidate", "https://example.invalid/audio")
NOW = datetime(2025, 1, 2, 3, 4)


@pytest.fixture
def adapters():
    store = AsyncMock(spec=AnalysisStore)

    @asynccontextmanager
    async def open_store(command):
        assert command == COMMAND
        yield store

    deps = dict(
        open_store=open_store,
        transcribe=AsyncMock(return_value=Transcript("Text", 12.5, [])),
        classify=AsyncMock(
            return_value=AnalysisResult(
                summary="Busy",
                status_group=2,
                reason_code=ReasonCode.KHACH_BAN,
            )
        ),
        send=AsyncMock(return_value=True),
        utc_now=lambda: NOW,
    )
    return store, deps


@pytest.mark.parametrize("delivered", [True, False])
def test_pipeline_persists_before_sending_and_distinguishes_failed_delivery(adapters, delivered):
    store, deps = adapters
    result = deps["classify"].return_value

    async def send(payload):
        store.save_schedule.assert_awaited_once()
        assert payload == {
            "task_id": COMMAND.task_id,
            "ssn": "S",
            "status": "completed",
            "result": result.model_dump(),
        }
        return delivered

    deps["send"].side_effect = send
    asyncio.run(analyze_recording(COMMAND, **deps))
    deps["transcribe"].assert_awaited_once_with(COMMAND.audio_url, COMMAND.task_id)
    store.save_transcript.assert_awaited_once_with("Text")
    deps["classify"].assert_awaited_once_with(
        transcript="Text",
        contact_name=COMMAND.candidate_name,
        audio_duration_seconds=12.5,
    )
    store.save_decision.assert_awaited_once_with(result)
    assert store.save_schedule.await_args.args[1].scheduled_at == NOW + timedelta(hours=2)
    assert store.mark_webhook_failed.await_count == int(not delivered)
    store.mark_failed.assert_not_awaited()
    deps["send"].assert_awaited_once()


@pytest.mark.parametrize("stage", ["transcribe", "classify"])
def test_failed_inference_does_not_schedule_or_publish_a_success(adapters, stage):
    store, deps = adapters
    deps[stage].side_effect = ValueError("fixture")
    asyncio.run(analyze_recording(COMMAND, **deps))
    store.mark_failed.assert_awaited_once_with("fixture")
    store.save_schedule.assert_not_awaited()
    store.save_decision.assert_not_awaited()
    deps["send"].assert_awaited_once_with(
        {
            "task_id": COMMAND.task_id,
            "ssn": "S",
            "status": "failed",
            "error": "fixture",
        }
    )
