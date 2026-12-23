"""Values crossing the transcription, classification and persistence boundaries."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field, model_validator

from app.classification.codes import CallDecision, ReasonCode
from app.classification.decision import DEFAULT_FOLLOW_UP_DAYS, derive_group_and_decision


@dataclass(frozen=True)
class AnalyzeRecording:
    task_id: str
    ssn: str
    candidate_name: str
    audio_url: str


@dataclass(frozen=True)
class TaskSnapshot:
    task_id: str
    status: str
    contact_name: str | None
    summary: str | None
    intent: str | None
    error_message: str | None
    created_at: datetime | None


@dataclass(frozen=True)
class RawTranscript:
    text: str
    duration_seconds: float | None
    segments: list
    language: str = "vi"


@dataclass(frozen=True)
class Transcript:
    text: str
    duration_seconds: float | None
    segments: list
    language: str = "vi"

    def as_metadata(self) -> dict:
        return {
            "text": self.text,
            "language": self.language,
            "segments": self.segments,
            "duration_seconds": self.duration_seconds,
        }


@dataclass(frozen=True)
class ModelResponse:
    content: str
    finish_reason: str | None = None
    has_reasoning: bool = False
    usage: Mapping[str, int] = field(default_factory=dict)


class AnalysisResult(BaseModel):
    """Chi tiết kết quả xử lý từ mô hình AI (STT & LLM)"""

    summary: str = Field(..., description="Tóm tắt cuộc gọi/phỏng vấn")
    status_group: int = Field(..., description="Thuộc nhóm trạng thái nào (1 đến 5)")
    reason_code: ReasonCode = Field(..., description="Mã lý do phải thuộc danh sách nghiệp vụ đã định nghĩa")
    call_decision: CallDecision = Field(
        CallDecision.NO_CALL, description="Hành động được suy ra từ reason_code"
    )
    appointment_date: Optional[str] = Field(None, description="Ngày phỏng vấn YYYY-MM-DD, chỉ cho Nhóm 4")
    follow_up_days: Optional[int] = Field(None, description="Số ngày chờ khi ứng viên hẹn liên hệ xa")

    @model_validator(mode="after")
    def derive_group_and_decision(self):
        self.status_group, self.call_decision = derive_group_and_decision(self.reason_code)
        if self.reason_code != ReasonCode.HEN_PHONG_VAN:
            self.appointment_date = None
        elif self.appointment_date:
            date.fromisoformat(self.appointment_date)
        if self.reason_code != ReasonCode.HEN_XA:
            self.follow_up_days = None
        elif self.follow_up_days is None:
            self.follow_up_days = DEFAULT_FOLLOW_UP_DAYS
        return self
