"""Run one accepted recording, preserving the v1 order of checkpoints and callbacks."""

import logging
from collections.abc import Callable
from datetime import datetime

from app.analysis.contracts import AnalyzeRecording
from app.analysis.ports import ClassifyTranscript, StoreFactory, TranscribeRecording, WebhookSender
from app.crm.payloads import build_hr_failure_payload, build_hr_success_payload
from app.followup.schedule import calculate_follow_up_schedule

logger = logging.getLogger(__name__)


async def analyze_recording(
    command: AnalyzeRecording,
    *,
    open_store: StoreFactory,
    transcribe: TranscribeRecording,
    classify: ClassifyTranscript,
    send: WebhookSender,
    utc_now: Callable[[], datetime],
) -> None:
    task_id = command.task_id
    async with open_store(command) as store:
        stage = "start"
        try:
            await store.start()

            stage = "transcribe"
            transcript = await transcribe(command.audio_url, task_id)
            await store.save_transcript(transcript.text)

            stage = "classify"
            result = await classify(
                transcript=transcript.text,
                contact_name=command.candidate_name,
                audio_duration_seconds=transcript.duration_seconds,
            )
            await store.save_decision(result)

            stage = "schedule"
            plan = calculate_follow_up_schedule(
                status_group=result.status_group,
                reason_code=result.reason_code,
                appointment_date=result.appointment_date,
                follow_up_days=result.follow_up_days,
                now=utc_now(),
            )
            await store.save_schedule(result, plan)

            stage = "callback"
            payload = build_hr_success_payload(task_id, command.ssn, result.model_dump())
            if not await send(payload):
                await store.mark_webhook_failed()
                logger.warning("Webhook delivery failed for %s", task_id)
                return
            logger.info("Completed analysis for %s", task_id)
        except Exception as exc:
            logger.error("Analysis failed for %s at %s (%s)", task_id, stage, type(exc).__name__)
            await store.mark_failed(str(exc))
            await send(build_hr_failure_payload(task_id, command.ssn, str(exc)))
