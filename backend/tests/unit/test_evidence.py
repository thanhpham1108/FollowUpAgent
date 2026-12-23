from app.classification.evidence import requires_refusal_recheck, requires_start_recheck


def test_refusal_requires_candidate_evidence_not_hr_negation():
    transcript = "[00:01] HR: Nếu anh không đi xe máy được thì đi xe bus.\n[00:05] Ứng viên: Mai anh ra."
    proposed = {
        "reason_code": "TU_CHOI_LUON",
        "summary": "Ứng viên đồng ý đến nhà máy.",
        "candidate_evidence": "không đi xe máy",
        "refusal_basis": "explicit_job_refusal",
    }
    assert requires_refusal_recheck(proposed, transcript)
    real = {
        "reason_code": "TU_CHOI_LUON",
        "summary": "Ứng viên không có nhu cầu nhận công việc.",
        "candidate_evidence": "Anh không có nhu cầu",
        "refusal_basis": "explicit_job_refusal",
    }
    assert not requires_refusal_recheck(real, "[00:01] Ứng viên: Anh không có nhu cầu.")
    assert requires_refusal_recheck(
        real,
        "[00:01] Ứng viên: Anh không có nhu cầu. [00:15] Ứng viên: Mai anh ra nhà máy để đi làm.",
    )

    employed_only = {
        "reason_code": "TU_CHOI_LUON",
        "summary": "Ứng viên đang đi làm nơi khác, nghe tư vấn rồi kết thúc cuộc gọi.",
        "candidate_evidence": "Anh đang đi làm rồi",
        "refusal_basis": "explicit_job_refusal",
    }
    assert requires_refusal_recheck(employed_only, "Ứng viên: Anh đang đi làm rồi")
    stop_contact = {
        "reason_code": "TU_CHOI_LUON",
        "summary": "Ứng viên yêu cầu không liên hệ nữa.",
        "candidate_evidence": "Đừng gọi cho anh nữa",
        "refusal_basis": "stop_contact",
    }
    assert not requires_refusal_recheck(stop_contact, "Ứng viên: Đừng gọi cho anh nữa")


def test_declining_monday_interview_is_not_job_refusal_or_confirmed_start():
    transcript = (
        "HR: Thứ Hai anh có rảnh đi phỏng vấn không? "
        "Ứng viên: Anh không đi làm thứ Hai được vì việc gia đình, không kịp xe. "
        "Có thể anh đi trước ngày 15. "
        "HR: Ngày 13 hoặc 14 em gọi lại nhé. Ứng viên: Ok em."
    )
    wrong_refusal = {
        "reason_code": "TU_CHOI_LUON",
        "summary": "Ứng viên không đi thứ Hai vì việc gia đình, hẹn gọi lại ngày 13/14.",
        "candidate_evidence": "Anh không đi làm thứ Hai được vì việc gia đình",
        "refusal_basis": "explicit_job_refusal",
    }
    assert requires_refusal_recheck(wrong_refusal, transcript)

    premature_success = {
        "reason_code": "DI_LAM",
        "summary": "Ứng viên có thể đi trước ngày 15, HR sẽ liên hệ lại ngày 13/14.",
        "candidate_evidence": "Có thể anh đi trước ngày 15",
    }
    assert requires_start_recheck(premature_success, transcript)

    confirmed_success = {
        "reason_code": "DI_LAM",
        "summary": "Ứng viên xác nhận sẽ đến nhà máy làm việc vào ngày mai.",
        "candidate_evidence": "Mai anh ra nhà máy đi làm",
    }
    assert not requires_start_recheck(confirmed_success, "Ứng viên: Mai anh ra nhà máy đi làm")
    confirmed_success["summary"] += " HR sẽ liên hệ lại qua Zalo để hướng dẫn đường đi."
    assert not requires_start_recheck(confirmed_success, "Ứng viên: Mai anh ra nhà máy đi làm")


def test_gipformer_hr_instructions_do_not_confirm_start():
    evidence = "Thì em chuẩn bị đủ giúp cho chị nhé để khi nào mà em đi làm thì em có hồ sơ."
    assert requires_start_recheck(
        {"reason_code": "DI_LAM", "candidate_evidence": evidence, "summary": "Ứng viên chuẩn bị giấy tờ."},
        f"[220–240s] Kênh 1: À vâng.\n[220–240s] Kênh 2: {evidence}",
    )
