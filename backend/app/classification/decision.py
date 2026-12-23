"""Resolve candidate decision fields and normalize model output values."""

from datetime import date

from app.analysis.errors import LLMProcessingError
from app.classification.codes import GROUP_CALL_DECISION, REASON_CODE_GROUP, CallDecision, ReasonCode

DEFAULT_FOLLOW_UP_DAYS = 7

# Older Ollama JSON modes can still emit a removed code; never expose it to CRM.
LEGACY_REASON_CODE_ALIASES = {
    "SUY_NGHI_THEM": ReasonCode.TRAO_DOI_THEM.value,
    "CHO_GIAY_TO": ReasonCode.TRAO_DOI_THEM.value,
}


def derive_group_and_decision(reason_code: ReasonCode) -> tuple[int, CallDecision]:
    group = REASON_CODE_GROUP[reason_code]
    return group, CallDecision(GROUP_CALL_DECISION[group])


def normalize_model_reason_code(raw_reason_code: str) -> ReasonCode:
    return ReasonCode(LEGACY_REASON_CODE_ALIASES.get(raw_reason_code, raw_reason_code))


def parse_interview_date(parsed: dict, reason_code: ReasonCode) -> str | None:
    if reason_code != ReasonCode.HEN_PHONG_VAN:
        return None
    value = parsed.get("appointment_date")
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError as exc:
        raise LLMProcessingError(f"appointment_date không hợp lệ: {value!r}") from exc


def resolve_follow_up_days(parsed: dict, reason_code: ReasonCode) -> int | None:
    if reason_code != ReasonCode.HEN_XA:
        return None
    value = parsed.get("follow_up_days")
    if value is None:
        return DEFAULT_FOLLOW_UP_DAYS
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 365:
        raise LLMProcessingError(f"follow_up_days không hợp lệ: {value!r}")
    return value
