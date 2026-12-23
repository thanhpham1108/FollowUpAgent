"""Persist the v1 checkpoints and project task status without exposing ORM rows."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis.contracts import AnalysisResult, AnalyzeRecording, TaskSnapshot
from app.core.clock import utc_now_naive
from app.followup.schedule import FollowUpPlan
from app.persistence.session import get_session_factory
from app.persistence.tables import (
    AuditLog,
    CallRecord,
    CallStatus,
    ContextType,
    FollowUpStatus,
    FollowUpTask,
)


async def save_follow_up(
    db: AsyncSession,
    task_id: str,
    analysis: AnalysisResult,
    plan: FollowUpPlan,
) -> None:
    """Keep the schedule and its detailed rule audit in the same commit."""
    if plan.scheduled_at:
        db.add(
            FollowUpTask(
                call_record_id=task_id,
                day_offset=plan.day_offset,
                scheduled_at=plan.scheduled_at,
                channel="zalo",
                message_content=None,
                status=FollowUpStatus.SCHEDULED,
                is_enabled=True,
            )
        )

    details = {
        "input_group": analysis.status_group,
        "input_reason": analysis.reason_code,
        "scheduled_at": plan.scheduled_at.isoformat() if plan.scheduled_at else None,
    }
    db.add(
        AuditLog(
            call_record_id=task_id,
            action="RULE_EVALUATION",
            decision=plan.action_description,
            details=json.dumps(details, ensure_ascii=False),
        )
    )
    await db.commit()


class SqlAlchemyAnalysisStore:
    """One v1 recording and session. Commit boundaries remain externally visible."""

    def __init__(self, db: AsyncSession, command: AnalyzeRecording):
        self.db = db
        self.record = CallRecord(
            id=command.task_id,
            context_type=ContextType.HR,
            contact_id=command.ssn,
            contact_name=command.candidate_name,
            audio_url=command.audio_url,
            status=CallStatus.PROCESSING,
        )

    async def start(self) -> None:
        self.db.add(self.record)
        await self.db.commit()

    async def save_transcript(self, text: str) -> None:
        self.record.transcript = text
        await self.db.commit()

    async def save_decision(self, analysis: AnalysisResult) -> None:
        self.record.summary = analysis.summary
        self.record.intent = analysis.reason_code
        self.record.status = CallStatus.COMPLETED
        if analysis.appointment_date:
            self.record.updated_at = utc_now_naive()
        await self.db.commit()

        self.db.add(
            AuditLog(
                call_record_id=self.record.id,
                action="LLM_ANALYSIS",
                decision=f"status_group={analysis.status_group}, reason_code={analysis.reason_code}",
                details=analysis.model_dump_json(),
            )
        )
        await self.db.commit()

    async def save_schedule(self, analysis: AnalysisResult, plan: FollowUpPlan) -> None:
        await save_follow_up(self.db, self.record.id, analysis, plan)
        # V1 also records the scheduling summary separately, even for a no-call decision.
        self.db.add(
            AuditLog(
                call_record_id=self.record.id,
                action="RULE_EVALUATION",
                decision=f"Follow-up tasks scheduled for contact {self.record.contact_id}",
                details=(
                    f'{{"status_group": {analysis.status_group}, '
                    f'"appointment_date": "{analysis.appointment_date}"}}'
                ),
            )
        )
        await self.db.commit()

    async def mark_webhook_failed(self) -> None:
        self.record.status = CallStatus.WEBHOOK_FAILED
        self.record.error_message = "Gửi Webhook thất bại sau 3 lần thử. Dữ liệu phân tích đã lưu trong DB."
        await self.db.commit()

    async def mark_failed(self, error: str) -> None:
        self.record.status = CallStatus.FAILED
        self.record.error_message = error
        await self.db.commit()


@asynccontextmanager
async def open_analysis_store(command: AnalyzeRecording) -> AsyncIterator[SqlAlchemyAnalysisStore]:
    factory = get_session_factory()
    async with factory() as session:
        yield SqlAlchemyAnalysisStore(session, command)


async def get_analysis_status(task_id: str) -> TaskSnapshot | None:
    factory = get_session_factory()
    async with factory() as db:
        result = await db.execute(select(CallRecord).where(CallRecord.id == task_id))
        record = result.scalar_one_or_none()
        if record is None:
            return None
        if record.status is None:
            raise ValueError("Call record has no status")
        return TaskSnapshot(
            task_id=record.id,
            status=record.status.value,
            contact_name=record.contact_name,
            summary=record.summary,
            intent=record.intent,
            error_message=record.error_message,
            created_at=record.created_at,
        )
