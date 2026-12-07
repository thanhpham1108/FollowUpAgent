# -------------------------------------------------------
# app/classification/llm.py
# Giao tiếp với Local LLM (Ollama API) thay vì file GGUF
# -------------------------------------------------------
import logging
import json
import re
import unicodedata
import httpx
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Optional

from app.core.config import settings
from app.schemas.response import AnalysisResult
from app.classification.codes import GROUP_CALL_DECISION, REASON_CODE_GROUP, ReasonCode
from app.core.exceptions import LLMProcessingError
from app.classification.analysis_prompt import HR_ANALYSIS_TEMPLATE
from app.classification.system_prompt import SYSTEM_PROMPT

logger = logging.getLogger(__name__)
VIETNAM_TZ = timezone(timedelta(hours=7), name="Asia/Ho_Chi_Minh")
_WEEKDAYS_VI = ("thứ Hai", "thứ Ba", "thứ Tư", "thứ Năm", "thứ Sáu", "thứ Bảy", "Chủ Nhật")
OLLAMA_READ_TIMEOUT = 300.0


class ClassificationNeedsReview(LLMProcessingError):
    """Không đủ bằng chứng để tự động chốt reason code."""


class OllamaUnavailable(LLMProcessingError):
    """Endpoint hoặc model Ollama chưa sẵn sàng để chạy batch."""


def _ollama_request_error(exc: httpx.RequestError) -> LLMProcessingError:
    detail = str(exc).strip() or "không có thông báo chi tiết"
    if isinstance(exc, httpx.ReadTimeout):
        return LLMProcessingError(
            f"Ollama quá thời gian chờ phản hồi (ReadTimeout tại {exc.request.url})."
        )
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
        return OllamaUnavailable(
            f"Không thể kết nối tới Ollama tại {exc.request.url} ({type(exc).__name__}): {detail}"
        )
    return LLMProcessingError(
        f"Request tới Ollama tại {exc.request.url} thất bại ({type(exc).__name__}): {detail}"
    )


_REFUSAL_PATTERNS = (
    r"\bkhong co nhu cau\b",
    r"\bkhong quan tam\b",
    r"\bkhong muon (?:nhan viec|di lam|lam viec)\b",
    r"\bkhong dong y (?:nhan viec|di lam)\b",
    r"\bkhong (?:nhan viec|di lam|lam viec)\b",
    r"\bthoi (?:khong di|khong lam)\b",
    r"\bdung goi (?:nua|lai)\b",
    r"\btu choi (?:cong viec|loi moi|di lam)\b",
)
_STOP_CONTACT_PATTERNS = (
    r"\bdung (?:goi|lien he) (?:nua|lai)\b",
    r"\b(?:khong|dung) (?:goi|lien he) (?:cho|voi) (?:anh|em|toi|minh) (?:nua|lai)\b",
    r"\bkhong muon (?:duoc|bi) (?:goi|lien he) (?:nua|lai)\b",
)
_POSITIVE_PATTERNS = (
    r"\bdong y (?:nhan viec|di lam|den lam|den phong van)\b",
    r"\bxac nhan (?:di lam|nhan viec)\b",
    r"\bsan sang (?:di lam|nhan viec)\b",
    r"\bchot (?:lich phong van|ngay di lam|di lam)\b",
    r"\bhen phong van\b",
    r"\bmai (?:anh|em|minh) ra\b",
)
_SCHEDULE_ONLY_PATTERNS = (
    r"\bkhong kip (?:xe|di|xuong|den)\b",
    r"\bviec gia dinh\b",
    r"\b(?:thu hai|thu ba|thu tu|thu nam|thu sau|hom nay|ngay mai|ngay \d{1,2})\b",
    r"\bde (?:anh|em|minh) (?:xem|sap xep)\b",
)
_CONTINUATION_PATTERNS = (
    r"\bco the (?:di|den|xuong|nhan viec)\b",
    r"\b(?:hen|se) (?:goi|lien he) lai\b",
    r"\bsau khi sap xep\b",
    r"\bchua chot\b",
)
_UNCERTAIN_COMMITMENT_PATTERNS = (
    r"\bco the\b",
    r"\bchua (?:biet|chac|chot)\b",
    r"\bde (?:anh|em|minh) (?:xem|sap xep)\b",
    r"\b(?:hen|se) (?:goi|lien he) lai\b",
    r"\b(?:neu|khi nao|luc nao|tuy)\b",
    r"\b(?:chua|khong) (?:di lam|nhan viec|bat dau lam)\b",
)
_START_COMMITMENT_PATTERNS = (
    r"\b(?:dong y|xac nhan|san sang) (?:di lam|nhan viec|den lam|bat dau lam)\b",
    r"\b(?:anh|em|minh|toi|chi) (?:se )?(?:di lam|nhan viec|bat dau lam)\b",
    r"\b(?:mai|hom nay|ngay kia) (?:anh|em|minh|toi|chi) (?:se |moi )?(?:ra|den|xuong|di lam|nhan viec)\b",
    r"\b(?:anh|em|minh|toi|chi) (?:ngay )?mai (?:se |moi )?(?:ra|den|xuong|di lam|nhan viec)\b",
    r"\b(?:anh|em|minh|toi|chi) (?:se )?(?:ra|den|xuong) (?:nha may |cong ty )?(?:de )?(?:di lam|nhan viec|bat dau lam)\b",
)


def _plain_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value or "").casefold().replace("đ", "d")
    letters = "".join(c for c in normalized if not unicodedata.combining(c))
    return re.sub(r"[^\w]+", " ", letters).strip()


def _candidate_quote_is_supported(quote: str, transcript: str) -> bool:
    quote_text = _plain_text(quote).strip()
    if not quote_text:
        return False
    lines = transcript.splitlines()
    candidate_lines = [line.split("Ứng viên:", 1)[1] for line in lines if "Ứng viên:" in line]
    if candidate_lines:
        return any(quote_text in _plain_text(line) for line in candidate_lines)
    gipformer_lines = [
        match[1] for line in lines if (match := re.match(r"^\[.*?\]\s*Kênh \d+:\s*(.*)", line))
    ]
    if gipformer_lines:
        return any(quote_text in _plain_text(line) for line in gipformer_lines)
    return quote_text in _plain_text(transcript)


def _needs_refusal_recheck(parsed: dict, transcript: str) -> bool:
    if parsed.get("reason_code") != ReasonCode.TU_CHOI_LUON.value:
        return False
    summary = _plain_text(parsed.get("summary", ""))
    quote = parsed.get("candidate_evidence") or ""
    quote_text = _plain_text(quote)
    positive_summary = any(
        not re.search(r"\b(?:khong|chua)\s+$", summary[max(0, match.start() - 12):match.start()])
        for pattern in _POSITIVE_PATTERNS
        for match in re.finditer(pattern, summary)
    )
    if (
        positive_summary
        or any(re.search(pattern, summary) for pattern in _CONTINUATION_PATTERNS)
        or not _candidate_quote_is_supported(quote, transcript)
    ):
        return True
    source_text = _plain_text(transcript)
    quote_start = source_text.find(quote_text)
    if quote_start < 0:
        return True
    quote_end = quote_start + len(quote_text)
    later_text = source_text[quote_end:]
    if any(re.search(pattern, later_text) for pattern in (*_POSITIVE_PATTERNS, *_CONTINUATION_PATTERNS)):
        return True
    if parsed.get("refusal_basis") == "stop_contact":
        return not any(re.search(pattern, quote_text) for pattern in _STOP_CONTACT_PATTERNS)
    if parsed.get("refusal_basis") == "explicit_job_refusal":
        if any(re.search(pattern, quote_text) for pattern in _SCHEDULE_ONLY_PATTERNS):
            return True
        return not any(re.search(pattern, quote_text) for pattern in _REFUSAL_PATTERNS)
    return True


def _needs_success_recheck(parsed: dict, transcript: str) -> bool:
    """Do not mark a conditional plan or a future callback as a confirmed start."""
    if parsed.get("reason_code") != ReasonCode.DI_LAM.value:
        return False
    quote = parsed.get("candidate_evidence") or ""
    if not _candidate_quote_is_supported(quote, transcript):
        return True
    evidence = _plain_text(quote)
    summary = _plain_text(parsed.get("summary", ""))
    if any(re.search(pattern, evidence) for pattern in _UNCERTAIN_COMMITMENT_PATTERNS):
        return True
    if re.search(r"\bphong van\b", evidence):
        return True
    return not any(re.search(pattern, evidence) for pattern in _START_COMMITMENT_PATTERNS) or bool(
        re.search(r"\b(?:chua|khong|con thieu) (?:du giay to|du ho so|co can cuoc|co cccd|giay to bat buoc|ho so bat buoc)\b", summary)
    )


def _appointment_date(parsed: dict, reason_code: ReasonCode) -> str | None:
    if reason_code != ReasonCode.HEN_PHONG_VAN:
        return None
    value = parsed.get("appointment_date")
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError as exc:
        raise LLMProcessingError(f"appointment_date không hợp lệ: {value!r}") from exc


def _follow_up_days(parsed: dict, reason_code: ReasonCode) -> int | None:
    if reason_code != ReasonCode.HEN_XA:
        return None
    value = parsed.get("follow_up_days")
    if value is None:
        return 7
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 365:
        raise LLMProcessingError(f"follow_up_days không hợp lệ: {value!r}")
    return value

_ANALYSIS_OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "reason_code": {"type": "string", "enum": [code.value for code in ReasonCode]},
        "appointment_date": {"type": ["string", "null"]},
        "follow_up_days": {"type": ["integer", "null"]},
        "candidate_evidence": {"type": "string"},
        "refusal_basis": {"type": "string", "enum": ["none", "explicit_job_refusal", "stop_contact"]},
        "summary_needs_review": {"type": "boolean"},
        "summary_review_reason": {"type": "string"},
    },
    "required": [
        "summary",
        "reason_code",
        "appointment_date",
        "follow_up_days",
        "candidate_evidence",
        "refusal_basis",
        "summary_needs_review",
        "summary_review_reason",
    ],
    "additionalProperties": False,
}

# Older Ollama JSON modes can still emit a removed code; never expose it to CRM.
_LEGACY_REASON_CODE_ALIASES = {
    "SUY_NGHI_THEM": ReasonCode.TRAO_DOI_THEM.value,
    "CHO_GIAY_TO": ReasonCode.TRAO_DOI_THEM.value,
}


class LLMService:
    _instance: Optional["LLMService"] = None

    def __new__(cls, *args, **kwargs):
        """Pattern: Singleton — Đảm bảo chỉ tạo duy nhất 1 instance hệ thống"""
        if not cls._instance:
            cls._instance = super(LLMService, cls).__new__(cls, *args, **kwargs)
        return cls._instance

    def load_model(self) -> None:
        """Kiểm tra kết nối tới Ollama khi hệ thống startup"""
        logger.info(f"Đang kiểm tra kết nối tới Ollama tại: {settings.OLLAMA_API_BASE_URL}")
        try:
            # Lấy status từ Ollama
            response = httpx.get(f"{settings.OLLAMA_API_BASE_URL.replace('/v1', '')}/api/tags", timeout=5.0)
            if response.status_code == 200:
                logger.info(f"Kết nối Ollama thành công. Các model có sẵn: {[m['name'] for m in response.json().get('models', [])]}")
            else:
                logger.warning(f"Ollama phản hồi mã lỗi {response.status_code}")
        except Exception as e:
            logger.error(f"Không thể kết nối tới Ollama API: {e}. Vui lòng đảm bảo Ollama đang chạy ở cổng 11434.")

    def is_ready(self) -> bool:
        """Luôn trả về True vì Ollama chạy độc lập"""
        return True

    async def check_model_available(self) -> None:
        endpoint = f"{settings.OLLAMA_API_BASE_URL.rstrip('/')}/models"
        model = settings.OLLAMA_MODEL_NAME
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(endpoint)
                response.raise_for_status()
                models = {entry["id"] for entry in response.json()["data"]}
        except httpx.RequestError as exc:
            raise _ollama_request_error(exc) from exc
        except httpx.HTTPStatusError as exc:
            raise OllamaUnavailable(f"Ollama trả HTTP {exc.response.status_code} tại {endpoint}.") from exc
        except (KeyError, TypeError, ValueError) as exc:
            raise OllamaUnavailable(f"Danh sách model từ {endpoint} có cấu trúc không hợp lệ.") from exc
        default_tag = f"{model}:latest" if ":" not in model.rsplit("/", 1)[-1] else model
        if model not in models and default_tag not in models:
            raise OllamaUnavailable(f"Ollama đang chạy nhưng chưa có model {model} tại {endpoint}.")

    def _safe_parse_json(self, text: str) -> dict:
        """
        Hàm bóc tách phần JSON thuần từ dữ liệu thô sinh ra bởi LLM.
        Xử lý được các trường hợp:
        - JSON thuần
        - JSON bọc trong ```json ... ```
        - JSON lẫn lộn với 'thinking' block hoặc text thừa trước/sau
        """
        import re
        text = text.strip()

        # Bước 1: Loại bỏ markdown code block nếu có
        if "```" in text:
            # Lấy phần trong block ```json ... ``` hoặc ``` ... ```
            match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
            if match:
                text = match.group(1).strip()

        # Bước 2: Thử parse thẳng (trường hợp đơn giản nhất)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # Bước 3: Dùng regex để bóc cục JSON đầu tiên trong đống text thừa
        # (Xử lý trường hợp Qwen trả về 'thinking' block nằm trước JSON)
        match = re.search(r"\{[\s\S]*\}", text)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError as e:
                logger.warning(f"Bóc tách JSON bằng regex thất bại: {e}. Text gốc (150 ký tự đầu): {text[:150]}")

        logger.error(f"Không thể bóc tách JSON từ response của LLM. Text gốc: {text[:300]}")
        return {}

    async def _post_analysis(self, client: httpx.AsyncClient, payload: dict) -> httpx.Response:
        endpoint = f"{settings.OLLAMA_API_BASE_URL.rstrip('/')}/chat/completions"
        active_payload = payload
        response = await client.post(endpoint, json=active_payload)
        for response_format in ({"type": "json_object"}, None):
            if response.status_code not in (400, 422) or not any(
                marker in response.text.lower()
                for marker in ("json_schema", "json schema", "response_format", "response format")
            ):
                break
            fallback_payload = dict(active_payload)
            if response_format is None:
                fallback_payload.pop("response_format", None)
                logger.warning("Ollama không hỗ trợ JSON mode; thử lại bằng prompt JSON thuần.")
            else:
                fallback_payload["response_format"] = response_format
                logger.warning("Ollama không hỗ trợ JSON Schema; thử lại bằng JSON mode.")
            active_payload = fallback_payload
            response = await client.post(endpoint, json=active_payload)
        if response.status_code == 404:
            raise OllamaUnavailable(
                f"Ollama trả HTTP 404 tại {endpoint}. Kiểm tra endpoint và model {payload['model']}."
            )
        response.raise_for_status()
        return response

    async def _request_analysis(
        self, client: httpx.AsyncClient, payload: dict, *,
        trace_callback: Callable[[dict], None] | None = None, attempt: int = 1,
    ) -> dict:
        for request_attempt in (1, 2):
            response = await self._post_analysis(client, payload)
            try:
                body = response.json()
                choice = body["choices"][0]
                message = choice["message"]
                if not isinstance(message, dict):
                    raise TypeError("message không phải object")
            except (ValueError, LookupError, TypeError) as exc:
                raise LLMProcessingError("Ollama trả response thiếu choices[0].message hợp lệ.") from exc
            content = message.get("content")
            raw_text = content if isinstance(content, str) else ""
            finish_reason = choice.get("finish_reason")
            has_reasoning = bool(message.get("reasoning") or message.get("reasoning_content") or message.get("thinking"))
            usage = body.get("usage") or {}
            parsed = self._safe_parse_json(raw_text) if raw_text.strip() else {}
            if trace_callback is not None:
                trace_callback({
                    "event": "model_response", "attempt": attempt, "request_attempt": request_attempt,
                    "model": payload.get("model"), "raw_response": raw_text, "parsed": parsed,
                    "finish_reason": finish_reason, "has_reasoning": has_reasoning,
                    "prompt_tokens": usage.get("prompt_tokens"),
                    "completion_tokens": usage.get("completion_tokens"),
                    "max_tokens": payload.get("max_tokens"),
                })
            reason_code = parsed.get("reason_code") if isinstance(parsed, dict) else None
            if finish_reason != "length" and isinstance(reason_code, str) and (
                reason_code in REASON_CODE_GROUP or reason_code in _LEGACY_REASON_CODE_ALIASES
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

    async def analyze_audio(
        self,
        transcript: str,
        contact_name: str,
        context_type: str = "hr",
        *,
        reference_datetime: datetime | None = None,
        audio_duration_seconds: float | None = None,
        trace_callback: Callable[[dict], None] | None = None,
    ) -> AnalysisResult:
        """
        Xử lý phân tích dữ liệu bằng cách gửi HTTP Request tới Ollama
        """
        if context_type != "hr":
            raise LLMProcessingError(f"Chưa có bộ reason_code cho context_type={context_type!r}")

        try:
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

            logger.info(f"Đang đẩy dữ liệu phân tích ({context_type}) cho: {contact_name} qua Ollama...")
            
            # Tạo payload chuẩn OpenAI API compatible cho Ollama — dùng system prompt V2
            payload = {
                "model": settings.OLLAMA_MODEL_NAME,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt}
                ],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "recruitment_call_analysis",
                        "strict": True,
                        "schema": _ANALYSIS_OUTPUT_SCHEMA,
                    },
                },
                "temperature": 0.0,  # Tối thiểu sáng tạo -> JSON phải chuẩn xác
                "max_tokens": 1100,
            }
            if settings.OLLAMA_MODEL_NAME.rsplit("/", 1)[-1].split(":", 1)[0] == "gemma4":
                payload["reasoning_effort"] = "none"

            fell_back_to_follow_up = False
            async with httpx.AsyncClient(timeout=httpx.Timeout(OLLAMA_READ_TIMEOUT, connect=5.0)) as client:
                parsed_data = await self._request_analysis(
                    client, payload, trace_callback=trace_callback, attempt=1,
                )
                refusal_needs_recheck = _needs_refusal_recheck(parsed_data, transcript)
                success_needs_recheck = _needs_success_recheck(parsed_data, transcript)
                if trace_callback is not None:
                    trace_callback({
                        "event": "guard", "attempt": 1,
                        "refusal_needs_recheck": refusal_needs_recheck,
                        "success_needs_recheck": success_needs_recheck,
                    })
                if refusal_needs_recheck or success_needs_recheck:
                    logger.warning("Reason code thiếu bằng chứng hoặc mâu thuẫn summary; phân loại lại một lần.")
                    correction = (
                        "Đọc lại transcript từ đầu và xác định lời cuối của ỨNG VIÊN. "
                        "Chỉ chọn TU_CHOI_LUON nếu trích được nguyên văn lời họ "
                        "từ chối chính cơ hội việc làm hoặc yêu cầu ngừng liên hệ. "
                        "Phân biệt lời từ chối với việc hoãn lịch, khó đi lại và "
                        "công việc đã nghỉ. Nếu thiếu lời từ chối rõ mà vẫn trao đổi "
                        "việc làm, chọn mã theo mức thiện chí; không suy diễn từ "
                        "nơi từng làm hoặc một lời phủ định riêng lẻ."
                        if refusal_needs_recheck else
                        "Đọc lại transcript từ đầu, chú ý đoạn cuối. Phân biệt ứng viên xác nhận "
                        "sẽ đến nhận việc với một khả năng còn điều kiện hoặc "
                        "lời HR đề xuất. Nếu ứng viên sẵn sàng phỏng vấn nhưng cần "
                        "đổi lịch, chọn HEN_PHONG_VAN với appointment_date=null. "
                        "Chỉ chọn HEN_XA khi chưa rõ thiện chí phỏng vấn."
                    )
                    retry_payload = {
                        **payload,
                        "messages": [
                            *payload["messages"],
                            {
                                "role": "user",
                                "content": (
                                    "Kiểm tra lại kết luận trước khi trả JSON. " + correction +
                                    " Trích đúng lời ỨNG VIÊN vào candidate_evidence; "
                                    "phân tích lại toàn bộ transcript và trả JSON đúng schema."
                                ),
                            },
                        ],
                    }
                    parsed_data = await self._request_analysis(
                        client, retry_payload, trace_callback=trace_callback, attempt=2,
                    )
                    retry_refusal = _needs_refusal_recheck(parsed_data, transcript)
                    retry_success = _needs_success_recheck(parsed_data, transcript)
                    if trace_callback is not None:
                        trace_callback({
                            "event": "guard", "attempt": 2,
                            "refusal_needs_recheck": retry_refusal,
                            "success_needs_recheck": retry_success,
                        })
                    if retry_refusal:
                        fell_back_to_follow_up = True
                        logger.warning("Không xác minh được lời từ chối; giữ ứng viên trong luồng follow-up để nghe lại.")
                        if trace_callback is not None:
                            trace_callback({
                                "event": "fallback", "attempt": 2,
                                "from_reason_code": ReasonCode.TU_CHOI_LUON.value,
                                "reason_code": ReasonCode.TRAO_DOI_THEM.value,
                                "requires_review": True,
                                "reason": "Không xác minh được lời ứng viên từ chối công việc hoặc ngừng liên hệ.",
                            })
                        parsed_data = {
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
                    elif retry_success:
                        raise ClassificationNeedsReview(
                            "Không đủ bằng chứng để chốt DI_LAM; cần người nghe kiểm tra audio."
                        )

            # Chỉ suy ra hành động sau khi phân loại vượt qua kiểm tra từ chối.
            raw_reason_code = parsed_data["reason_code"]
            reason_code = ReasonCode(_LEGACY_REASON_CODE_ALIASES.get(raw_reason_code, raw_reason_code))
            if raw_reason_code != reason_code.value and trace_callback is not None:
                trace_callback({
                    "event": "reason_code_normalized",
                    "from_reason_code": raw_reason_code,
                    "reason_code": reason_code.value,
                })
            if reason_code == ReasonCode.KNM_DAP_MAY and (
                audio_duration_seconds is None or audio_duration_seconds >= 15
            ):
                raise ClassificationNeedsReview(
                    "KNM_DAP_MAY chỉ dùng khi audio dưới 15 giây và ứng viên chủ động cúp máy."
                )
            status_group = REASON_CODE_GROUP[reason_code]
            call_decision = GROUP_CALL_DECISION[status_group]
            summary_needs_review = parsed_data["summary_needs_review"]
            if summary_needs_review and trace_callback is not None:
                trace_callback({
                    "event": "summary_review",
                    "reason": parsed_data["summary_review_reason"] or "Thiếu dữ kiện cốt lõi để xác minh summary.",
                })
            result = AnalysisResult(
                summary=parsed_data.get("summary") or "Không có tóm tắt.",
                status_group=status_group,
                reason_code=reason_code,
                call_decision=call_decision,
                appointment_date=_appointment_date(parsed_data, reason_code),
                follow_up_days=_follow_up_days(parsed_data, reason_code),
            )
            if trace_callback is not None:
                trace_callback({
                    "event": "final", "outcome": "accepted",
                    "reason_code": result.reason_code.value,
                    "status_group": result.status_group,
                    "call_decision": result.call_decision.value,
                    "requires_review": fell_back_to_follow_up or summary_needs_review,
                })
            return result

        except httpx.RequestError as e:
            error = _ollama_request_error(e)
            if trace_callback is not None:
                trace_callback({"event": "final", "outcome": "error", "error": str(error)})
            raise error from e
        except LLMProcessingError as e:
            if trace_callback is not None:
                trace_callback({"event": "final", "outcome": "review_or_error", "error": str(e)})
            raise
        except Exception as e:
            import traceback
            logger.error(f"Xử lý LLM thất bại cho đối tượng {contact_name}: {e}")
            logger.error(f"Chi tiết lỗi:\n{traceback.format_exc()}")
            raise LLMProcessingError(f"Quá trình phân tích dữ liệu hội thoại gặp sự cố cục bộ: {e}")


# Tạo duy nhất 1 biến instance sẵn sàng để đăng ký tại app.state khi chạy ứng dụng FastAPI
llm_service = LLMService()
