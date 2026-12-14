"""Application configuration loaded strictly from environment variables."""

from __future__ import annotations

import logging
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

logger = logging.getLogger(__name__)

# Load .env from project root if present
BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent.parent
load_dotenv(PROJECT_ROOT / ".env")
load_dotenv(BACKEND_DIR / ".env")


class Settings:
    """Validated runtime settings sourced from environment variables."""

    def __init__(self) -> None:
        self.app_env: str = os.getenv("APP_ENV", "development").strip().lower()
        self.host: str = os.getenv("HOST", "127.0.0.1").strip()
        self.port: int = int(os.getenv("PORT", "8000"))

        raw_origins = os.getenv(
            "ALLOWED_ORIGINS",
            "http://127.0.0.1:8000,http://localhost:8000",
        )
        self.allowed_origins: list[str] = [
            origin.strip() for origin in raw_origins.split(",") if origin.strip()
        ]

        # JWT settings — generate an ephemeral secret in dev if missing so no secret is hardcoded
        env_secret = os.getenv("JWT_SECRET_KEY", "").strip()
        placeholder_values = {
            "",
            "replace-with-a-strong-random-secret-key-at-least-32-chars",
        }
        if env_secret in placeholder_values:
            if self.app_env == "production":
                raise RuntimeError(
                    "JWT_SECRET_KEY must be set to a strong random value in production."
                )
            self.jwt_secret_key: str = secrets.token_urlsafe(48)
            logger.warning(
                "JWT_SECRET_KEY is not configured; using an ephemeral session key for development. "
                "Set JWT_SECRET_KEY in .env to keep tokens valid across restarts."
            )
        else:
            self.jwt_secret_key = env_secret

        self.jwt_algorithm: str = os.getenv("JWT_ALGORITHM", "HS256").strip()
        self.jwt_expire_minutes: int = max(5, int(os.getenv("JWT_EXPIRE_MINUTES", "1440")))

        # MongoDB settings
        self.mongodb_uri: str = os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017").strip()
        self.mongodb_db_name: str = os.getenv("MONGODB_DB_NAME", "ai_meeting_summarizer").strip()

        # Upload settings
        upload_dir_env = os.getenv("UPLOAD_DIR", "uploads").strip()
        upload_path = Path(upload_dir_env)
        if not upload_path.is_absolute():
            upload_path = BACKEND_DIR / upload_path
        self.upload_dir: Path = upload_path.resolve()
        self.upload_dir.mkdir(parents=True, exist_ok=True)

        self.max_file_size_mb: int = max(1, int(os.getenv("MAX_FILE_SIZE_MB", "25")))
        self.max_file_size_bytes: int = self.max_file_size_mb * 1024 * 1024
        self.max_source_chars: int = max(2000, int(os.getenv("MAX_SOURCE_CHARS", "60000")))

        # AI provider settings
        self.ai_provider: str = os.getenv("AI_PROVIDER", "gemini").strip().lower()
        self.gemini_api_key: str = self._clean_key(os.getenv("GEMINI_API_KEY", ""))
        self.gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()

        self.openai_api_key: str = self._clean_key(os.getenv("OPENAI_API_KEY", ""))
        self.openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()
        self.openai_transcribe_model: str = os.getenv(
            "OPENAI_TRANSCRIBE_MODEL", "whisper-1"
        ).strip()

        self.ai_timeout_seconds: float = max(10.0, float(os.getenv("AI_TIMEOUT_SECONDS", "90")))

        self.frontend_dir: Path = (PROJECT_ROOT / "src" / "frontend").resolve()

    @staticmethod
    def _clean_key(value: str) -> str:
        """Return empty string when an env value is an unset placeholder."""
        cleaned = value.strip()
        if cleaned in {
            "",
            "your-gemini-api-key-here",
            "your-openai-api-key-here",
        }:
            return ""
        return cleaned

    def active_ai_configured(self) -> bool:
        """Return True when the active AI provider has a non-empty API key."""
        if self.ai_provider == "gemini":
            return bool(self.gemini_api_key)
        if self.ai_provider == "openai":
            return bool(self.openai_api_key)
        return False

    def active_ai_model(self) -> str:
        if self.ai_provider == "gemini":
            return self.gemini_model
        if self.ai_provider == "openai":
            return self.openai_model
        return "unconfigured"

    def audio_transcription_configured(self) -> bool:
        """Return True when a real audio transcription API key is available."""
        return bool(self.openai_api_key or self.gemini_api_key)


settings = Settings()
