"""Calculate v1 follow-up reminders without persistence or an implicit clock."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from app.classification.decision import DEFAULT_FOLLOW_UP_DAYS

VIETNAM_TIME = timezone(timedelta(hours=7))


@dataclass(frozen=True, slots=True)
class FollowUpPlan:
    scheduled_at: datetime | None
    day_offset: int | None
    action_description: str


def calculate_follow_up_schedule(
    *,
    status_group: int,
    reason_code: str,
    appointment_date: str | None,
    follow_up_days: int | None,
    now: datetime,
) -> FollowUpPlan:
    """Apply the v1 rules with a timezone-naive UTC evaluation time."""
    scheduled_at = None

    if status_group == 1:
        # Nhóm 1: Đóng hồ sơ / Bỏ qua (TU_CHOI_LUON, KNM_DAP_MAY, SAI_SO_NHAM_SO) -> KHÔNG GỌI LẠI
        scheduled_at = None
        action_desc = f"Gán Rule Nhóm 1 ({reason_code}): Đóng hồ sơ, KHÔNG LÊN LỊCH GỌI LẠI"

    elif status_group == 2:
        # Nhóm 2: Gián đoạn / Cần gọi lại (KHACH_BAN, CUOC_GOI_RONG, LOI_AM_THANH)
        if reason_code == "KHACH_BAN":
            scheduled_at = now + timedelta(hours=2)
            action_desc = f"Gán Rule Nhóm 2 ({reason_code}): Khách bận, nhắc HR gọi lại sau 2 giờ"
        else:
            scheduled_at = now + timedelta(minutes=15)
            action_desc = f"Gán Rule Nhóm 2 ({reason_code}): Gián đoạn kết nối, nhắc HR gọi lại sau 15 phút"

    elif status_group == 3:
        # HEN_XA follows the agreed interval; other potential candidates get 3 days.
        days = (follow_up_days or DEFAULT_FOLLOW_UP_DAYS) if reason_code == "HEN_XA" else 3
        scheduled_at = now + timedelta(days=days)
        action_desc = f"Gán Rule Nhóm 3 ({reason_code}): HR liên hệ lại sau {days} ngày"

    elif status_group == 4:
        # Nhóm 4: Đã có lịch phỏng vấn (HEN_PHONG_VAN)
        if appointment_date:
            try:
                # Date-only appointment: remind HR at 09:00 Vietnam time the previous day.
                appt_day = date.fromisoformat(appointment_date)
                reminder_local = datetime.combine(
                    appt_day - timedelta(days=1), time(9, 0), tzinfo=VIETNAM_TIME
                )
                scheduled_at = reminder_local.astimezone(timezone.utc).replace(tzinfo=None)
                if scheduled_at < now:
                    scheduled_at = now + timedelta(hours=1)
                action_desc = f"Gán Rule Nhóm 4: Nhắc nhở trước ngày hẹn phỏng vấn ({appointment_date})"
            except (ValueError, TypeError, OverflowError):
                scheduled_at = now + timedelta(days=1)
                action_desc = "Gán Rule Nhóm 4: Format ngày không hợp lệ, set mặc định 1 ngày"
        else:
            scheduled_at = now + timedelta(days=1)
            action_desc = "Gán Rule Nhóm 4: Không có ngày hẹn cụ thể, set mặc định 1 ngày"

    elif status_group == 5:
        # Nhóm 5: Đã chốt đi làm (DI_LAM)
        scheduled_at = now + timedelta(days=2)
        action_desc = "Gán Rule Nhóm 5: Đã chốt đi làm, cập nhật theo dõi sau 2 ngày"

    else:
        scheduled_at = now + timedelta(days=1)
        action_desc = f"Không xác định được nhóm ({status_group}), set mặc định 1 ngày"

    day_offset = (scheduled_at - now).days if scheduled_at is not None else None
    return FollowUpPlan(scheduled_at, day_offset, action_desc)
