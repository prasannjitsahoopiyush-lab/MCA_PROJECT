"""File upload, extraction/transcription, listing, and deletion routes."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from bson import ObjectId
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pymongo import DESCENDING
from pymongo.asynchronous.database import AsyncDatabase

try:
    from ..auth import get_current_user, rate_limiter
    from ..database import get_database
    from ..models import UploadedFileDetailResponse, UploadedFileResponse
    from ..services.extractor import extract_text_from_document
    from ..services.file_validator import safe_resolve_upload_path, validate_and_save_upload
    from ..services.transcriber import transcribe_audio
except ImportError:
    from auth import get_current_user, rate_limiter
    from database import get_database
    from models import UploadedFileDetailResponse, UploadedFileResponse
    from services.extractor import extract_text_from_document
    from services.file_validator import safe_resolve_upload_path, validate_and_save_upload
    from services.transcriber import transcribe_audio

router = APIRouter(prefix="/api/files", tags=["files"])


def _preview_text(text: str, limit: int = 240) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[:limit].rstrip() + "..."


def _serialize_file(doc: dict[str, Any]) -> UploadedFileResponse:
    extracted = doc.get("extracted_text", "")
    return UploadedFileResponse(
        id=str(doc["_id"]),
        original_filename=doc["original_filename"],
        file_type=doc["file_type"],
        mime_type=doc["mime_type"],
        file_size=doc["file_size"],
        word_count=doc.get("word_count", 0),
        is_audio=bool(doc.get("is_audio", False)),
        status=doc.get("status", "ready"),
        extracted_preview=_preview_text(extracted),
        created_at=doc["created_at"],
    )


@router.post("/upload", response_model=UploadedFileResponse, status_code=status.HTTP_201_CREATED)
async def upload_file(
    file: UploadFile = File(...),
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> UploadedFileResponse:
    rate_limiter.check(
        key=f"files:upload:{current_user['_id']}",
        max_requests=20,
        window_seconds=60,
        detail="Upload rate limit exceeded. Please wait a moment before uploading again.",
    )
    validated = await validate_and_save_upload(file)

    try:
        if validated.is_audio:
            extracted_text = await transcribe_audio(
                validated.file_path,
                validated.mime_type,
                validated.original_filename,
            )
            file_status = "transcribed"
        else:
            extracted_text = extract_text_from_document(validated.file_path, validated.extension)
            file_status = "extracted"
    except Exception:
        # Remove orphaned file on extraction/transcription failure
        validated.file_path.unlink(missing_ok=True)
        raise

    word_count = len(extracted_text.split())
    now = datetime.now(timezone.utc)
    doc = {
        "user_id": current_user["_id"],
        "original_filename": validated.original_filename,
        "stored_filename": validated.stored_filename,
        "file_type": validated.extension.lstrip(".").upper(),
        "mime_type": validated.mime_type,
        "file_size": validated.file_size,
        "is_audio": validated.is_audio,
        "extracted_text": extracted_text,
        "word_count": word_count,
        "status": file_status,
        "created_at": now,
    }
    result = await db.uploaded_files.insert_one(doc)
    doc["_id"] = result.inserted_id
    return _serialize_file(doc)


@router.get("", response_model=list[UploadedFileResponse])
async def list_files(
    limit: int = Query(default=50, ge=1, le=200),
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> list[UploadedFileResponse]:
    cursor = (
        db.uploaded_files.find({"user_id": current_user["_id"]})
        .sort("created_at", DESCENDING)
        .limit(limit)
    )
    docs = await cursor.to_list(length=limit)
    return [_serialize_file(doc) for doc in docs]


@router.get("/{file_id}", response_model=UploadedFileDetailResponse)
async def get_file_detail(
    file_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> UploadedFileDetailResponse:
    if not ObjectId.is_valid(file_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid file ID.")

    doc = await db.uploaded_files.find_one(
        {"_id": ObjectId(file_id), "user_id": current_user["_id"]}
    )
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found.")

    base = _serialize_file(doc)
    return UploadedFileDetailResponse(
        **base.model_dump(),
        extracted_text=doc.get("extracted_text", ""),
    )


@router.delete("/{file_id}")
async def delete_file(
    file_id: str,
    delete_summaries: bool = Query(default=False),
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> dict[str, object]:
    if not ObjectId.is_valid(file_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid file ID.")

    obj_id = ObjectId(file_id)
    doc = await db.uploaded_files.find_one({"_id": obj_id, "user_id": current_user["_id"]})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found.")

    stored_name = doc.get("stored_filename")
    if stored_name:
        try:
            path = safe_resolve_upload_path(stored_name)
            path.unlink(missing_ok=True)
        except HTTPException:
            pass

    await db.uploaded_files.delete_one({"_id": obj_id, "user_id": current_user["_id"]})
    deleted_summaries = 0
    if delete_summaries:
        res = await db.summaries.delete_many({"file_id": obj_id, "user_id": current_user["_id"]})
        deleted_summaries = res.deleted_count

    return {
        "deleted": True,
        "file_id": file_id,
        "deleted_summaries": deleted_summaries,
    }
