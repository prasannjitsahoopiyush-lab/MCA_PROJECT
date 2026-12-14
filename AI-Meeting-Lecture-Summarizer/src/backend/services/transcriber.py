"""Real audio transcription service using OpenAI Whisper or Google Gemini API.

Never generates fake or placeholder transcripts when credentials are missing or upstream fails.
"""

from __future__ import annotations

import base64
import logging
from pathlib import Path

import httpx
from fastapi import HTTPException, status

try:
    from ..config import settings
except ImportError:
    from config import settings

logger = logging.getLogger(__name__)


async def transcribe_audio(file_path: Path, mime_type: str, original_filename: str) -> str:
    """Transcribe an audio file (MP3/WAV/M4A) using the configured real AI API."""
    # Prefer the configured active provider if its key is set, otherwise fall back to whichever key is configured
    if settings.ai_provider == "openai" and settings.openai_api_key:
        return await _transcribe_with_openai(file_path, mime_type, original_filename)
    if settings.ai_provider == "gemini" and settings.gemini_api_key:
        return await _transcribe_with_gemini(file_path, mime_type)
    if settings.openai_api_key:
        return await _transcribe_with_openai(file_path, mime_type, original_filename)
    if settings.gemini_api_key:
        return await _transcribe_with_gemini(file_path, mime_type)

    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=(
            "Audio transcription is unavailable because no AI API key is configured. "
            "Set GEMINI_API_KEY or OPENAI_API_KEY in the backend .env file."
        ),
    )


async def _transcribe_with_openai(file_path: Path, mime_type: str, original_filename: str) -> str:
    url = "https://api.openai.com/v1/audio/transcriptions"
    headers = {"Authorization": f"Bearer {settings.openai_api_key}"}

    try:
        audio_bytes = file_path.read_bytes()
        async with httpx.AsyncClient(timeout=settings.ai_timeout_seconds) as client:
            response = await client.post(
                url,
                headers=headers,
                data={"model": settings.openai_transcribe_model, "response_format": "text"},
                files={"file": (original_filename, audio_bytes, mime_type)},
            )
    except httpx.TimeoutException as exc:
        logger.error("OpenAI transcription timed out: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Audio transcription request timed out. Please try a shorter recording.",
        ) from exc
    except httpx.RequestError as exc:
        logger.error("OpenAI transcription connection error: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not reach OpenAI transcription service.",
        ) from exc

    if response.status_code == 429:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="AI transcription rate limit exceeded. Please try again later.",
        )
    if response.status_code >= 400:
        logger.error("OpenAI transcription failed (%s): %s", response.status_code, response.text[:300])
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Audio transcription failed upstream (HTTP {response.status_code}).",
        )

    transcript = response.text.strip()
    if not transcript:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Transcription returned empty text. Please verify the audio contains clear speech.",
        )
    return transcript


async def _transcribe_with_gemini(file_path: Path, mime_type: str) -> str:
    # Inline base64 payload limit for Gemini generateContent is ~20MB raw audio
    max_inline_bytes = 18 * 1024 * 1024
    audio_bytes = file_path.read_bytes()
    if len(audio_bytes) > max_inline_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=(
                "Audio file exceeds the 18 MB inline limit for Gemini transcription. "
                "Please upload a shorter clip or configure OPENAI_API_KEY for Whisper."
            ),
        )

    normalized_mime = mime_type.split(";")[0].strip().lower()
    if normalized_mime == "audio/m4a":
        normalized_mime = "audio/mp4"
    elif normalized_mime == "audio/x-wav":
        normalized_mime = "audio/wav"
    elif normalized_mime == "video/webm":
        normalized_mime = "audio/webm"

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.gemini_model}:generateContent"
    )
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": (
                            "Transcribe the spoken words in this audio accurately and cleanly. "
                            "Include speaker labels if multiple speakers are clearly distinguishable. "
                            "Return ONLY the transcript text with no extra commentary."
                        )
                    },
                    {
                        "inline_data": {
                            "mime_type": normalized_mime,
                            "data": base64.b64encode(audio_bytes).decode("ascii"),
                        }
                    },
                ]
            }
        ],
        "generationConfig": {"temperature": 0.1},
    }

    try:
        async with httpx.AsyncClient(timeout=settings.ai_timeout_seconds) as client:
            response = await client.post(
                url,
                headers={"x-goog-api-key": settings.gemini_api_key},
                json=payload,
            )
    except httpx.TimeoutException as exc:
        logger.error("Gemini transcription timed out: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Audio transcription request timed out. Please try a shorter recording.",
        ) from exc
    except httpx.RequestError as exc:
        logger.error("Gemini transcription connection error: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not reach Gemini transcription service.",
        ) from exc

    if response.status_code == 429:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="AI transcription rate limit exceeded. Please try again later.",
        )
    if response.status_code >= 400:
        logger.error("Gemini transcription failed (%s): %s", response.status_code, response.text[:300])
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Audio transcription failed upstream (HTTP {response.status_code}).",
        )

    try:
        data = response.json()
        parts = data["candidates"][0]["content"]["parts"]
        transcript = "\n".join(p.get("text", "") for p in parts).strip()
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        logger.error("Unexpected Gemini transcription payload: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="AI transcription service returned an invalid response.",
        ) from exc

    if not transcript:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Transcription returned empty text. Please verify the audio contains clear speech.",
        )
    return transcript
