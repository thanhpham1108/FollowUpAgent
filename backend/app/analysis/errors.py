"""Application errors with stable identifiers and legacy response status codes."""


class AppBaseException(Exception):
    """Lớp cơ sở cho mọi exception nghiệp vụ, mang theo status_code & error_code chuẩn hóa."""

    status_code: int = 500
    error_code: str = "INTERNAL_ERROR"

    def __init__(self, message: str | None = None):
        self.message = message or self.__class__.__doc__ or "Đã có lỗi xảy ra."
        super().__init__(self.message)


class AudioDownloadError(AppBaseException):
    """Lỗi tải audio từ CRM (network, HTTP status lỗi, timeout...)."""

    status_code = 502
    error_code = "AUDIO_DOWNLOAD_ERROR"


class AudioValidationError(AppBaseException):
    """Audio sai định dạng hoặc vượt quá kích thước cho phép."""

    status_code = 422
    error_code = "AUDIO_VALIDATION_ERROR"


class LLMProcessingError(AppBaseException):
    """LLM (model GGUF cục bộ) xử lý thất bại hoặc chưa sẵn sàng."""

    status_code = 500
    error_code = "LLM_PROCESSING_ERROR"
    trace_outcome = "review_or_error"


class ClassificationNeedsReview(LLMProcessingError):
    """Không đủ bằng chứng để tự động chốt reason code."""


class WebhookDeliveryError(AppBaseException):
    """Gửi webhook về CRM thất bại sau khi hết số lần retry."""

    status_code = 502
    error_code = "WEBHOOK_DELIVERY_ERROR"
