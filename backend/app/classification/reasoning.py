"""Classify a transcript and check evidence independently of the HTTP provider."""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.analysis.contracts import AnalysisResult
from app.analysis.errors import ClassificationNeedsReview, LLMProcessingError
from app.analysis.ports import Completion, Reasoner, TraceCallback
from app.classification.analysis_prompt import HR_ANALYSIS_TEMPLATE
from app.classification.codes import REASON_CODE_GROUP, ReasonCode
from app.classification.decision import (
    LEGACY_REASON_CODE_ALIASES,
    derive_group_and_decision,
    normalize_model_reason_code,
    parse_interview_date,
    resolve_follow_up_days,
)
from app.classification.evidence import requires_refusal_recheck, requires_start_recheck
from app.classification.model_output import ANALYSIS_OUTPUT_SCHEMA, parse_model_json
from app.classification.system_prompt import SYSTEM_PROMPT

logger = logging.getLogger(__name__)
VIETNAM_TZ = timezone(timedelta(hours=7), name="Asia/Ho_Chi_Minh")
_WEEKDAYS_VI = ("thứ Hai", "thứ Ba", "thứ Tư", "thứ Năm", "thứ Sáu", "thứ Bảy", "Chủ Nhật")


def build_analysis_payload(
    model_name: str,
    transcript: str,
    contact_name: str,
    reference_datetime: datetime | None,
    audio_duration_seconds: float | None,
) -> dict:
    if reference_datetime is not None and reference_datetime.tzinfo is None:
        raise ValueError("reference_datetime phải có múi giờ")
    now_vn = (reference_datetime or datetime.now(VIETNAM_TZ)).astimezone(VIETNAM_TZ)
    today = now_vn.date()
    next_monday = today + timedelta(days=7 - today.weekday())
    prompt = HR_ANALYSIS_TEMPLATE.format(
        contact_name=contact_name,
        context_data=transcript,
        current_date=today.isoformat(),
        current_weekday=_WEEKDAYS_VI[today.weekday()],
        tomorrow_date=(today + timedelta(days=1)).isoformat(),
        day_after_tomorrow=(today + timedelta(days=2)).isoformat(),
        next_monday_date=next_monday.isoformat(),
        monday_after_next_date=(next_monday + timedelta(days=7)).isoformat(),
        audio_duration_seconds=(
            f"{audio_duration_seconds:.1f}" if audio_duration_seconds is not None else "không rõ"
        ),
    )

    payload = {
        "model": model_name,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}],
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "recruitment_call_analysis",
                "strict": True,
                "schema": ANALYSIS_OUTPUT_SCHEMA,
            },
        },
        "temperature": 0.0,  # Tối thiểu sáng tạo -> JSON phải chuẩn xác
        "max_tokens": 1100,
    }
    if model_name.rsplit("/", 1)[-1].split(":", 1)[0] == "gemma4":
        payload["reasoning_effort"] = "none"
    return payload


def _correction_payload(payload: dict, refusal_needs_recheck: bool) -> dict:
    correction = (
        "Đọc lại transcript từ đầu và xác định lời cuối của ỨNG VIÊN. "
        "Chỉ chọn TU_CHOI_LUON nếu trích được nguyên văn lời họ "
        "từ chối chính cơ hội việc làm hoặc yêu cầu ngừng liên hệ. "
        "Phân biệt lời từ chối với việc hoãn lịch, khó đi lại và "
        "công việc đã nghỉ. Nếu thiếu lời từ chối rõ mà vẫn trao đổi "
        "việc làm, chọn mã theo mức thiện chí; không suy diễn từ "
        "nơi từng làm hoặc một lời phủ định riêng lẻ."
        if refusal_needs_recheck
        else "Đọc lại transcript từ đầu, chú ý đoạn cuối. Phân biệt ứng viên xác nhận "
        "sẽ đến nhận việc với một khả năng còn điều kiện hoặc "
        "lời HR đề xuất. Nếu ứng viên sẵn sàng phỏng vấn nhưng cần "
        "đổi lịch, chọn HEN_PHONG_VAN với appointment_date=null. "
        "Chỉ chọn HEN_XA khi chưa rõ thiện chí phỏng vấn."
    )
    return {
        **payload,
        "messages": [
            *payload["messages"],
            {
                "role": "user",
                "content": (
                    "Kiểm tra lại kết luận trước khi trả JSON. "
                    + correction
                    + " Trích đúng lời ỨNG VIÊN vào candidate_evidence; "
                    "phân tích lại toàn bộ transcript và trả JSON đúng schema."
                ),
            },
        ],
    }


def _refusal_fallback(trace_callback: TraceCallback | None) -> dict:
    logger.warning("Không xác minh được lời từ chối; giữ ứng viên trong luồng follow-up để nghe lại.")
    if trace_callback is not None:
        trace_callback(
            {
                "event": "fallback",
                "attempt": 2,
                "from_reason_code": ReasonCode.TU_CHOI_LUON.value,
                "reason_code": ReasonCode.TRAO_DOI_THEM.value,
                "requires_review": True,
                "reason": "Không xác minh được lời ứng viên từ chối công việc hoặc ngừng liên hệ.",
            }
        )
    return {
        "reason_code": ReasonCode.TRAO_DOI_THEM.value,
        "summary": (
            "Cần nghe lại audio để xác định quyết định cuối của ứng viên. "
            "Chưa xác minh được lời từ chối cơ hội việc làm hoặc yêu cầu ngừng liên hệ. "
            "HR tiếp tục liên hệ để xác nhận nhu cầu và lịch phù hợp."
        ),
        "appointment_date": None,
        "follow_up_days": None,
        "candidate_evidence": "",
        "refusal_basis": "none",
        "summary_needs_review": True,
        "summary_review_reason": "Chưa xác minh được quyết định cuối của ứng viên.",
    }


def _resolve_decision(
    parsed_data: dict,
    audio_duration_seconds: float | None,
    fell_back_to_follow_up: bool,
    trace_callback: TraceCallback | None,
) -> AnalysisResult:
    raw_reason_code = parsed_data["reason_code"]
    reason_code = normalize_model_reason_code(raw_reason_code)
    if raw_reason_code != reason_code.value and trace_callback is not None:
        trace_callback(
            {
                "event": "reason_code_normalized",
                "from_reason_code": raw_reason_code,
                "reason_code": reason_code.value,
            }
        )
    if reason_code == ReasonCode.KNM_DAP_MAY and (
        audio_duration_seconds is None or audio_duration_seconds >= 15
    ):
        raise ClassificationNeedsReview(
            "KNM_DAP_MAY chỉ dùng khi audio dưới 15 giây và ứng viên chủ động cúp máy."
        )
    status_group, call_decision = derive_group_and_decision(reason_code)
    summary_needs_review = parsed_data["summary_needs_review"]
    if summary_needs_review and trace_callback is not None:
        trace_callback(
            {
                "event": "summary_review",
                "reason": parsed_data["summary_review_reason"]
                or "Thiếu dữ kiện cốt lõi để xác minh summary.",
            }
        )
    result = AnalysisResult(
        summary=parsed_data.get("summary") or "Không có tóm tắt.",
        status_group=status_group,
        reason_code=reason_code,
        call_decision=call_decision,
        appointment_date=parse_interview_date(parsed_data, reason_code),
        follow_up_days=resolve_follow_up_days(parsed_data, reason_code),
    )
    if trace_callback is not None:
        trace_callback(
            {
                "event": "final",
                "outcome": "accepted",
                "reason_code": result.reason_code.value,
                "status_group": result.status_group,
                "call_decision": result.call_decision.value,
                "requires_review": fell_back_to_follow_up or summary_needs_review,
            }
        )
    return result


@dataclass(frozen=True)
class TranscriptClassifier:
    reasoner: Reasoner

    async def request_candidate_decision(
        self,
        complete: Completion,
        payload: dict,
        *,
        trace_callback: TraceCallback | None = None,
        attempt: int = 1,
    ) -> dict:
        for request_attempt in (1, 2):
            reply = await complete(payload)
            raw_text = reply.content
            finish_reason = reply.finish_reason
            has_reasoning = reply.has_reasoning
            parsed = parse_model_json(raw_text) if raw_text.strip() else {}
            if trace_callback is not None:
                trace_callback(
                    {
                        "event": "model_response",
                        "attempt": attempt,
                        "request_attempt": request_attempt,
                        "model": payload.get("model"),
                        "raw_response": raw_text,
                        "parsed": parsed,
                        "finish_reason": finish_reason,
                        "has_reasoning": has_reasoning,
                        "prompt_tokens": reply.usage.get("prompt_tokens"),
                        "completion_tokens": reply.usage.get("completion_tokens"),
                        "max_tokens": payload.get("max_tokens"),
                    }
                )
            reason_code = parsed.get("reason_code") if isinstance(parsed, dict) else None
            if (
                finish_reason != "length"
                and isinstance(reason_code, str)
                and (reason_code in REASON_CODE_GROUP or reason_code in LEGACY_REASON_CODE_ALIASES)
            ):
                break
            if finish_reason == "length":
                problem = "Ollama chạm giới hạn token trước khi hoàn tất JSON."
            elif not raw_text.strip():
                problem = "Ollama trả nội dung rỗng."
            else:
                problem = "Ollama trả JSON không hợp lệ hoặc reason_code không nằm trong bộ mã."
            detail = f"{problem} finish_reason={finish_reason!r}, has_reasoning={has_reasoning}."
            if request_attempt == 2:
                raise LLMProcessingError(detail)
            logger.warning("%s Thử lại một lần với ngân sách token lớn hơn.", detail)
            payload = {**payload, "max_tokens": 2200}
        if not isinstance(parsed.get("summary_needs_review"), bool):
            parsed["summary_needs_review"] = True
            parsed["summary_review_reason"] = "Model không báo trạng thái kiểm tra summary."
        elif not isinstance(parsed.get("summary_review_reason"), str):
            parsed["summary_needs_review"] = True
            parsed["summary_review_reason"] = "Model không nêu được lý do kiểm tra summary."
        return parsed

    async def _check_evidence(
        self,
        complete: Completion,
        payload: dict,
        transcript: str,
        trace_callback: TraceCallback | None,
    ) -> tuple[dict, bool]:
        for attempt in (1, 2):
            data = await self.request_candidate_decision(
                complete,
                payload,
                trace_callback=trace_callback,
                attempt=attempt,
            )
            refusal = requires_refusal_recheck(data, transcript)
            success = requires_start_recheck(data, transcript)
            if trace_callback is not None:
                trace_callback(
                    {
                        "event": "guard",
                        "attempt": attempt,
                        "refusal_needs_recheck": refusal,
                        "success_needs_recheck": success,
                    }
                )
            if not (refusal or success):
                return data, False
            if attempt == 1:
                logger.warning("Reason code thiếu bằng chứng hoặc mâu thuẫn summary; phân loại lại một lần.")
                payload = _correction_payload(payload, refusal)
            elif refusal:
                return _refusal_fallback(trace_callback), True
        raise ClassificationNeedsReview("Không đủ bằng chứng để chốt DI_LAM; cần người nghe kiểm tra audio.")

    async def classify_candidate_transcript(
        self,
        transcript: str,
        contact_name: str,
        context_type: str = "hr",
        *,
        reference_datetime: datetime | None = None,
        audio_duration_seconds: float | None = None,
        trace_callback: TraceCallback | None = None,
    ) -> AnalysisResult:
        """Retry invalid output once per decision and recheck disputed evidence once."""
        if context_type != "hr":
            raise LLMProcessingError(f"Chưa có bộ reason_code cho context_type={context_type!r}")

        try:
            payload = build_analysis_payload(
                self.reasoner.model_name,
                transcript,
                contact_name,
                reference_datetime,
                audio_duration_seconds,
            )
            async with self.reasoner.session() as complete:
                parsed, fallback = await self._check_evidence(complete, payload, transcript, trace_callback)
            return _resolve_decision(parsed, audio_duration_seconds, fallback, trace_callback)
        except LLMProcessingError as exc:
            if trace_callback is not None:
                trace_callback({"event": "final", "outcome": exc.trace_outcome, "error": str(exc)})
            raise
        except Exception as exc:
            logger.error("Xử lý LLM thất bại (%s)", type(exc).__name__)
            raise LLMProcessingError(
                f"Quá trình phân tích dữ liệu hội thoại gặp sự cố cục bộ: {exc}"
            ) from exc
