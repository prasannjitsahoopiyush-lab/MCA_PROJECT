"""FastAPI entrypoint for AI Meeting & Lecture Summarizer."""

from __future__ import annotations

import logging
import re
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import AsyncGenerator

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pymongo.errors import PyMongoError

try:
    from .config import settings
    from .database import db_manager, get_database
    from .routes import auth as auth_routes
    from .routes import files as file_routes
    from .routes import health as health_routes
    from .routes import summaries as summary_routes
except ImportError:
    from config import settings
    from database import db_manager, get_database
    from routes import auth as auth_routes
    from routes import files as file_routes
    from routes import health as health_routes
    from routes import summaries as summary_routes

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    """Connect to MongoDB on startup (graceful if temporarily unavailable) and disconnect on shutdown."""
    try:
        await db_manager.connect()
    except PyMongoError:
        logger.warning(
            "Starting API without an active MongoDB connection. "
            "Ensure MongoDB is running at the configured MONGODB_URI."
        )
    if not settings.active_ai_configured():
        logger.warning(
            "Active AI provider '%s' has no API key configured. "
            "AI summarization will return HTTP 503 until configured in .env.",
            settings.ai_provider,
        )
    yield
    await db_manager.disconnect()


app = FastAPI(
    title="AI Meeting & Lecture Summarizer API",
    description=(
        "Secure FastAPI backend for uploading documents/audio, extracting text and transcripts, "
        "generating real AI-powered summaries, and persisting history in MongoDB."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

# Restrictive CORS policy configured via ALLOWED_ORIGINS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy",
        "camera=(self), geolocation=(), payment=(), usb=(), microphone=(self)",
    )
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    if not request.url.path.startswith("/docs") and not request.url.path.startswith("/redoc"):
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "style-src 'self' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "script-src 'self'; "
            "img-src 'self' data:; "
            "media-src 'self' blob:; "
            "connect-src 'self' http://127.0.0.1:* http://localhost:* ws://127.0.0.1:* ws://localhost:* ws: wss:; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self';",
        )
    return response


@app.exception_handler(PyMongoError)
async def mongodb_exception_handler(_request: Request, exc: PyMongoError) -> JSONResponse:
    logger.error("Database error: %s", exc)
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": "Database service is temporarily unavailable. Ensure MongoDB is running."},
    )


@app.exception_handler(Exception)
async def global_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled server error: %s", exc)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "An unexpected internal server error occurred."},
    )


# Register API routers
app.include_router(health_routes.router)
app.include_router(auth_routes.router)
app.include_router(file_routes.router)
app.include_router(summary_routes.router)
app.include_router(summary_routes.meetings_router)


@app.websocket("/ws/meetings/{room_code}")
async def meeting_room_websocket(websocket: WebSocket, room_code: str) -> None:
    """Real-time WebSocket endpoint for WebRTC peer signaling and live meeting chat."""
    clean_code = room_code.strip().lower()
    if not re.fullmatch(r"[a-z0-9-]{4,32}", clean_code):
        await websocket.close(code=4400)
        return

    try:
        db = await get_database()
        meeting_doc = await db.meetings.find_one({"room_code": clean_code})
    except PyMongoError:
        await websocket.close(code=1013)
        return

    if meeting_doc is None:
        await websocket.close(code=4404)
        return
    if meeting_doc.get("status") != "active":
        await websocket.close(code=4410)
        return

    await websocket.accept()

    peer_id = re.sub(
        r"[^a-zA-Z0-9_-]",
        "",
        (websocket.query_params.get("peer_id") or "")[:40],
    ) or secrets.token_hex(6)
    display_name = (websocket.query_params.get("name") or "Participant").strip()[:80] or "Participant"
    role = "host" if websocket.query_params.get("role") == "host" else "guest"
    audio_enabled = websocket.query_params.get("audio", "1") == "1"
    video_enabled = websocket.query_params.get("video", "0") == "1"

    peer_meta = {
        "peer_id": peer_id,
        "name": display_name,
        "role": role,
        "audio_enabled": audio_enabled,
        "video_enabled": video_enabled,
    }

    hub = summary_routes.room_hub
    existing_peers = await hub.connect(clean_code, peer_id, websocket, peer_meta)
    await websocket.send_json(
        {
            "type": "room_state",
            "self_peer_id": peer_id,
            "peers": existing_peers,
        }
    )
    await hub.broadcast_room_event(
        clean_code,
        {"type": "peer_joined", "peer": peer_meta},
        exclude_peer_id=peer_id,
    )

    try:
        while True:
            data = await websocket.receive_json()
            if not isinstance(data, dict):
                continue
            msg_type = str(data.get("type") or "")

            if msg_type in ("webrtc_offer", "webrtc_answer", "webrtc_ice"):
                target_id = str(data.get("to") or "")
                if target_id:
                    await hub.send_to_peer(
                        clean_code,
                        target_id,
                        {
                            "type": msg_type,
                            "from": peer_id,
                            "from_name": display_name,
                            "payload": data.get("payload"),
                        },
                    )
            elif msg_type == "media_state":
                updated_meta = hub.update_meta(
                    clean_code,
                    peer_id,
                    {
                        "audio_enabled": bool(data.get("audio_enabled", True)),
                        "video_enabled": bool(data.get("video_enabled", False)),
                    },
                )
                if updated_meta:
                    await hub.broadcast_room_event(
                        clean_code,
                        {"type": "peer_media", "peer": updated_meta},
                        exclude_peer_id=peer_id,
                    )
            elif msg_type == "chat":
                text = str(data.get("text") or "").strip()[:2000]
                if not text:
                    continue
                chat_entry = {
                    "sender": display_name,
                    "text": text,
                    "sent_at": datetime.now(timezone.utc),
                }
                try:
                    await db.meetings.update_one(
                        {"_id": meeting_doc["_id"]},
                        {
                            "$push": {"chat_messages": {"$each": [chat_entry], "$slice": -200}},
                            "$set": {"updated_at": datetime.now(timezone.utc)},
                        },
                    )
                except PyMongoError:
                    pass
                await hub.broadcast_room_event(
                    clean_code,
                    {
                        "type": "chat_message",
                        "sender": display_name,
                        "text": text,
                        "sent_at": chat_entry["sent_at"].isoformat(),
                    },
                )
    except WebSocketDisconnect:
        pass
    finally:
        hub.disconnect(clean_code, peer_id)
        await hub.broadcast_room_event(
            clean_code,
            {"type": "peer_left", "peer_id": peer_id, "name": display_name},
        )


# Serve static frontend assets cleanly so the full app runs from a single command
if settings.frontend_dir.exists():
    app.mount(
        "/css",
        StaticFiles(directory=str(settings.frontend_dir / "css")),
        name="frontend-css",
    )
    app.mount(
        "/js",
        StaticFiles(directory=str(settings.frontend_dir / "js")),
        name="frontend-js",
    )
    app.mount(
        "/assets",
        StaticFiles(directory=str(settings.frontend_dir / "assets")),
        name="frontend-assets",
    )

    @app.get("/", include_in_schema=False)
    async def serve_frontend() -> FileResponse:
        return FileResponse(settings.frontend_dir / "index.html")
