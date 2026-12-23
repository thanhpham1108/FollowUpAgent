"""Original ORM import path. Both paths expose the same mapper registry."""

from app.persistence.tables import (
    AuditLog,
    Base,
    CallRecord,
    CallStatus,
    ContextType,
    FollowUpStatus,
    FollowUpTask,
)

__all__ = ["AuditLog", "Base", "CallRecord", "CallStatus", "ContextType", "FollowUpStatus", "FollowUpTask"]
