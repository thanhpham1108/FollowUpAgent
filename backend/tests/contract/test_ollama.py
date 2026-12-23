import asyncio
import importlib
import json
from datetime import datetime, timezone
from unittest.mock import patch

import httpx
import pytest

from app.classification.codes import ReasonCode

llm_module = importlib.import_module("app.classification.llm")


def test_llm_prompt_uses_server_date_and_rejects_long_knm():
    class Response:
        status_code = 200
        text = ""

        def raise_for_status(self):
            pass

        def json(self):
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "summary": "Ứng viên cúp máy.",
                                    "reason_code": "KNM_DAP_MAY",
                                    "appointment_date": None,
                                    "follow_up_days": None,
                                    "candidate_evidence": "",
                                    "refusal_basis": "none",
                                }
                            )
                        }
                    }
                ]
            }

    class Client:
        def __init__(self, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, url, json):
            prompt = json["messages"][1]["content"]
            assert "thứ Hai tuần sau: 2026-11-09" in prompt
            assert "thứ Hai tới: 2026-11-16" in prompt
            assert "20.0 giây" in prompt
            return Response()

    with patch.object(llm_module.httpx, "AsyncClient", Client):
        with pytest.raises(llm_module.ClassificationNeedsReview):
            asyncio.run(
                llm_module.llm_service.analyze_audio(
                    "HR: Chào anh. Ứng viên: Alo.",
                    "Ứng viên",
                    reference_datetime=datetime(2026, 11, 8, tzinfo=timezone.utc),
                    audio_duration_seconds=20,
                )
            )


def test_conditional_start_is_rechecked_as_interview_willingness():
    answers = [
        {
            "summary": "Ứng viên có thể đi trước ngày 15, hẹn gọi lại ngày 13/14.",
            "reason_code": "DI_LAM",
            "appointment_date": None,
            "follow_up_days": None,
            "candidate_evidence": "Có thể anh đi trước ngày 15",
            "refusal_basis": "none",
            "summary_needs_review": False,
            "summary_review_reason": "",
        },
        {
            "summary": "Ứng viên bận việc gia đình và không kịp xe thứ Hai. Anh nói 'Có thể anh đi trước ngày 15' nhưng chưa xác nhận ngày đi làm. HR đã tư vấn việc làm và hẹn gọi lại ngày 13 hoặc 14 để thống nhất. Hai bên đã có Zalo để trao đổi tiếp.",
            "reason_code": "HEN_PHONG_VAN",
            "appointment_date": None,
            "follow_up_days": None,
            "candidate_evidence": "Có thể anh đi trước ngày 15",
            "refusal_basis": "none",
            "summary_needs_review": False,
            "summary_review_reason": "",
        },
    ]

    class Response:
        status_code = 200
        text = ""

        def __init__(self, content):
            self.content = content

        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": json.dumps(self.content)}}]}

    class Client:
        def __init__(self, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, url, json):
            return Response(answers.pop(0))

    transcript = "HR: Thứ Hai anh đi phỏng vấn được không? Ứng viên: Có thể anh đi trước ngày 15. HR: Ngày 13/14 em gọi lại. Ứng viên: Ok em."
    trace = []
    with patch.object(llm_module.httpx, "AsyncClient", Client):
        result = asyncio.run(
            llm_module.llm_service.analyze_audio(
                transcript,
                "Ứng viên",
                trace_callback=trace.append,
            )
        )
    assert not answers
    assert result.reason_code == ReasonCode.HEN_PHONG_VAN
    assert result.status_group == 4
    assert result.appointment_date is None
    assert result.follow_up_days is None
    assert [entry["event"] for entry in trace] == [
        "model_response",
        "guard",
        "model_response",
        "guard",
        "final",
    ]
    assert [entry["attempt"] for entry in trace if entry["event"] == "model_response"] == [1, 2]
    assert trace[0]["parsed"]["reason_code"] == "DI_LAM"
    assert trace[2]["parsed"]["reason_code"] == "HEN_PHONG_VAN"
    assert trace[-1]["outcome"] == "accepted"


def test_refusal_guard_keeps_ambiguous_retry_in_follow_up_with_review_flag():
    answer = {
        "summary": "Ứng viên đang làm nơi khác, hỏi lương và nhận thông tin qua Zalo.",
        "reason_code": "TU_CHOI_LUON",
        "appointment_date": None,
        "follow_up_days": None,
        "candidate_evidence": "Anh đang đi làm rồi",
        "refusal_basis": "explicit_job_refusal",
        "summary_needs_review": False,
        "summary_review_reason": "",
    }

    class Response:
        status_code = 200
        text = ""

        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": json.dumps(answer)}}]}

    class Client:
        def __init__(self, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, url, json):
            return Response()

    trace = []
    with patch.object(llm_module.httpx, "AsyncClient", Client):
        result = asyncio.run(
            llm_module.llm_service.analyze_audio(
                "Ứng viên: Anh đang đi làm rồi, gửi Zalo anh xem thêm.",
                "Ứng viên",
                trace_callback=trace.append,
            )
        )
    assert sum(entry["event"] == "model_response" for entry in trace) == 2
    assert result.reason_code == ReasonCode.TRAO_DOI_THEM
    assert result.call_decision.value == "FOLLOW_UP"
    assert "cần nghe lại" in result.summary.lower()
    assert "từ chối công việc" not in result.summary.lower()
    assert trace[-3]["event"] == "fallback"
    assert trace[-3]["requires_review"] is True
    assert trace[-2]["event"] == "summary_review"
    assert trace[-1]["outcome"] == "accepted"
    assert trace[-1]["requires_review"] is True


def test_truncated_model_json_is_reported_before_reason_guard():
    class Response:
        status_code = 200
        text = ""

        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": '{"reason_code": "TU_CHOI_LUON"'}}]}

    class Client:
        async def post(self, url, json):
            return Response()

    trace = []
    with pytest.raises(llm_module.LLMProcessingError, match="JSON không hợp lệ"):
        asyncio.run(
            llm_module.llm_service._request_analysis(
                Client(),
                {},
                trace_callback=trace.append,
            )
        )
    assert trace[0]["event"] == "model_response"
    assert trace[0]["parsed"] == {}


def test_gemma_retries_empty_answer_and_still_runs_success_guard(monkeypatch):
    monkeypatch.setattr(llm_module.settings, "OLLAMA_MODEL_NAME", "gemma4:e4b")
    requests = []
    responses = iter(
        [
            {"finish_reason": "length", "message": {"content": "", "reasoning": "draft"}},
            {
                "finish_reason": "stop",
                "message": {
                    "content": json.dumps(
                        {
                            "reason_code": "DI_LAM",
                            "candidate_evidence": "Anh mai mới ra",
                            "summary": "Ứng viên xác nhận mai đến nhận việc.",
                            "summary_needs_review": False,
                            "summary_review_reason": "",
                        }
                    )
                },
            },
        ]
    )

    def respond(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [next(responses)], "usage": {"completion_tokens": 1100}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    trace = []
    with patch.object(llm_module.httpx, "AsyncClient", return_value=client):
        result = asyncio.run(
            llm_module.llm_service.analyze_audio(
                "[380–400s] Kênh 1: Anh mai mới ra.\n[400–405s] Kênh 2: Vâng, em chào anh.",
                "Ứng viên",
                trace_callback=trace.append,
            )
        )

    assert [request["reasoning_effort"] for request in requests] == ["none", "none"]
    assert [request["max_tokens"] for request in requests] == [1100, 2200]
    assert trace[0]["finish_reason"] == "length"
    assert trace[0]["has_reasoning"] is True
    assert trace[0]["completion_tokens"] == 1100
    assert trace[1]["request_attempt"] == 2
    assert result.reason_code == ReasonCode.DI_LAM
    assert result.status_group == 5
    assert result.call_decision.value == "SUCCESS"


def test_ollama_read_timeout_is_distinct_from_unavailable():
    request = httpx.Request("POST", "http://localhost:11434/v1/chat/completions")
    timeout = llm_module._ollama_request_error(httpx.ReadTimeout("", request=request))
    offline = llm_module._ollama_request_error(httpx.ConnectError("refused", request=request))
    assert "ReadTimeout" in str(timeout)
    assert not isinstance(timeout, llm_module.OllamaUnavailable)
    assert isinstance(offline, llm_module.OllamaUnavailable)


def test_uncertain_summary_emits_review_event_without_changing_reason_code():
    answer = {
        "summary": "Ứng viên muốn trao đổi thêm về việc làm.",
        "reason_code": "TRAO_DOI_THEM",
        "appointment_date": None,
        "follow_up_days": None,
        "candidate_evidence": "Gửi em thông tin",
        "refusal_basis": "none",
        "summary_needs_review": True,
        "summary_review_reason": "Không rõ người nói về nơi ở.",
    }

    class Response:
        status_code = 200
        text = ""

        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": json.dumps(answer)}}]}

    class Client:
        def __init__(self, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, url, json):
            return Response()

    trace = []
    with patch.object(llm_module.httpx, "AsyncClient", Client):
        result = asyncio.run(
            llm_module.llm_service.analyze_audio(
                "Ứng viên: Gửi em thông tin",
                "Ứng viên",
                trace_callback=trace.append,
            )
        )
    assert result.reason_code == ReasonCode.TRAO_DOI_THEM
    assert [event["event"] for event in trace] == [
        "model_response",
        "guard",
        "summary_review",
        "final",
    ]
    assert trace[-1]["requires_review"] is True


def test_ollama_schema_fallback_uses_openai_compatible_json_mode():
    formats = []

    class Response:
        def __init__(self, status_code):
            self.status_code = status_code
            self.text = "unsupported response_format json_schema" if status_code == 400 else ""

        def raise_for_status(self):
            assert self.status_code == 200

        def json(self):
            return {"choices": [{"message": {"content": '{"reason_code":"DI_LAM"}'}}]}

    class Client:
        async def post(self, url, json):
            formats.append(json.get("response_format"))
            return Response(400 if len(formats) == 1 else 200)

    result = asyncio.run(
        llm_module.llm_service._request_analysis(Client(), {"response_format": {"type": "json_schema"}})
    )
    assert formats == [{"type": "json_schema"}, {"type": "json_object"}]
    assert result["reason_code"] == "DI_LAM"


def test_malformed_token_usage_is_only_read_when_tracing():
    class FakeClient:
        async def post(self, url, json):
            return httpx.Response(
                200,
                request=httpx.Request("POST", url),
                json={
                    "choices": [{"message": {"content": '{"reason_code": "KHACH_BAN"}'}}],
                    "usage": "unknown",
                },
            )

    parsed = asyncio.run(llm_module.llm_service._request_analysis(FakeClient(), {}))
    assert parsed["reason_code"] == "KHACH_BAN"

    # V1 reads token metadata only when writing a trace. Plain inference ignores it.
    trace = []
    with pytest.raises(AttributeError, match="get"):
        asyncio.run(llm_module.llm_service._request_analysis(FakeClient(), {}, trace_callback=trace.append))
    assert trace == []
