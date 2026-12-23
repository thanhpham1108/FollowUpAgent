"""Settings used by the v1 runtime and optional inference adapters."""

from typing import List, Union

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # App chung
    APP_ENV: str = "development"
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8000
    SECRET_KEY: str = "change-me"
    LOG_LEVEL: str = "INFO"

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://thanhpnc:password@localhost:5432/followup_agent"

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"

    # Audio & Thư mục tạm
    AUDIO_DOWNLOAD_DIR: str = "./data"
    MAX_AUDIO_SIZE_MB: int = 500
    # Có thể để List[str] hoặc str. Nếu dùng .env thì str tiện phân tách bằng dấu phẩy
    ALLOWED_AUDIO_EXTENSIONS: Union[str, List[str]] = "mp3,wav,m4a,ogg"

    # CRM Webhooks & Retry
    WEBHOOK_URL: str = ""
    CRM_WEBHOOK_URL: str = ""
    CRM_SALES_WEBHOOK_URL: str = ""
    WEBHOOK_MAX_RETRIES: int = 3
    WEBHOOK_RETRY_BACKOFF: float = 1.0

    # AI Models
    OLLAMA_API_BASE_URL: str = "http://localhost:11434/v1"
    OLLAMA_MODEL_NAME: str = "qwen2.5:7b-instruct"
    PHOWHISPER_MODEL: str = "vinai/PhoWhisper-large"
    WHISPER_DEVICE: str = "auto"  # "auto", "cpu", hoặc "cuda:0"

    # Zalo
    ZALO_OA_ACCESS_TOKEN: str = ""
    ZALO_OA_ID: str = ""

    # Follow-up schedule
    FOLLOWUP_SCHEDULE_DAYS: str = "1,3,7"

    @property
    def followup_days(self) -> List[int]:
        return [int(d.strip()) for d in self.FOLLOWUP_SCHEDULE_DAYS.split(",")]

    @property
    def allowed_extensions_list(self) -> List[str]:
        if isinstance(self.ALLOWED_AUDIO_EXTENSIONS, list):
            return self.ALLOWED_AUDIO_EXTENSIONS
        return [ext.strip().lower() for ext in self.ALLOWED_AUDIO_EXTENSIONS.split(",")]

    model_config = {"env_file": ".env", "extra": "ignore"}


def load_settings() -> Settings:
    """Load settings using the existing environment and dotenv precedence."""
    return Settings()


settings = load_settings()
