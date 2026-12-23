"""Schema and tolerant JSON extraction shared by the inference adapters."""

import json
import logging
import re

from app.classification.codes import ReasonCode

logger = logging.getLogger(__name__)
ANALYSIS_OUTPUT_SCHEMA = {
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


def parse_model_json(text: str) -> dict:
    """
    Hàm bóc tách phần JSON thuần từ dữ liệu thô sinh ra bởi LLM.
    Xử lý được các trường hợp:
    - JSON thuần
    - JSON bọc trong ```json ... ```
    - JSON lẫn lộn với 'thinking' block hoặc text thừa trước/sau
    """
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
