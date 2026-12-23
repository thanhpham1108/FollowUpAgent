from app.analysis.contracts import AnalysisResult
from app.classification.codes import REASON_CODE_GROUP, ReasonCode
from app.classification.decision import parse_interview_date, resolve_follow_up_days


def test_canonical_codes_and_output_invariants():
    assert "CHUA_CHOT_NGAY" not in ReasonCode.__members__
    assert "DANG_DI_LAM" not in ReasonCode.__members__
    assert REASON_CODE_GROUP[ReasonCode.TRAO_DOI_THEM] == 3
    result = AnalysisResult(
        summary="Ứng viên đang đi làm nơi khác nhưng hỏi về công việc.",
        status_group=1,
        reason_code=ReasonCode.TRAO_DOI_THEM,
        appointment_date="2026-11-09",
        follow_up_days=14,
    )
    assert result.status_group == 3
    assert result.call_decision.value == "FOLLOW_UP"
    assert result.appointment_date is None
    assert result.follow_up_days is None
    assert "recommended_message" not in result.model_dump()


def test_date_only_and_hen_xa_fallback():
    assert (
        parse_interview_date({"appointment_date": "2026-11-09T09:00:00"}, ReasonCode.HEN_PHONG_VAN)
        == "2026-11-09"
    )
    assert parse_interview_date({"appointment_date": "2026-11-09"}, ReasonCode.DI_LAM) is None
    assert resolve_follow_up_days({"follow_up_days": None}, ReasonCode.HEN_XA) == 7
    assert resolve_follow_up_days({"follow_up_days": 14}, ReasonCode.HEN_XA) == 14
