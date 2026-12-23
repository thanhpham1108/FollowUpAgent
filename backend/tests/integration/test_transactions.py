"""Exercise the actual ASGI composition and SQLAlchemy sessions on disposable SQLite.

These tests cannot establish PostgreSQL locking, concurrency or migration behaviour.
"""

import asyncio
import io
import json
import wave
from collections import Counter
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app import bootstrap
from app.audio import phowhisper
from app.core import models
from app.core.config import settings
from app.persistence import analyses, session, tables


def test_legacy_and_new_tables_share_metadata():
    assert models.Base is tables.Base
    assert models.CallRecord is tables.CallRecord
    assert models.FollowUpTask is tables.FollowUpTask
    assert models.AuditLog is tables.AuditLog
    assert set(tables.Base.metadata.tables) == {"call_records", "audit_logs", "followup_tasks"}
    assert tables.CallRecord.status.type.enums == [
        "PENDING",
        "PROCESSING",
        "COMPLETED",
        "FAILED",
        "WEBHOOK_FAILED",
    ]
    for table in (tables.FollowUpTask, tables.AuditLog):
        assert {fk.target_fullname for fk in table.__table__.foreign_keys} == {"call_records.id"}


def _wav() -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(bytes(32000))
    return out.getvalue()


@pytest.mark.parametrize(
    "reason,delivered,expected_status,schedules,commit_count",
    [
        ("KHACH_BAN", True, "completed", 1, 6),
        ("KHACH_BAN", False, "webhook_failed", 1, 7),
        ("SAI_SO_NHAM_SO", True, "completed", 0, 6),
        ("UNKNOWN", True, "failed", 0, 3),
    ],
)
def test_end_to_end_v1_checkpoints_and_callback(
    tmp_path,
    monkeypatch,
    reason,
    delivered,
    expected_status,
    schedules,
    commit_count,
):
    pytest.importorskip("aiosqlite")
    client_cls = httpx.AsyncClient
    commits, callbacks, model_calls, checkpoints = [], [], [], []

    class RecordingSession(AsyncSession):
        async def commit(self):
            await super().commit()
            commits.append("commit")

    def fake_asr(path, generate_kwargs):
        assert Path(path).read_bytes() == _wav()
        assert generate_kwargs == {"no_repeat_ngram_size": 3, "repetition_penalty": 1.1}
        return {"text": "lắc xe", "chunks": []}

    async def fake_http(request):
        if request.url.path == "/call.wav":
            assert request.method == "GET"
            return httpx.Response(200, content=_wav())
        if request.url.path == "/v1/chat/completions":
            payload = json.loads(request.content)
            model_calls.append(payload)
            content = json.dumps(
                {
                    "reason_code": reason,
                    "summary": "Summary",
                    "summary_needs_review": False,
                    "summary_review_reason": "",
                }
            )
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})
        if request.url.path == "/callback":
            body = json.loads(request.content)
            callbacks.append(body)
            snapshot = await analyses.get_analysis_status(body["task_id"])
            checkpoints.append((len(commits), snapshot.status))
            return httpx.Response(200 if delivered else 503)
        raise AssertionError(request.url.path)

    def fake_client(**kwargs):
        return client_cls(transport=httpx.MockTransport(fake_http), **kwargs)

    async def run():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
        sessions = async_sessionmaker(
            engine, class_=RecordingSession, expire_on_commit=False, autoflush=False
        )
        monkeypatch.setattr(session, "get_engine", lambda: engine)
        monkeypatch.setattr(analyses, "get_session_factory", lambda: sessions)
        monkeypatch.setattr(bootstrap, "configure_application_logging", lambda _: None)
        monkeypatch.setattr(phowhisper.default_transcriber, "_model", fake_asr)
        monkeypatch.setattr(httpx, "AsyncClient", fake_client)
        monkeypatch.setattr(httpx, "get", lambda *a, **kw: httpx.Response(200, json={"models": []}))
        monkeypatch.setattr(settings, "AUDIO_DOWNLOAD_DIR", str(tmp_path / "scratch"))
        monkeypatch.setattr(settings, "ALLOWED_AUDIO_EXTENSIONS", "wav")
        monkeypatch.setattr(settings, "OLLAMA_API_BASE_URL", "https://fake.invalid/v1")
        monkeypatch.setattr(settings, "CRM_WEBHOOK_URL", "https://fake.invalid/callback")
        monkeypatch.setattr(settings, "WEBHOOK_MAX_RETRIES", 1)
        app = bootstrap.create_app()
        try:
            async with (
                app.router.lifespan_context(app),
                client_cls(
                    transport=httpx.ASGITransport(app=app),
                    base_url="http://test",
                ) as client,
            ):
                response = await client.post(
                    "/api/v1/candidates/analyze",
                    json={
                        "ssn": "S",
                        "candidate_name": "Synthetic",
                        "audio_url": "https://fake.invalid/call.wav",
                    },
                )
                assert response.status_code == 202
                task_id = response.json()["task_id"]
                status = await client.get(f"/api/v1/tasks/{task_id}")
                assert status.json()["status"] == expected_status
                assert len(commits) == commit_count
                assert len(callbacks) == 1
                assert callbacks[0]["ssn"] == "S" and callbacks[0]["task_id"] == task_id
                assert not list((tmp_path / "scratch").iterdir())
                async with sessions() as db:
                    record = await db.get(tables.CallRecord, task_id)
                    assert record.transcript == "Luxshare"
                    tasks = list(await db.scalars(select(tables.FollowUpTask)))
                    logs = list(await db.scalars(select(tables.AuditLog)))
                    assert len(tasks) == schedules
                    if reason == "UNKNOWN":
                        assert [r["max_tokens"] for r in model_calls] == [1100, 2200]
                        assert checkpoints == [(3, "failed")]
                        assert set(callbacks[0]) == {"task_id", "ssn", "status", "error"}
                        assert callbacks[0]["error"] == record.error_message
                        assert not logs
                    else:
                        assert len(model_calls) == 1
                        assert checkpoints == [(6, "completed")]
                        assert set(callbacks[0]) == {"task_id", "ssn", "status", "result"}
                        assert callbacks[0]["result"]["reason_code"] == reason
                        assert status.json()["summary"] == "Summary"
                        assert status.json()["intent"] == reason
                        assert Counter(log.action for log in logs) == {
                            "LLM_ANALYSIS": 1,
                            "RULE_EVALUATION": 2,
                        }
                        assert all(item.call_record_id == task_id for item in tasks + logs)
        finally:
            await engine.dispose()

    asyncio.run(run())
