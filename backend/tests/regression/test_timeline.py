"""V1 has six visible commits on success. A later transaction change needs its own migration."""

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime
from unittest.mock import AsyncMock

from app.analysis.contracts import AnalysisResult, AnalyzeRecording, Transcript
from app.analysis.pipeline import analyze_recording
from app.classification.codes import ReasonCode
from app.persistence.analyses import SqlAlchemyAnalysisStore
from app.persistence.tables import AuditLog, CallRecord, FollowUpTask


def test_v1_timeline_keeps_audit_and_schedule_checkpoints_before_callback():
    events = []
    rows = []

    class RecordingDb:
        def add(self, row):
            rows.append(row)

        async def commit(self):
            record = rows[0]
            assert isinstance(record, CallRecord)
            events.append((record.status.value, record.transcript, record.summary, len(rows)))

    @asynccontextmanager
    async def open_store(command):
        yield SqlAlchemyAnalysisStore(RecordingDb(), command)

    async def deliver(payload):
        events.append(("callback", payload["status"]))
        return False

    command = AnalyzeRecording("TASK-1", "S", "Synthetic", "https://example.invalid/demo.wav")
    result = AnalysisResult(
        summary="Interview",
        status_group=4,
        reason_code=ReasonCode.HEN_PHONG_VAN,
        appointment_date="2025-09-05",
    )
    asyncio.run(
        analyze_recording(
            command,
            open_store=open_store,
            transcribe=AsyncMock(return_value=Transcript("T", 12.0, [])),
            classify=AsyncMock(return_value=result),
            send=deliver,
            utc_now=lambda: datetime(2025, 9, 1),
        )
    )
    assert events == [
        ("processing", None, None, 1),
        ("processing", "T", None, 1),
        ("completed", "T", "Interview", 1),
        ("completed", "T", "Interview", 2),
        ("completed", "T", "Interview", 4),
        ("completed", "T", "Interview", 5),
        ("callback", "completed"),
        ("webhook_failed", "T", "Interview", 5),
    ]
    assert isinstance(rows[2], FollowUpTask)
    assert rows[2].scheduled_at == datetime(2025, 9, 4, 2)
    assert rows[2].day_offset == 3
    assert rows[2].status.value == "scheduled" and rows[2].is_enabled
    assert rows[2].channel == "zalo"
    assert [row.action for row in rows if isinstance(row, AuditLog)] == [
        "LLM_ANALYSIS",
        "RULE_EVALUATION",
        "RULE_EVALUATION",
    ]
    assert rows[1].details == result.model_dump_json()
    assert json.loads(rows[3].details)["scheduled_at"] == "2025-09-04T02:00:00"
    assert json.loads(rows[4].details) == {"status_group": 4, "appointment_date": "2025-09-05"}
