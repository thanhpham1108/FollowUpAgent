"""Compatibility adapter for callers still passing a mapped record and session."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis.contracts import AnalysisResult
from app.core.clock import utc_now_naive
from app.followup.schedule import calculate_follow_up_schedule
from app.persistence.analyses import save_follow_up
from app.persistence.tables import CallRecord


class RuleEngineService:
    async def evaluate_rules(
        self, call_record: CallRecord, analysis: AnalysisResult, db: AsyncSession
    ) -> None:
        plan = calculate_follow_up_schedule(
            status_group=analysis.status_group,
            reason_code=analysis.reason_code,
            appointment_date=analysis.appointment_date,
            follow_up_days=analysis.follow_up_days,
            now=utc_now_naive(),
        )
        await save_follow_up(db, call_record.id, analysis, plan)


rule_engine_service = RuleEngineService()
