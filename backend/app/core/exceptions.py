"""Compatibility exports for the original error module."""

from typing import TYPE_CHECKING

from app.analysis.errors import AppBaseException as AppBaseException
from app.analysis.errors import AudioDownloadError as AudioDownloadError
from app.analysis.errors import AudioValidationError as AudioValidationError
from app.analysis.errors import LLMProcessingError as LLMProcessingError
from app.analysis.errors import WebhookDeliveryError as WebhookDeliveryError

if TYPE_CHECKING:
    from app.api.errors import register_exception_handlers


__all__ = [
    "AppBaseException",
    "AudioDownloadError",
    "AudioValidationError",
    "LLMProcessingError",
    "WebhookDeliveryError",
    "register_exception_handlers",
]


def __getattr__(name: str):
    if name == "register_exception_handlers":
        from app.api.errors import register_exception_handlers

        return register_exception_handlers
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
