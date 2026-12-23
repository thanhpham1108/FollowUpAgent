from datetime import datetime, timedelta

import pytest

from app.followup.schedule import FollowUpPlan, calculate_follow_up_schedule

FIXED_NOW = datetime(2026, 5, 10, 2, 0, 0)


@pytest.mark.parametrize(
    "reason_code",
    [
        "TU_CHOI_LUON",
        "KNM_DAP_MAY",
        "SAI_SO_NHAM_SO",
    ],
)
def test_group_1_closes_without_follow_up(reason_code: str) -> None:
    plan = calculate_follow_up_schedule(
        status_group=1,
        reason_code=reason_code,
        appointment_date=None,
        follow_up_days=None,
        now=FIXED_NOW,
    )

    assert isinstance(plan, FollowUpPlan)
    assert plan.scheduled_at is None
    assert plan.day_offset is None
    assert plan.action_description == f"Gán Rule Nhóm 1 ({reason_code}): Đóng hồ sơ, KHÔNG LÊN LỊCH GỌI LẠI"


def test_group_2_khach_ban_schedules_after_two_hours() -> None:
    plan = calculate_follow_up_schedule(
        status_group=2,
        reason_code="KHACH_BAN",
        appointment_date=None,
        follow_up_days=None,
        now=FIXED_NOW,
    )

    assert plan.scheduled_at == FIXED_NOW + timedelta(hours=2)
    assert plan.day_offset == 0
    assert plan.action_description == "Gán Rule Nhóm 2 (KHACH_BAN): Khách bận, nhắc HR gọi lại sau 2 giờ"


@pytest.mark.parametrize(
    "reason_code",
    [
        "CUOC_GOI_RONG",
        "LOI_AM_THANH",
    ],
)
def test_group_2_connection_issue_schedules_after_fifteen_minutes(
    reason_code: str,
) -> None:
    plan = calculate_follow_up_schedule(
        status_group=2,
        reason_code=reason_code,
        appointment_date=None,
        follow_up_days=None,
        now=FIXED_NOW,
    )

    assert plan.scheduled_at == FIXED_NOW + timedelta(minutes=15)
    assert plan.day_offset == 0
    assert (
        plan.action_description
        == f"Gán Rule Nhóm 2 ({reason_code}): Gián đoạn kết nối, nhắc HR gọi lại sau 15 phút"
    )


def test_group_3_hen_xa_uses_follow_up_days_override() -> None:
    plan = calculate_follow_up_schedule(
        status_group=3,
        reason_code="HEN_XA",
        appointment_date=None,
        follow_up_days=14,
        now=FIXED_NOW,
    )

    assert plan.scheduled_at == FIXED_NOW + timedelta(days=14)
    assert plan.day_offset == 14
    assert plan.action_description == "Gán Rule Nhóm 3 (HEN_XA): HR liên hệ lại sau 14 ngày"


@pytest.mark.parametrize("follow_up_days", [None, 0])
def test_group_3_hen_xa_falls_back_to_seven_days_on_missing_or_zero(
    follow_up_days: int | None,
) -> None:
    plan = calculate_follow_up_schedule(
        status_group=3,
        reason_code="HEN_XA",
        appointment_date=None,
        follow_up_days=follow_up_days,
        now=FIXED_NOW,
    )

    assert plan.scheduled_at == FIXED_NOW + timedelta(days=7)
    assert plan.day_offset == 7
    assert plan.action_description == "Gán Rule Nhóm 3 (HEN_XA): HR liên hệ lại sau 7 ngày"


def test_group_3_non_hen_xa_uses_three_days() -> None:
    plan = calculate_follow_up_schedule(
        status_group=3,
        reason_code="TRAO_DOI_THEM",
        appointment_date=None,
        follow_up_days=14,
        now=FIXED_NOW,
    )

    assert plan.scheduled_at == FIXED_NOW + timedelta(days=3)
    assert plan.day_offset == 3
    assert plan.action_description == "Gán Rule Nhóm 3 (TRAO_DOI_THEM): HR liên hệ lại sau 3 ngày"


def test_group_4_hen_phong_van_schedules_previous_day_09_vietnam_time() -> None:
    # 2026-05-15 -> previous day 2026-05-14 09:00+07:00 == 2026-05-14 02:00 UTC (naive)
    plan = calculate_follow_up_schedule(
        status_group=4,
        reason_code="HEN_PHONG_VAN",
        appointment_date="2026-05-15",
        follow_up_days=None,
        now=FIXED_NOW,
    )

    expected = datetime(2026, 5, 14, 2, 0, 0)
    assert plan.scheduled_at == expected
    assert plan.day_offset == (expected - FIXED_NOW).days
    assert plan.action_description == "Gán Rule Nhóm 4: Nhắc nhở trước ngày hẹn phỏng vấn (2026-05-15)"


def test_group_4_hen_phong_van_equal_to_now_is_preserved() -> None:
    # 2026-05-11 -> previous day 2026-05-10 09:00+07:00 == FIXED_NOW (2026-05-10 02:00 UTC)
    plan = calculate_follow_up_schedule(
        status_group=4,
        reason_code="HEN_PHONG_VAN",
        appointment_date="2026-05-11",
        follow_up_days=None,
        now=FIXED_NOW,
    )

    assert plan.scheduled_at == FIXED_NOW
    assert plan.day_offset == 0
    assert plan.action_description == "Gán Rule Nhóm 4: Nhắc nhở trước ngày hẹn phỏng vấn (2026-05-11)"


def test_group_4_hen_phong_van_past_reminder_shifts_to_one_hour_later() -> None:
    # 2026-05-10 -> previous day 2026-05-09 09:00+07:00 == 2026-05-09 02:00 UTC < FIXED_NOW
    plan = calculate_follow_up_schedule(
        status_group=4,
        reason_code="HEN_PHONG_VAN",
        appointment_date="2026-05-10",
        follow_up_days=None,
        now=FIXED_NOW,
    )

    assert plan.scheduled_at == FIXED_NOW + timedelta(hours=1)
    assert plan.day_offset == 0
    assert plan.action_description == "Gán Rule Nhóm 4: Nhắc nhở trước ngày hẹn phỏng vấn (2026-05-10)"


@pytest.mark.parametrize("bad_date", ["not-a-date", "2026-13-45"])
def test_group_4_hen_phong_van_malformed_date_defaults_to_one_day(
    bad_date: str,
) -> None:
    plan = calculate_follow_up_schedule(
        status_group=4,
        reason_code="HEN_PHONG_VAN",
        appointment_date=bad_date,
        follow_up_days=None,
        now=FIXED_NOW,
    )

    assert plan.scheduled_at == FIXED_NOW + timedelta(days=1)
    assert plan.day_offset == 1
    assert plan.action_description == "Gán Rule Nhóm 4: Format ngày không hợp lệ, set mặc định 1 ngày"


@pytest.mark.parametrize("missing_date", [None, ""])
def test_group_4_hen_phong_van_missing_date_defaults_to_one_day(
    missing_date: str | None,
) -> None:
    plan = calculate_follow_up_schedule(
        status_group=4,
        reason_code="HEN_PHONG_VAN",
        appointment_date=missing_date,
        follow_up_days=None,
        now=FIXED_NOW,
    )

    assert plan.scheduled_at == FIXED_NOW + timedelta(days=1)
    assert plan.day_offset == 1
    assert plan.action_description == "Gán Rule Nhóm 4: Không có ngày hẹn cụ thể, set mặc định 1 ngày"


def test_group_5_di_lam_schedules_after_two_days() -> None:
    plan = calculate_follow_up_schedule(
        status_group=5,
        reason_code="DI_LAM",
        appointment_date=None,
        follow_up_days=None,
        now=FIXED_NOW,
    )

    assert plan.scheduled_at == FIXED_NOW + timedelta(days=2)
    assert plan.day_offset == 2
    assert plan.action_description == "Gán Rule Nhóm 5: Đã chốt đi làm, cập nhật theo dõi sau 2 ngày"


def test_unknown_group_defaults_to_one_day() -> None:
    plan = calculate_follow_up_schedule(
        status_group=99,
        reason_code="UNKNOWN",
        appointment_date=None,
        follow_up_days=None,
        now=FIXED_NOW,
    )

    assert plan.scheduled_at == FIXED_NOW + timedelta(days=1)
    assert plan.day_offset == 1
    assert plan.action_description == "Không xác định được nhóm (99), set mặc định 1 ngày"
