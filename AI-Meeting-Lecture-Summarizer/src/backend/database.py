"""Async MongoDB connection management and index initialization."""

from __future__ import annotations

import logging
from typing import Optional

from pymongo import ASCENDING, DESCENDING, TEXT, AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

try:
    from .config import settings
except ImportError:
    from config import settings

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Manages the MongoDB AsyncMongoClient lifecycle and collections."""

    def __init__(self) -> None:
        self.client: Optional[AsyncMongoClient] = None
        self.db: Optional[AsyncDatabase] = None

    async def connect(self) -> None:
        """Open connection to MongoDB and create required indexes."""
        if self.client is not None:
            return
        self.client = AsyncMongoClient(
            settings.mongodb_uri,
            serverSelectionTimeoutMS=5000,
        )
        self.db = self.client[settings.mongodb_db_name]
        try:
            await self.client.admin.command("ping")
            await self.ensure_indexes()
            logger.info("Connected to MongoDB database '%s'.", settings.mongodb_db_name)
        except PyMongoError as exc:
            logger.error("MongoDB connection error: %s", exc)
            # Keep client reference closed on initial failure so requests report 503 cleanly
            await self.disconnect()
            raise

    async def disconnect(self) -> None:
        """Close the MongoDB client cleanly."""
        if self.client is not None:
            await self.client.close()
        self.client = None
        self.db = None

    async def ensure_indexes(self) -> None:
        """Create indexes on users, uploaded_files, and summaries collections."""
        db = self.get_db()
        await db.users.create_index([("email", ASCENDING)], unique=True, name="idx_users_email")

        await db.uploaded_files.create_index(
            [("user_id", ASCENDING), ("created_at", DESCENDING)],
            name="idx_files_user_created",
        )

        await db.summaries.create_index(
            [("user_id", ASCENDING), ("created_at", DESCENDING)],
            name="idx_summaries_user_created",
        )
        await db.summaries.create_index(
            [("file_id", ASCENDING)],
            name="idx_summaries_file_id",
        )
        await db.summaries.create_index(
            [
                ("title", TEXT),
                ("executive_summary", TEXT),
                ("keywords", TEXT),
            ],
            name="idx_summaries_search_text",
        )

        await db.meetings.create_index(
            [("user_id", ASCENDING), ("started_at", DESCENDING)],
            name="idx_meetings_user_started",
        )
        await db.meetings.create_index(
            [("user_id", ASCENDING), ("status", ASCENDING)],
            name="idx_meetings_user_status",
        )
        await db.meetings.create_index(
            [("room_code", ASCENDING)],
            unique=True,
            sparse=True,
            name="idx_meetings_room_code",
        )

    async def ping(self) -> bool:
        """Check whether MongoDB is currently reachable."""
        if self.client is None:
            try:
                await self.connect()
            except PyMongoError:
                return False
        try:
            assert self.client is not None
            await self.client.admin.command("ping")
            return True
        except PyMongoError:
            return False

    def get_db(self) -> AsyncDatabase:
        if self.db is None:
            raise RuntimeError("Database connection is not initialized.")
        return self.db


db_manager = DatabaseManager()


async def get_database() -> AsyncDatabase:
    """FastAPI dependency returning an active MongoDB database handle."""
    if db_manager.db is None:
        await db_manager.connect()
    return db_manager.get_db()
