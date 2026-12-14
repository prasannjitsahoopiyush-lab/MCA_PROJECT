"""Health and configuration status endpoint (exposes zero secrets)."""

from __future__ import annotations

from fastapi import APIRouter

try:
    from ..config import settings
    from ..database import db_manager
except ImportError:
    from config import settings
    from database import db_manager

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
async def health_check() -> dict[str, object]:
    db_ok = await db_manager.ping()
    ai_ok = settings.active_ai_configured()
    audio_ok = settings.audio_transcription_configured()

    return {
        "status": "ok" if db_ok else "degraded",
        "database": "connected" if db_ok else "unreachable",
        "ai_provider": settings.ai_provider,
        "ai_model": settings.active_ai_model(),
        "ai_configured": ai_ok,
        "audio_transcription_configured": audio_ok,
        "max_file_size_mb": settings.max_file_size_mb,
        "supported_formats": [".pdf", ".docx", ".txt", ".mp3", ".wav", ".m4a", ".webm", ".ogg"],
    }
