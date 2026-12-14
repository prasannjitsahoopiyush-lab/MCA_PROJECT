"""File upload validation: extension allowlist, magic bytes, size cap, and safe storage."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException, UploadFile, status

try:
    from ..config import settings
except ImportError:
    from config import settings

DOCUMENT_EXTENSIONS = {".pdf", ".docx", ".txt"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".webm", ".ogg"}
ALLOWED_EXTENSIONS = DOCUMENT_EXTENSIONS | AUDIO_EXTENSIONS

DEFAULT_MIME_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".webm": "audio/webm",
    ".ogg": "audio/ogg",
}

CHUNK_SIZE = 1024 * 1024  # 1 MiB


@dataclass
class ValidatedUpload:
    original_filename: str
    stored_filename: str
    file_path: Path
    extension: str
    mime_type: str
    file_size: int
    is_audio: bool


def sanitize_filename(filename: str) -> str:
    """Strip path components and unsafe characters while keeping a readable filename."""
    base = Path(filename or "upload").name
    cleaned = re.sub(r"[^\w.\- ()]", "_", base).strip()
    if not cleaned:
        cleaned = "upload"
    return cleaned[:200]


def _check_magic_bytes(extension: str, header: bytes) -> None:
    """Validate basic file signatures to reject disguised binaries."""
    if not header:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )

    if extension == ".pdf":
        if not header.startswith(b"%PDF-"):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="File content does not match a valid PDF document.",
            )
    elif extension == ".docx":
        # DOCX files are ZIP archives starting with PK\x03\x04 (or empty/spanned variants)
        if not (header.startswith(b"PK\x03\x04") or header.startswith(b"PK\x05\x06")):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="File content does not match a valid DOCX document.",
            )
    elif extension == ".wav":
        if len(header) < 12 or header[:4] != b"RIFF" or header[8:12] != b"WAVE":
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="File content does not match a valid WAV audio file.",
            )
    elif extension == ".mp3":
        # MP3 starts with ID3 tag or MPEG frame sync (0xFF 0xFB / 0xF3 / 0xF2 / 0xE0+)
        is_id3 = header.startswith(b"ID3")
        is_sync = len(header) >= 2 and header[0] == 0xFF and (header[1] & 0xE0) == 0xE0
        if not (is_id3 or is_sync):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="File content does not match a valid MP3 audio file.",
            )
    elif extension == ".m4a":
        # MP4/M4A container contains 'ftyp' at bytes 4..8
        if len(header) < 12 or header[4:8] != b"ftyp":
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="File content does not match a valid M4A audio file.",
            )
    elif extension == ".webm":
        # WebM/Matroska uses EBML header starting with 0x1A 0x45 0xDF 0xA3
        if len(header) < 4 or header[:4] != b"\x1a\x45\xdf\xa3":
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="File content does not match a valid WebM audio file.",
            )
    elif extension == ".ogg":
        if len(header) < 4 or header[:4] != b"OggS":
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="File content does not match a valid OGG audio file.",
            )
    elif extension == ".txt":
        # Reject files containing null bytes (likely binary)
        if b"\x00" in header:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Text file appears to contain binary data.",
            )


def safe_resolve_upload_path(stored_filename: str) -> Path:
    """Resolve a stored filename strictly inside UPLOAD_DIR to prevent path traversal."""
    candidate = (settings.upload_dir / Path(stored_filename).name).resolve()
    if settings.upload_dir not in candidate.parents:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file path reference.",
        )
    return candidate


async def validate_and_save_upload(upload: UploadFile) -> ValidatedUpload:
    """Validate an UploadFile and stream it safely to disk inside UPLOAD_DIR."""
    if not upload.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Filename is required.",
        )

    original_name = sanitize_filename(upload.filename)
    extension = Path(original_name).suffix.lower()

    if extension not in ALLOWED_EXTENSIONS:
        allowed_list = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported file format '{extension or 'none'}'. Allowed: {allowed_list}.",
        )

    stored_filename = f"{uuid.uuid4().hex}{extension}"
    destination = safe_resolve_upload_path(stored_filename)

    total_bytes = 0
    header = b""

    try:
        with destination.open("wb") as out_file:
            while True:
                chunk = await upload.read(CHUNK_SIZE)
                if not chunk:
                    break
                if not header:
                    header = chunk[:64]
                    _check_magic_bytes(extension, header)
                total_bytes += len(chunk)
                if total_bytes > settings.max_file_size_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail=f"File exceeds maximum allowed size of {settings.max_file_size_mb} MB.",
                    )
                out_file.write(chunk)
    except HTTPException:
        if destination.exists():
            destination.unlink(missing_ok=True)
        raise
    except OSError as exc:
        if destination.exists():
            destination.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save uploaded file on server.",
        ) from exc

    if total_bytes == 0:
        destination.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )

    mime_type = DEFAULT_MIME_TYPES.get(extension, upload.content_type or "application/octet-stream")
    return ValidatedUpload(
        original_filename=original_name,
        stored_filename=stored_filename,
        file_path=destination,
        extension=extension,
        mime_type=mime_type,
        file_size=total_bytes,
        is_audio=extension in AUDIO_EXTENSIONS,
    )
