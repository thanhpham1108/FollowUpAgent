"""Check transcript evidence for refusal and start decisions."""

import re
import unicodedata

from app.classification.codes import ReasonCode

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


def normalize_evidence_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value or "").casefold().replace("đ", "d")
    letters = "".join(c for c in normalized if not unicodedata.combining(c))
    return re.sub(r"[^\w]+", " ", letters).strip()


def has_matching_quote(quote: str, transcript: str) -> bool:
    quote_text = normalize_evidence_text(quote).strip()
    if not quote_text:
        return False
    lines = transcript.splitlines()
    candidate_lines = [line.split("Ứng viên:", 1)[1] for line in lines if "Ứng viên:" in line]
    if candidate_lines:
        return any(quote_text in normalize_evidence_text(line) for line in candidate_lines)
    gipformer_lines = [
        match[1] for line in lines if (match := re.match(r"^\[.*?\]\s*Kênh \d+:\s*(.*)", line))
    ]
    if gipformer_lines:
        return any(quote_text in normalize_evidence_text(line) for line in gipformer_lines)
    return quote_text in normalize_evidence_text(transcript)


def requires_refusal_recheck(parsed: dict, transcript: str) -> bool:
    if parsed.get("reason_code") != ReasonCode.TU_CHOI_LUON.value:
        return False
    summary = normalize_evidence_text(parsed.get("summary", ""))
    quote = parsed.get("candidate_evidence") or ""
    quote_text = normalize_evidence_text(quote)
    positive_summary = any(
        not re.search(r"\b(?:khong|chua)\s+$", summary[max(0, match.start() - 12) : match.start()])
        for pattern in _POSITIVE_PATTERNS
        for match in re.finditer(pattern, summary)
    )
    if (
        positive_summary
        or any(re.search(pattern, summary) for pattern in _CONTINUATION_PATTERNS)
        or not has_matching_quote(quote, transcript)
    ):
        return True
    source_text = normalize_evidence_text(transcript)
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


def requires_start_recheck(parsed: dict, transcript: str) -> bool:
    """Do not mark a conditional plan or a future callback as a confirmed start."""
    if parsed.get("reason_code") != ReasonCode.DI_LAM.value:
        return False
    quote = parsed.get("candidate_evidence") or ""
    if not has_matching_quote(quote, transcript):
        return True
    evidence = normalize_evidence_text(quote)
    summary = normalize_evidence_text(parsed.get("summary", ""))
    if any(re.search(pattern, evidence) for pattern in _UNCERTAIN_COMMITMENT_PATTERNS):
        return True
    if re.search(r"\bphong van\b", evidence):
        return True
    return not any(re.search(pattern, evidence) for pattern in _START_COMMITMENT_PATTERNS) or bool(
        re.search(
            r"\b(?:chua|khong|con thieu) (?:du giay to|du ho so|co can cuoc|co cccd|giay to bat buoc|ho so bat buoc)\b",
            summary,
        )
    )
