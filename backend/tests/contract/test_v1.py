"""Exercise only ASGI in memory. No database, model, or external callback."""

import asyncio
import re
from dataclasses import asdict
from datetime import datetime
from unittest.mock import AsyncMock

import httpx
import pytest

from app import bootstrap
from app.analysis.contracts import TaskSnapshot
from app.api.dependencies import ApiServices


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(bootstrap, "configure_application_logging", lambda _: None)
    services = ApiServices(
        analyze=AsyncMock(),
        lookup=AsyncMock(return_value=None),
        is_ready=lambda: False,
        startup=AsyncMock(),
    )
    return bootstrap.create_app(services)


def test_v1_schema_and_lifespan(api):
    assert str(api.url_path_for("analyze_candidate_audio")) == "/api/v1/candidates/analyze"
    assert str(api.url_path_for("get_task_status", task_id="TASK-1")) == "/api/v1/tasks/TASK-1"
    openapi = api.openapi()
    paths = openapi["paths"]
    assert set(paths) == {"/", "/api/v1/health", "/api/v1/candidates/analyze", "/api/v1/tasks/{task_id}"}
    submit = paths["/api/v1/candidates/analyze"]["post"]
    assert submit["operationId"] == "analyze_candidate_audio_api_v1_candidates_analyze_post"
    assert set(submit["responses"]) == {"202", "422"}
    assert (
        paths["/api/v1/tasks/{task_id}"]["get"]["operationId"] == "get_task_status_api_v1_tasks__task_id__get"
    )
    schema = openapi["components"]["schemas"]["CandidateAnalyzeRequest"]
    assert set(schema["required"]) == {"ssn", "candidate_name", "audio_url"}

    async def run():
        async with api.router.lifespan_context(api):
            api.state.services.startup.assert_awaited_once_with()
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=api), base_url="http://test"
            ) as client:
                health = await client.get("/api/v1/health")
                assert health.status_code == 200
                assert set(health.json()) == {"status", "llm_ready", "uptime_seconds"}
                assert health.json()["status"] == "degraded"
                assert health.json()["llm_ready"] is False
                assert (await client.get("/")).json() == {"message": "Welcome to FollowUpAgent API"}

    asyncio.run(run())


def test_v1_rejects_invalid_url_and_assigns_distinct_ids_for_repeated_requests(api):
    async def run():
        body = {"ssn": "REF", "candidate_name": "Example", "audio_url": "https://example.invalid/a.wav"}
        services = api.state.services
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=api), base_url="http://test"
        ) as client:
            path = "/api/v1/candidates/analyze"
            invalid = await client.post(path, json={**body, "audio_url": "invalid"})
            assert invalid.status_code == 422
            services.analyze.assert_not_awaited()
            task_ids = set()
            for _ in range(2):
                response = await client.post(path, json=body)
                assert response.status_code == 202
                task_id = response.json()["task_id"]
                assert re.fullmatch("TASK-[0-9a-f]{8}", task_id)
                assert response.json() == {
                    "task_id": task_id,
                    "status": "processing",
                    "message": "Audio received and is being processed in the background.",
                }
                assert asdict(services.analyze.await_args.args[0]) == {"task_id": task_id, **body}
                task_ids.add(task_id)
            assert len(task_ids) == services.analyze.await_count == 2

    asyncio.run(run())


def test_status_maps_missing_and_completed_records(api):
    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=api), base_url="http://test"
        ) as client:
            path = "/api/v1/tasks/TASK-0123abcd"
            response = await client.get(path)
            assert response.status_code == 404
            assert response.json() == {"detail": "Không tìm thấy task với mã: TASK-0123abcd"}
            record = TaskSnapshot(
                "TASK-0123abcd",
                "completed",
                "Example",
                "Summary",
                "KHACH_BAN",
                None,
                datetime(2025, 1, 1),
            )
            api.state.services.lookup.return_value = record
            response = await client.get(path)
            api.state.services.lookup.assert_awaited_with(record.task_id)
            assert response.status_code == 200
            assert response.json() == {**asdict(record), "created_at": "2025-01-01T00:00:00"}

    asyncio.run(run())
