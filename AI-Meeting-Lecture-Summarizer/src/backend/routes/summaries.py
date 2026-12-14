"""Summary generation, history, search/filter, export, and deletion routes."""

from __future__ import annotations

import asyncio
import re
import secrets
from datetime import datetime, timezone
from typing import Any, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Response, WebSocket, status
from pymongo import DESCENDING, ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

try:
    from ..auth import get_current_user, rate_limiter
    from ..database import get_database
    from ..models import (
        ActionItem,
        ContentType,
        GenerateSummaryRequest,
        MeetingChatMessage,
        MeetingEndRequest,
        MeetingJoinRequest,
        MeetingListItem,
        MeetingMinutes,
        MeetingPublicRoomResponse,
        MeetingResponse,
        MeetingStartRequest,
        MeetingStatus,
        MeetingSummarizeRequest,
        MeetingUpdateRequest,
        SummaryLength,
        SummaryListItem,
        SummaryResponse,
    )
    from ..services.ai_summarizer import generate_summary
    from ..services.exporter import export_summary_content, sanitize_download_basename
except ImportError:
    from auth import get_current_user, rate_limiter
    from database import get_database
    from models import (
        ActionItem,
        ContentType,
        GenerateSummaryRequest,
        MeetingChatMessage,
        MeetingEndRequest,
        MeetingJoinRequest,
        MeetingListItem,
        MeetingMinutes,
        MeetingPublicRoomResponse,
        MeetingResponse,
        MeetingStartRequest,
        MeetingStatus,
        MeetingSummarizeRequest,
        MeetingUpdateRequest,
        SummaryLength,
        SummaryListItem,
        SummaryResponse,
    )
    from services.ai_summarizer import generate_summary
    from services.exporter import export_summary_content, sanitize_download_basename

router = APIRouter(prefix="/api/summaries", tags=["summaries"])
meetings_router = APIRouter(prefix="/api/meetings", tags=["meetings"])


def _serialize_summary(doc: dict[str, Any], source_transcript: Optional[str] = None) -> SummaryResponse:
    return SummaryResponse(
        id=str(doc["_id"]),
        file_id=str(doc["file_id"]),
        source_filename=doc.get("source_filename", "Unknown"),
        source_file_type=doc.get("source_file_type", ""),
        title=doc.get("title", "Untitled Summary"),
        content_type=doc.get("content_type", "document"),
        summary_length=doc.get("summary_length", "detailed"),
        executive_summary=doc.get("executive_summary", ""),
        key_points=doc.get("key_points", []),
        action_items=[ActionItem.model_validate(i) for i in doc.get("action_items", [])],
        lecture_notes=doc.get("lecture_notes", ""),
        meeting_minutes=MeetingMinutes.model_validate(doc.get("meeting_minutes") or {}),
        important_questions=doc.get("important_questions", []),
        keywords=doc.get("keywords", []),
        ai_provider=doc.get("ai_provider", ""),
        ai_model=doc.get("ai_model", ""),
        source_truncated=bool(doc.get("source_truncated", False)),
        source_transcript=source_transcript,
        created_at=doc["created_at"],
    )


def _serialize_summary_list_item(doc: dict[str, Any]) -> SummaryListItem:
    summary_text = " ".join(doc.get("executive_summary", "").split())
    preview = summary_text if len(summary_text) <= 180 else summary_text[:180].rstrip() + "..."
    return SummaryListItem(
        id=str(doc["_id"]),
        file_id=str(doc["file_id"]),
        source_filename=doc.get("source_filename", "Unknown"),
        source_file_type=doc.get("source_file_type", ""),
        title=doc.get("title", "Untitled Summary"),
        content_type=doc.get("content_type", "document"),
        summary_length=doc.get("summary_length", "detailed"),
        executive_summary_preview=preview,
        keywords=doc.get("keywords", []),
        action_item_count=len(doc.get("action_items", [])),
        key_point_count=len(doc.get("key_points", [])),
        ai_provider=doc.get("ai_provider", ""),
        created_at=doc["created_at"],
    )


@router.post("/generate", response_model=SummaryResponse, status_code=status.HTTP_201_CREATED)
async def create_summary(
    payload: GenerateSummaryRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> SummaryResponse:
    rate_limiter.check(
        key=f"ai:summarize:{current_user['_id']}",
        max_requests=20,
        window_seconds=60,
        detail="AI summarization rate limit reached. Please wait a minute before retrying.",
    )
    if not ObjectId.is_valid(payload.file_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid file ID.")

    file_doc = await db.uploaded_files.find_one(
        {"_id": ObjectId(payload.file_id), "user_id": current_user["_id"]}
    )
    if file_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Uploaded file not found.")

    extracted_text = (file_doc.get("extracted_text") or "").strip()
    if not extracted_text:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Uploaded file has no extracted text to summarize.",
        )

    ai_output, provider_name, model_name, was_truncated = await generate_summary(
        source_text=extracted_text,
        content_type=payload.content_type,
        summary_length=payload.summary_length,
        custom_focus=payload.custom_focus,
    )

    now = datetime.now(timezone.utc)
    summary_doc = {
        "user_id": current_user["_id"],
        "file_id": file_doc["_id"],
        "source_filename": file_doc["original_filename"],
        "source_file_type": file_doc["file_type"],
        "title": ai_output.title,
        "content_type": payload.content_type,
        "summary_length": payload.summary_length,
        "executive_summary": ai_output.executive_summary,
        "key_points": ai_output.key_points,
        "action_items": [item.model_dump() for item in ai_output.action_items],
        "lecture_notes": ai_output.lecture_notes,
        "meeting_minutes": ai_output.meeting_minutes.model_dump(),
        "important_questions": ai_output.important_questions,
        "keywords": ai_output.keywords,
        "ai_provider": provider_name,
        "ai_model": model_name,
        "source_truncated": was_truncated,
        "created_at": now,
    }
    result = await db.summaries.insert_one(summary_doc)
    summary_doc["_id"] = result.inserted_id
    return _serialize_summary(summary_doc, source_transcript=extracted_text)


@router.get("", response_model=list[SummaryListItem])
async def list_summaries(
    q: Optional[str] = Query(default=None, max_length=120),
    content_type: Optional[ContentType] = Query(default=None),
    summary_length: Optional[SummaryLength] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> list[SummaryListItem]:
    query: dict[str, Any] = {"user_id": current_user["_id"]}
    if content_type:
        query["content_type"] = content_type
    if summary_length:
        query["summary_length"] = summary_length
    if q and q.strip():
        safe_pattern = re.escape(q.strip())
        regex = {"$regex": safe_pattern, "$options": "i"}
        query["$or"] = [
            {"title": regex},
            {"executive_summary": regex},
            {"keywords": regex},
            {"source_filename": regex},
        ]

    cursor = db.summaries.find(query).sort("created_at", DESCENDING).limit(limit)
    docs = await cursor.to_list(length=limit)
    return [_serialize_summary_list_item(doc) for doc in docs]


@router.get("/{summary_id}", response_model=SummaryResponse)
async def get_summary(
    summary_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> SummaryResponse:
    if not ObjectId.is_valid(summary_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid summary ID.")

    doc = await db.summaries.find_one(
        {"_id": ObjectId(summary_id), "user_id": current_user["_id"]}
    )
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Summary not found.")

    source_transcript: Optional[str] = None
    file_id = doc.get("file_id")
    if isinstance(file_id, ObjectId):
        file_doc = await db.uploaded_files.find_one(
            {"_id": file_id, "user_id": current_user["_id"]},
            {"extracted_text": 1},
        )
        if file_doc:
            source_transcript = file_doc.get("extracted_text")

    return _serialize_summary(doc, source_transcript=source_transcript)


@router.get("/{summary_id}/download")
async def download_summary(
    summary_id: str,
    export_format: str = Query(default="pdf", alias="format", pattern="^(pdf|docx|doc|txt|md|json)$"),
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> Response:
    if not ObjectId.is_valid(summary_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid summary ID.")

    doc = await db.summaries.find_one(
        {"_id": ObjectId(summary_id), "user_id": current_user["_id"]}
    )
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Summary not found.")

    body, media_type, ext = export_summary_content(doc, export_format)
    filename = f"{sanitize_download_basename(doc.get('title', 'summary'))}.{ext}"
    return Response(
        content=body,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.delete("/{summary_id}")
async def delete_summary(
    summary_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> dict[str, object]:
    if not ObjectId.is_valid(summary_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid summary ID.")

    result = await db.summaries.delete_one(
        {"_id": ObjectId(summary_id), "user_id": current_user["_id"]}
    )
    if result.deleted_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Summary not found.")
    return {"deleted": True, "summary_id": summary_id}


# ---------------------------------------------------------------------------
# Live Meeting Lifecycle, History, and Summarization Routes (/api/meetings)
# ---------------------------------------------------------------------------

def _meeting_preview(text: str, limit: int = 160) -> str:
    collapsed = " ".join((text or "").split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[:limit].rstrip() + "..."


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _serialize_chat_messages(raw: Any) -> list[MeetingChatMessage]:
    result: list[MeetingChatMessage] = []
    if not isinstance(raw, list):
        return result
    for entry in raw[-200:]:
        if not isinstance(entry, dict):
            continue
        try:
            result.append(MeetingChatMessage.model_validate(entry))
        except Exception:
            continue
    return result


class MeetingRoomHub:
    """Manages active WebSocket peers per meeting room for WebRTC signaling and live chat."""

    def __init__(self) -> None:
        self.rooms: dict[str, dict[str, tuple[WebSocket, dict[str, Any]]]] = {}

    async def connect(
        self, room_code: str, peer_id: str, websocket: WebSocket, meta: dict[str, Any]
    ) -> list[dict[str, Any]]:
        room = self.rooms.setdefault(room_code, {})
        existing_peers = [dict(info) for _, info in room.values() if info.get("peer_id") != peer_id]
        room[peer_id] = (websocket, meta)
        return existing_peers

    def disconnect(self, room_code: str, peer_id: str) -> dict[str, Any] | None:
        room = self.rooms.get(room_code)
        if not room:
            return None
        removed = room.pop(peer_id, None)
        if not room:
            self.rooms.pop(room_code, None)
        return removed[1] if removed else None

    def update_meta(self, room_code: str, peer_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        room = self.rooms.get(room_code)
        if not room or peer_id not in room:
            return None
        ws, meta = room[peer_id]
        meta.update(updates)
        room[peer_id] = (ws, meta)
        return dict(meta)

    async def send_to_peer(self, room_code: str, target_peer_id: str, payload: dict[str, Any]) -> None:
        room = self.rooms.get(room_code)
        if not room or target_peer_id not in room:
            return
        ws, _ = room[target_peer_id]
        try:
            await ws.send_json(payload)
        except Exception:
            pass

    async def broadcast_room_event(
        self, room_code: str, payload: dict[str, Any], exclude_peer_id: str | None = None
    ) -> None:
        room = self.rooms.get(room_code)
        if not room:
            return
        for pid, (ws, _) in list(room.items()):
            if exclude_peer_id and pid == exclude_peer_id:
                continue
            try:
                await ws.send_json(payload)
            except Exception:
                pass


room_hub = MeetingRoomHub()


def _serialize_meeting(doc: dict[str, Any]) -> MeetingResponse:
    return MeetingResponse(
        id=str(doc["_id"]),
        room_code=doc.get("room_code", ""),
        host_name=doc.get("host_name", ""),
        title=doc.get("title", "Team Meeting"),
        status=doc.get("status", "active"),
        participants=doc.get("participants", []),
        agenda=doc.get("agenda", ""),
        notes=doc.get("notes", ""),
        transcript=doc.get("transcript", ""),
        chat_messages=_serialize_chat_messages(doc.get("chat_messages")),
        duration_seconds=int(doc.get("duration_seconds", 0)),
        audio_file_id=str(doc["audio_file_id"]) if doc.get("audio_file_id") else None,
        summary_id=str(doc["summary_id"]) if doc.get("summary_id") else None,
        started_at=doc["started_at"],
        ended_at=doc.get("ended_at"),
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


def _serialize_public_room(doc: dict[str, Any]) -> MeetingPublicRoomResponse:
    return MeetingPublicRoomResponse(
        id=str(doc["_id"]),
        room_code=doc.get("room_code", ""),
        title=doc.get("title", "Team Meeting"),
        host_name=doc.get("host_name", "Host"),
        status=doc.get("status", "active"),
        participants=doc.get("participants", []),
        agenda=doc.get("agenda", ""),
        chat_messages=_serialize_chat_messages(doc.get("chat_messages")),
        started_at=doc["started_at"],
    )


def _serialize_meeting_list_item(doc: dict[str, Any]) -> MeetingListItem:
    return MeetingListItem(
        id=str(doc["_id"]),
        room_code=doc.get("room_code", ""),
        host_name=doc.get("host_name", ""),
        title=doc.get("title", "Team Meeting"),
        status=doc.get("status", "active"),
        participants=doc.get("participants", []),
        agenda_preview=_meeting_preview(doc.get("agenda", ""), 120),
        notes_preview=_meeting_preview(doc.get("notes", "") or doc.get("transcript", ""), 160),
        has_transcript=bool((doc.get("transcript") or "").strip()),
        duration_seconds=int(doc.get("duration_seconds", 0)),
        audio_file_id=str(doc["audio_file_id"]) if doc.get("audio_file_id") else None,
        summary_id=str(doc["summary_id"]) if doc.get("summary_id") else None,
        started_at=doc["started_at"],
        ended_at=doc.get("ended_at"),
    )


async def _get_owned_meeting(
    db: AsyncDatabase, meeting_id: str, user_id: ObjectId
) -> dict[str, Any]:
    if not ObjectId.is_valid(meeting_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid meeting ID.")
    doc = await db.meetings.find_one({"_id": ObjectId(meeting_id), "user_id": user_id})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Meeting not found.")
    return doc


@meetings_router.post("/start", response_model=MeetingResponse, status_code=status.HTTP_201_CREATED)
async def start_meeting(
    payload: MeetingStartRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> MeetingResponse:
    now = datetime.now(timezone.utc)
    host_name = str(current_user.get("name") or "Host").strip()
    room_code = f"np-{secrets.token_hex(2)}-{secrets.token_hex(2)}"
    participants = list(payload.participants)
    if host_name and all(p.lower() != host_name.lower() for p in participants):
        participants.insert(0, host_name)

    doc: dict[str, Any] = {
        "user_id": current_user["_id"],
        "host_name": host_name,
        "room_code": room_code,
        "title": payload.title,
        "status": "active",
        "participants": participants,
        "agenda": payload.agenda.strip(),
        "notes": payload.notes.strip(),
        "transcript": "",
        "chat_messages": [],
        "duration_seconds": 0,
        "audio_file_id": None,
        "summary_id": None,
        "started_at": now,
        "ended_at": None,
        "created_at": now,
        "updated_at": now,
    }
    result = await db.meetings.insert_one(doc)
    doc["_id"] = result.inserted_id
    return _serialize_meeting(doc)


def _normalize_room_code(raw: str) -> str:
    cleaned = raw.strip().lower()
    if not re.fullmatch(r"[a-z0-9-]{4,32}", cleaned):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid meeting room code.")
    return cleaned


@meetings_router.get("/room/{room_code}", response_model=MeetingPublicRoomResponse)
async def get_meeting_room(
    room_code: str,
    db: AsyncDatabase = Depends(get_database),
) -> MeetingPublicRoomResponse:
    code = _normalize_room_code(room_code)
    doc = await db.meetings.find_one({"room_code": code})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Meeting room not found.")
    return _serialize_public_room(doc)


@meetings_router.post("/room/{room_code}/join", response_model=MeetingPublicRoomResponse)
async def join_meeting_room(
    room_code: str,
    payload: MeetingJoinRequest,
    db: AsyncDatabase = Depends(get_database),
) -> MeetingPublicRoomResponse:
    code = _normalize_room_code(room_code)
    doc = await db.meetings.find_one({"room_code": code})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Meeting room not found.")
    if doc.get("status") != "active":
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This meeting has already ended.",
        )

    participants = list(doc.get("participants") or [])
    if all(p.lower() != payload.display_name.lower() for p in participants):
        participants.append(payload.display_name)
        await db.meetings.update_one(
            {"_id": doc["_id"]},
            {
                "$set": {
                    "participants": participants[:50],
                    "updated_at": datetime.now(timezone.utc),
                }
            },
        )
        doc["participants"] = participants[:50]

    return _serialize_public_room(doc)


@meetings_router.get("", response_model=list[MeetingListItem])
async def list_meetings(
    q: Optional[str] = Query(default=None, max_length=120),
    meeting_status: Optional[MeetingStatus] = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> list[MeetingListItem]:
    query: dict[str, Any] = {"user_id": current_user["_id"]}
    if meeting_status:
        query["status"] = meeting_status
    if q and q.strip():
        safe_pattern = re.escape(q.strip())
        regex = {"$regex": safe_pattern, "$options": "i"}
        query["$or"] = [
            {"title": regex},
            {"agenda": regex},
            {"notes": regex},
            {"transcript": regex},
            {"participants": regex},
        ]

    cursor = db.meetings.find(query).sort("started_at", DESCENDING).limit(limit)
    docs = await cursor.to_list(length=limit)
    return [_serialize_meeting_list_item(doc) for doc in docs]


@meetings_router.get("/active", response_model=Optional[MeetingResponse])
async def get_active_meeting(
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> Optional[MeetingResponse]:
    doc = await db.meetings.find_one(
        {"user_id": current_user["_id"], "status": "active"},
        sort=[("started_at", DESCENDING)],
    )
    if doc is None:
        return None
    return _serialize_meeting(doc)


@meetings_router.get("/{meeting_id}", response_model=MeetingResponse)
async def get_meeting(
    meeting_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> MeetingResponse:
    doc = await _get_owned_meeting(db, meeting_id, current_user["_id"])
    return _serialize_meeting(doc)


@meetings_router.put("/{meeting_id}", response_model=MeetingResponse)
async def update_meeting(
    meeting_id: str,
    payload: MeetingUpdateRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> MeetingResponse:
    doc = await _get_owned_meeting(db, meeting_id, current_user["_id"])

    updates: dict[str, Any] = {"updated_at": datetime.now(timezone.utc)}
    if payload.title is not None:
        updates["title"] = payload.title
    if payload.participants is not None:
        updates["participants"] = payload.participants
    if payload.agenda is not None:
        updates["agenda"] = payload.agenda.strip()
    if payload.notes is not None:
        updates["notes"] = payload.notes
    if payload.transcript is not None:
        updates["transcript"] = payload.transcript
    if payload.duration_seconds is not None:
        updates["duration_seconds"] = payload.duration_seconds

    updated = await db.meetings.find_one_and_update(
        {"_id": doc["_id"], "user_id": current_user["_id"]},
        {"$set": updates},
        return_document=ReturnDocument.AFTER,
    )
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Meeting not found.")
    return _serialize_meeting(updated)


@meetings_router.post("/{meeting_id}/end", response_model=MeetingResponse)
async def end_meeting(
    meeting_id: str,
    payload: MeetingEndRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> MeetingResponse:
    doc = await _get_owned_meeting(db, meeting_id, current_user["_id"])
    now = datetime.now(timezone.utc)

    updates: dict[str, Any] = {
        "status": "ended",
        "ended_at": doc.get("ended_at") or now,
        "updated_at": now,
    }

    if payload.title is not None:
        updates["title"] = payload.title
    if payload.participants is not None:
        updates["participants"] = payload.participants
    if payload.agenda is not None:
        updates["agenda"] = payload.agenda.strip()
    if payload.notes is not None:
        updates["notes"] = payload.notes
    if payload.transcript is not None:
        updates["transcript"] = payload.transcript

    if payload.duration_seconds is not None:
        updates["duration_seconds"] = payload.duration_seconds
    elif doc.get("status") == "active":
        elapsed = int((now - _ensure_utc(doc["started_at"])).total_seconds())
        updates["duration_seconds"] = max(0, elapsed)

    if payload.audio_file_id:
        if not ObjectId.is_valid(payload.audio_file_id):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid audio file ID.")
        file_doc = await db.uploaded_files.find_one(
            {"_id": ObjectId(payload.audio_file_id), "user_id": current_user["_id"]}
        )
        if file_doc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audio file not found.")
        updates["audio_file_id"] = file_doc["_id"]
        if not (updates.get("transcript") or doc.get("transcript") or "").strip():
            extracted = (file_doc.get("extracted_text") or "").strip()
            if extracted:
                updates["transcript"] = extracted

    updated = await db.meetings.find_one_and_update(
        {"_id": doc["_id"], "user_id": current_user["_id"]},
        {"$set": updates},
        return_document=ReturnDocument.AFTER,
    )
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Meeting not found.")
    room_code = updated.get("room_code")
    if room_code:
        asyncio.create_task(
            room_hub.broadcast_room_event(
                room_code,
                {"type": "meeting_ended", "room_code": room_code, "title": updated.get("title", "")},
            )
        )
    return _serialize_meeting(updated)


@meetings_router.post("/{meeting_id}/summarize", response_model=SummaryResponse, status_code=status.HTTP_201_CREATED)
async def summarize_meeting(
    meeting_id: str,
    payload: MeetingSummarizeRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> SummaryResponse:
    rate_limiter.check(
        key=f"ai:summarize:{current_user['_id']}",
        max_requests=20,
        window_seconds=60,
        detail="AI summarization rate limit reached. Please wait a minute before retrying.",
    )
    meeting_doc = await _get_owned_meeting(db, meeting_id, current_user["_id"])

    linked_file_doc: dict[str, Any] | None = None
    target_file_id = payload.audio_file_id or (
        str(meeting_doc["audio_file_id"]) if meeting_doc.get("audio_file_id") else None
    )
    if target_file_id:
        if not ObjectId.is_valid(target_file_id):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid audio file ID.")
        linked_file_doc = await db.uploaded_files.find_one(
            {"_id": ObjectId(target_file_id), "user_id": current_user["_id"]}
        )
        if linked_file_doc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Linked audio file not found.")

    transcript_text = (meeting_doc.get("transcript") or "").strip()
    if linked_file_doc and not transcript_text:
        transcript_text = (linked_file_doc.get("extracted_text") or "").strip()

    agenda_text = (meeting_doc.get("agenda") or "").strip()
    notes_text = (meeting_doc.get("notes") or "").strip()
    participants = meeting_doc.get("participants") or []
    chat_messages = _serialize_chat_messages(meeting_doc.get("chat_messages"))

    sections: list[str] = [f"Meeting Title: {meeting_doc.get('title', 'Team Meeting')}"]
    if participants:
        sections.append(f"Participants: {', '.join(participants)}")
    if agenda_text:
        sections.append(f"Agenda:\n{agenda_text}")
    if notes_text:
        sections.append(f"Meeting Notes:\n{notes_text}")
    if transcript_text:
        sections.append(f"Transcript:\n{transcript_text}")
    if chat_messages:
        chat_lines = [f"{m.sender}: {m.text}" for m in chat_messages]
        sections.append("Meeting Chat:\n" + "\n".join(chat_lines))

    if not (agenda_text or notes_text or transcript_text or chat_messages):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Add meeting agenda, notes, chat, or audio/transcript before generating an AI summary.",
        )

    combined_source = "\n\n".join(sections)

    ai_output, provider_name, model_name, was_truncated = await generate_summary(
        source_text=combined_source,
        content_type="meeting",
        summary_length=payload.summary_length,
        custom_focus=payload.custom_focus,
    )

    now = datetime.now(timezone.utc)
    if linked_file_doc is not None:
        source_file_id = linked_file_doc["_id"]
        source_filename = linked_file_doc.get("original_filename", f"{meeting_doc['title']}.audio")
        source_file_type = linked_file_doc.get("file_type", "AUDIO")
    else:
        safe_title = re.sub(r"[^\w\- ]", "", meeting_doc.get("title", "meeting")).strip() or "meeting"
        file_record: dict[str, Any] = {
            "user_id": current_user["_id"],
            "original_filename": f"{safe_title[:60]} (Live Meeting).txt",
            "stored_filename": None,
            "file_type": "MEETING",
            "mime_type": "text/plain",
            "file_size": len(combined_source.encode("utf-8")),
            "is_audio": False,
            "extracted_text": combined_source,
            "word_count": len(combined_source.split()),
            "status": "meeting_session",
            "created_at": now,
        }
        file_insert = await db.uploaded_files.insert_one(file_record)
        source_file_id = file_insert.inserted_id
        source_filename = file_record["original_filename"]
        source_file_type = "MEETING"

    summary_doc: dict[str, Any] = {
        "user_id": current_user["_id"],
        "file_id": source_file_id,
        "meeting_id": meeting_doc["_id"],
        "source_filename": source_filename,
        "source_file_type": source_file_type,
        "title": ai_output.title,
        "content_type": "meeting",
        "summary_length": payload.summary_length,
        "executive_summary": ai_output.executive_summary,
        "key_points": ai_output.key_points,
        "action_items": [item.model_dump() for item in ai_output.action_items],
        "lecture_notes": ai_output.lecture_notes,
        "meeting_minutes": ai_output.meeting_minutes.model_dump(),
        "important_questions": ai_output.important_questions,
        "keywords": ai_output.keywords,
        "ai_provider": provider_name,
        "ai_model": model_name,
        "source_truncated": was_truncated,
        "created_at": now,
    }
    res = await db.summaries.insert_one(summary_doc)
    summary_doc["_id"] = res.inserted_id

    meeting_updates: dict[str, Any] = {
        "summary_id": res.inserted_id,
        "updated_at": now,
    }
    if linked_file_doc is not None:
        meeting_updates["audio_file_id"] = linked_file_doc["_id"]
    if transcript_text and not (meeting_doc.get("transcript") or "").strip():
        meeting_updates["transcript"] = transcript_text

    await db.meetings.update_one(
        {"_id": meeting_doc["_id"], "user_id": current_user["_id"]},
        {"$set": meeting_updates},
    )

    return _serialize_summary(summary_doc, source_transcript=combined_source)


@meetings_router.delete("/{meeting_id}")
async def delete_meeting(
    meeting_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> dict[str, object]:
    doc = await _get_owned_meeting(db, meeting_id, current_user["_id"])
    await db.meetings.delete_one({"_id": doc["_id"], "user_id": current_user["_id"]})
    return {"deleted": True, "meeting_id": meeting_id}
