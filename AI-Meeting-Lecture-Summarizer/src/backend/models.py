"""Pydantic v2 schemas for API requests, responses, and AI output validation."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


ContentType = Literal["lecture", "meeting", "document"]
SummaryLength = Literal["short", "detailed"]
PriorityLevel = Literal["High", "Medium", "Low"]
MeetingStatus = Literal["active", "ended"]


# ---------------------------------------------------------------------------
# Auth & User Schemas
# ---------------------------------------------------------------------------

def _validate_password_strength(password: str) -> str:
    has_upper = any(c.isupper() for c in password)
    has_lower = any(c.islower() for c in password)
    has_digit = any(c.isdigit() for c in password)
    if not (has_upper and has_lower and has_digit):
        raise ValueError(
            "Password must include at least one uppercase letter, one lowercase letter, and one number."
        )
    return password


class UserRegisterRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    email: str = Field(..., min_length=5, max_length=254)
    password: str = Field(..., min_length=8, max_length=128)

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Name must contain at least 2 non-space characters.")
        return cleaned

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("Please provide a valid email address.")
        return cleaned

    @field_validator("password")
    @classmethod
    def strong_password(cls, v: str) -> str:
        return _validate_password_strength(v)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def strong_new_password(cls, v: str) -> str:
        return _validate_password_strength(v)


class UserLoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=254)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()


class UserResponse(BaseModel):
    id: str
    name: str
    email: str
    role: str = "user"
    created_at: datetime


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


# ---------------------------------------------------------------------------
# Uploaded File Schemas
# ---------------------------------------------------------------------------

class UploadedFileResponse(BaseModel):
    id: str
    original_filename: str
    file_type: str
    mime_type: str
    file_size: int
    word_count: int
    is_audio: bool
    status: str
    extracted_preview: str
    created_at: datetime


class UploadedFileDetailResponse(UploadedFileResponse):
    extracted_text: str


# ---------------------------------------------------------------------------
# AI Structured Output & Summary Schemas
# ---------------------------------------------------------------------------

class ActionItem(BaseModel):
    task: str = Field(..., min_length=1, max_length=500)
    owner: str = Field(default="Unassigned", max_length=120)
    due_date: str = Field(default="Not specified", max_length=80)
    priority: PriorityLevel = "Medium"

    @field_validator("priority", mode="before")
    @classmethod
    def normalize_priority(cls, v: object) -> str:
        if not isinstance(v, str):
            return "Medium"
        lowered = v.strip().lower()
        if lowered == "high":
            return "High"
        if lowered == "low":
            return "Low"
        return "Medium"


class MeetingMinutes(BaseModel):
    agenda: list[str] = Field(default_factory=list)
    decisions: list[str] = Field(default_factory=list)
    discussion_highlights: list[str] = Field(default_factory=list)


class AISummaryOutput(BaseModel):
    """Strict schema validating JSON returned by the AI model."""

    title: str = Field(..., min_length=1, max_length=200)
    executive_summary: str = Field(..., min_length=1)
    key_points: list[str] = Field(default_factory=list)
    action_items: list[ActionItem] = Field(default_factory=list)
    lecture_notes: str = Field(default="")
    meeting_minutes: MeetingMinutes = Field(default_factory=MeetingMinutes)
    important_questions: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)


class GenerateSummaryRequest(BaseModel):
    file_id: str = Field(..., min_length=24, max_length=24)
    content_type: ContentType = "lecture"
    summary_length: SummaryLength = "detailed"
    custom_focus: Optional[str] = Field(default=None, max_length=500)


class SummaryResponse(BaseModel):
    id: str
    file_id: str
    source_filename: str
    source_file_type: str
    title: str
    content_type: ContentType
    summary_length: SummaryLength
    executive_summary: str
    key_points: list[str]
    action_items: list[ActionItem]
    lecture_notes: str
    meeting_minutes: MeetingMinutes
    important_questions: list[str]
    keywords: list[str]
    ai_provider: str
    ai_model: str
    source_truncated: bool = False
    source_transcript: Optional[str] = None
    created_at: datetime


class SummaryListItem(BaseModel):
    id: str
    file_id: str
    source_filename: str
    source_file_type: str
    title: str
    content_type: ContentType
    summary_length: SummaryLength
    executive_summary_preview: str
    keywords: list[str]
    action_item_count: int
    key_point_count: int
    ai_provider: str
    created_at: datetime


# ---------------------------------------------------------------------------
# Live Meeting & Meeting History Schemas
# ---------------------------------------------------------------------------

def _clean_participants(values: list[str] | None) -> list[str]:
    if not values:
        return []
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in values:
        name = str(item).strip()
        if not name:
            continue
        truncated = name[:100]
        key = truncated.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(truncated)
    return cleaned[:50]


class MeetingStartRequest(BaseModel):
    title: str = Field(default="Team Meeting", min_length=1, max_length=200)
    participants: list[str] = Field(default_factory=list, max_length=50)
    agenda: str = Field(default="", max_length=2000)
    notes: str = Field(default="", max_length=50000)

    @field_validator("title", mode="before")
    @classmethod
    def clean_title(cls, v: object) -> str:
        cleaned = str(v or "").strip()
        return cleaned or "Team Meeting"

    @field_validator("participants")
    @classmethod
    def validate_participants(cls, v: list[str]) -> list[str]:
        return _clean_participants(v)


class MeetingJoinRequest(BaseModel):
    display_name: str = Field(..., min_length=1, max_length=100)

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Display name is required to join a meeting.")
        return cleaned


class MeetingChatMessage(BaseModel):
    sender: str = Field(..., min_length=1, max_length=100)
    text: str = Field(..., min_length=1, max_length=2000)
    sent_at: datetime


class MeetingUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    participants: Optional[list[str]] = Field(default=None, max_length=50)
    agenda: Optional[str] = Field(default=None, max_length=2000)
    notes: Optional[str] = Field(default=None, max_length=50000)
    transcript: Optional[str] = Field(default=None, max_length=120000)
    duration_seconds: Optional[int] = Field(default=None, ge=0, le=86400)

    @field_validator("title")
    @classmethod
    def clean_title(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Meeting title cannot be empty.")
        return cleaned

    @field_validator("participants")
    @classmethod
    def validate_participants(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        if v is None:
            return None
        return _clean_participants(v)


class MeetingEndRequest(MeetingUpdateRequest):
    audio_file_id: Optional[str] = Field(default=None, min_length=24, max_length=24)


class MeetingSummarizeRequest(BaseModel):
    summary_length: SummaryLength = "detailed"
    custom_focus: Optional[str] = Field(default=None, max_length=500)
    audio_file_id: Optional[str] = Field(default=None, min_length=24, max_length=24)


class MeetingResponse(BaseModel):
    id: str
    room_code: str = ""
    host_name: str = ""
    title: str
    status: MeetingStatus
    participants: list[str]
    agenda: str
    notes: str
    transcript: str
    chat_messages: list[MeetingChatMessage] = Field(default_factory=list)
    duration_seconds: int
    audio_file_id: Optional[str] = None
    summary_id: Optional[str] = None
    started_at: datetime
    ended_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class MeetingPublicRoomResponse(BaseModel):
    id: str
    room_code: str
    title: str
    host_name: str
    status: MeetingStatus
    participants: list[str]
    agenda: str
    chat_messages: list[MeetingChatMessage] = Field(default_factory=list)
    started_at: datetime


class MeetingListItem(BaseModel):
    id: str
    room_code: str = ""
    host_name: str = ""
    title: str
    status: MeetingStatus
    participants: list[str]
    agenda_preview: str
    notes_preview: str
    has_transcript: bool
    duration_seconds: int
    audio_file_id: Optional[str] = None
    summary_id: Optional[str] = None
    started_at: datetime
    ended_at: Optional[datetime] = None
