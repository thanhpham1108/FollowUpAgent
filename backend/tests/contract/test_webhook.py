import asyncio
from datetime import datetime, timezone

import httpx
import pytest
from pydantic import BaseModel

from app.core.config import settings
from app.crm import payloads as crm_payloads
from app.crm import webhook as crm_webhook
from app.integrations import channels as integration_channels
from app.integrations import webhook as legacy_webhook


class _SampleResponse:
    def __init__(self, status_code: int = 200) -> None:
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            request = httpx.Request("POST", "https://example.invalid/webhook")
            response = httpx.Response(self.status_code, request=request)
            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code}",
                request=request,
                response=response,
            )


class _SampleModel(BaseModel):
    task_id: str
    created_at: datetime


def _make_fake_client(outcomes: list, calls: list[dict]):
    class _FakeAsyncClient:
        def __init__(self, timeout=None) -> None:
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url: str, json=None):
            calls.append({"url": url, "json": json, "timeout": self.timeout})
            outcome = outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

    return _FakeAsyncClient


def test_build_hr_success_payload_exact_v1_dict() -> None:
    result = {"status_group": 4, "reason_code": "HEN_PHONG_VAN"}
    payload = crm_payloads.build_hr_success_payload("TASK-1234", "0123456789", result)

    assert payload == {
        "task_id": "TASK-1234",
        "ssn": "0123456789",
        "status": "completed",
        "result": result,
    }


def test_build_hr_failure_payload_exact_v1_dict() -> None:
    payload = crm_payloads.build_hr_failure_payload("TASK-1234", "0123456789", "boom")

    assert payload == {
        "task_id": "TASK-1234",
        "ssn": "0123456789",
        "status": "failed",
        "error": "boom",
    }


def test_legacy_reexports_preserve_identity_and_isolate_channels() -> None:
    assert legacy_webhook.deliver_webhook is crm_webhook.deliver_webhook
    assert legacy_webhook.deliver_hr_callback is crm_webhook.deliver_hr_callback
    assert legacy_webhook.notify_crm_hr_webhook is crm_webhook.notify_crm_hr_webhook
    assert legacy_webhook.notify_crm_sales_webhook is crm_webhook.notify_crm_sales_webhook
    assert legacy_webhook.send_zalo_message is integration_channels.send_zalo_message
    assert legacy_webhook.send_zalo_friend_request is integration_channels.send_zalo_friend_request
    assert legacy_webhook.send_email is integration_channels.send_email
    assert legacy_webhook.send_message is integration_channels.send_message


def test_deliver_hr_callback_prefers_crm_webhook_url(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(settings, "CRM_WEBHOOK_URL", "https://hr.example.invalid/hook")
    monkeypatch.setattr(settings, "WEBHOOK_URL", "https://default.example.invalid/hook")
    monkeypatch.setattr(settings, "WEBHOOK_MAX_RETRIES", 3)
    monkeypatch.setattr(settings, "WEBHOOK_RETRY_BACKOFF", 1.0)
    monkeypatch.setattr(
        crm_webhook.httpx,
        "AsyncClient",
        _make_fake_client([_SampleResponse(200)], calls),
    )

    payload = crm_payloads.build_hr_success_payload("TASK-1", "111", {"ok": True})
    ok = asyncio.run(crm_webhook.deliver_hr_callback(payload))

    assert ok is True
    assert len(calls) == 1
    assert calls[0]["url"] == "https://hr.example.invalid/hook"
    assert calls[0]["timeout"] == 15
    assert calls[0]["json"] == payload


def test_deliver_hr_callback_falls_back_to_webhook_url(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(settings, "CRM_WEBHOOK_URL", "")
    monkeypatch.setattr(settings, "WEBHOOK_URL", "https://default.example.invalid/hook")
    monkeypatch.setattr(settings, "WEBHOOK_MAX_RETRIES", 2)
    monkeypatch.setattr(settings, "WEBHOOK_RETRY_BACKOFF", 1.0)
    monkeypatch.setattr(
        crm_webhook.httpx,
        "AsyncClient",
        _make_fake_client([_SampleResponse(202)], calls),
    )

    ok = asyncio.run(crm_webhook.deliver_hr_callback({"task_id": "TASK-2"}))

    assert ok is True
    assert len(calls) == 1
    assert calls[0]["url"] == "https://default.example.invalid/hook"
    assert calls[0]["timeout"] == 15


def test_deliver_hr_callback_returns_false_when_no_url(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(settings, "CRM_WEBHOOK_URL", "")
    monkeypatch.setattr(settings, "WEBHOOK_URL", "")
    monkeypatch.setattr(
        crm_webhook.httpx,
        "AsyncClient",
        _make_fake_client([], calls),
    )

    ok = asyncio.run(crm_webhook.deliver_hr_callback({"task_id": "TASK-3"}))

    assert ok is False
    assert calls == []


def test_deliver_webhook_serializes_pydantic_model_as_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(settings, "WEBHOOK_URL", "https://default.example.invalid/hook")
    monkeypatch.setattr(settings, "WEBHOOK_MAX_RETRIES", 1)
    monkeypatch.setattr(settings, "WEBHOOK_RETRY_BACKOFF", 0.5)
    monkeypatch.setattr(
        crm_webhook.httpx,
        "AsyncClient",
        _make_fake_client([_SampleResponse(200)], calls),
    )

    model = _SampleModel(
        task_id="TASK-JSON",
        created_at=datetime(2026, 5, 10, 9, 0, 0, tzinfo=timezone.utc),
    )
    ok = asyncio.run(crm_webhook.deliver_webhook(model))

    assert ok is True
    assert calls[0]["json"] == {
        "task_id": "TASK-JSON",
        "created_at": "2026-05-10T09:00:00Z",
    }


def test_deliver_webhook_retries_with_exponential_backoff_then_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []
    sleeps: list[float] = []

    async def _fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(settings, "WEBHOOK_URL", "https://default.example.invalid/hook")
    monkeypatch.setattr(settings, "WEBHOOK_MAX_RETRIES", 3)
    monkeypatch.setattr(settings, "WEBHOOK_RETRY_BACKOFF", 1.5)
    monkeypatch.setattr(crm_webhook.asyncio, "sleep", _fake_sleep)
    monkeypatch.setattr(
        crm_webhook.httpx,
        "AsyncClient",
        _make_fake_client(
            [_SampleResponse(500), httpx.ConnectError("down"), _SampleResponse(200)],
            calls,
        ),
    )

    ok = asyncio.run(crm_webhook.deliver_webhook({"task_id": "TASK-RETRY"}))

    assert ok is True
    assert len(calls) == 3
    assert sleeps == [1.5, 3.0]


def test_deliver_webhook_exhausts_retries_and_returns_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []
    sleeps: list[float] = []

    async def _fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(settings, "WEBHOOK_URL", "https://default.example.invalid/hook")
    monkeypatch.setattr(settings, "WEBHOOK_MAX_RETRIES", 3)
    monkeypatch.setattr(settings, "WEBHOOK_RETRY_BACKOFF", 1.0)
    monkeypatch.setattr(crm_webhook.asyncio, "sleep", _fake_sleep)
    monkeypatch.setattr(
        crm_webhook.httpx,
        "AsyncClient",
        _make_fake_client(
            [_SampleResponse(502), _SampleResponse(503), _SampleResponse(504)],
            calls,
        ),
    )

    ok = asyncio.run(crm_webhook.deliver_webhook({"task_id": "TASK-FAIL"}))

    assert ok is False
    assert len(calls) == 3
    assert sleeps == [1.0, 2.0]
