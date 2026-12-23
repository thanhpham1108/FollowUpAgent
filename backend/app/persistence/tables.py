"""The three legacy PostgreSQL tables. Explicit nullability preserves the v1 DDL."""

import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.core.clock import utc_now_naive


class Base(DeclarativeBase):
    pass


class CallStatus(str, enum.Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    WEBHOOK_FAILED = "webhook_failed"  # Phân tích xong nhưng gửi Webhook thất bại sau các lần thử


class FollowUpStatus(str, enum.Enum):
    SCHEDULED = "scheduled"
    SENT = "sent"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ContextType(str, enum.Enum):
    SALES = "sales"  # Follow-up khách hàng sau sales call
    HR = "hr"  # Follow-up ứng viên sau phỏng vấn


class CallRecord(Base):
    """
    Lưu thông tin mỗi cuộc gọi được submit để xử lý.
    Dùng chung cho cả Sales call và HR interview.
    """

    __tablename__ = "call_records"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: f"TASK-{uuid.uuid4().hex[:8]}")
    context_type: Mapped[ContextType] = mapped_column(
        Enum(ContextType), nullable=False, default=ContextType.SALES
    )

    # Thông tin contact
    contact_id: Mapped[str | None] = mapped_column(String, nullable=True)  # customer_id hoặc candidate_ssn
    contact_name: Mapped[str] = mapped_column(String, nullable=False)
    contact_phone: Mapped[str | None] = mapped_column(String, nullable=True)
    contact_zalo_id: Mapped[str | None] = mapped_column(String, nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String, nullable=True)

    # Audio
    audio_url: Mapped[str] = mapped_column(String, nullable=False)

    # Kết quả STT & LLM
    transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    intent: Mapped[str | None] = mapped_column(String, nullable=True)  # detected intent
    sentiment: Mapped[str | None] = mapped_column(String, nullable=True)  # positive / neutral / negative
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    recommended_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Trạng thái xử lý
    status: Mapped[CallStatus | None] = mapped_column(Enum(CallStatus), default=CallStatus.PENDING)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Timestamps
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=utc_now_naive)
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, default=utc_now_naive, onupdate=utc_now_naive
    )

    # Quan hệ
    followup_tasks: Mapped[list["FollowUpTask"]] = relationship(
        "FollowUpTask", back_populates="call_record", cascade="all, delete-orphan"
    )
    audit_logs: Mapped[list["AuditLog"]] = relationship(
        "AuditLog", back_populates="call_record", cascade="all, delete-orphan"
    )


class FollowUpTask(Base):
    """
    Lịch follow-up do rule của cuộc gọi đề xuất.
    """

    __tablename__ = "followup_tasks"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: f"FU-{uuid.uuid4().hex[:8]}")
    call_record_id: Mapped[str] = mapped_column(String, ForeignKey("call_records.id"), nullable=False)

    # Schedule
    day_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    # Channel: zalo | facebook | email
    channel: Mapped[str] = mapped_column(String, nullable=False, default="zalo")

    # Nội dung
    message_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    action_suggestion: Mapped[str | None] = mapped_column(Text, nullable=True)  # gợi ý hành động cho Sales

    # Trạng thái
    status: Mapped[FollowUpStatus | None] = mapped_column(
        Enum(FollowUpStatus), default=FollowUpStatus.SCHEDULED
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    delivery_status: Mapped[str | None] = mapped_column(String, nullable=True)  # raw response từ channel
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Config: Sales có thể bật/tắt từng task
    is_enabled: Mapped[bool | None] = mapped_column(Boolean, default=True)

    # Timestamps
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=utc_now_naive)
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, default=utc_now_naive, onupdate=utc_now_naive
    )

    # Quan hệ
    call_record: Mapped[CallRecord] = relationship("CallRecord", back_populates="followup_tasks")


class AuditLog(Base):
    """
    Lưu lịch sử đánh giá và quyết định của hệ thống AI/Rule Engine.
    """

    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: f"AUDIT-{uuid.uuid4().hex[:8]}")
    call_record_id: Mapped[str] = mapped_column(String, ForeignKey("call_records.id"), nullable=False)

    action: Mapped[str] = mapped_column(String, nullable=False)  # Ví dụ: "LLM_ANALYSIS", "RULE_EVALUATION"
    decision: Mapped[str] = mapped_column(Text, nullable=False)  # Tóm tắt quyết định
    details: Mapped[str | None] = mapped_column(Text, nullable=True)  # Raw JSON data or prompt

    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=utc_now_naive)

    # Quan hệ
    call_record: Mapped[CallRecord] = relationship("CallRecord", back_populates="audit_logs")
