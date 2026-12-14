"""Authentication routes: register, login, logout, password change, and session revocation."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

try:
    from ..auth import (
        bearer_scheme,
        create_access_token,
        decode_access_token,
        get_client_ip,
        get_current_user,
        hash_password,
        login_tracker,
        rate_limiter,
        revoke_token_jti,
        verify_password,
    )
    from ..database import get_database
    from ..models import (
        AuthTokenResponse,
        ChangePasswordRequest,
        UserLoginRequest,
        UserRegisterRequest,
        UserResponse,
    )
except ImportError:
    from auth import (
        bearer_scheme,
        create_access_token,
        decode_access_token,
        get_client_ip,
        get_current_user,
        hash_password,
        login_tracker,
        rate_limiter,
        revoke_token_jti,
        verify_password,
    )
    from database import get_database
    from models import (
        AuthTokenResponse,
        ChangePasswordRequest,
        UserLoginRequest,
        UserRegisterRequest,
        UserResponse,
    )

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _serialize_user(user_doc: dict[str, Any]) -> UserResponse:
    return UserResponse(
        id=str(user_doc["_id"]),
        name=user_doc["name"],
        email=user_doc["email"],
        role=user_doc.get("role", "user"),
        created_at=user_doc["created_at"],
    )


@router.post("/register", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
async def register_user(
    payload: UserRegisterRequest,
    request: Request,
    db: AsyncDatabase = Depends(get_database),
) -> AuthTokenResponse:
    client_ip = get_client_ip(request)
    rate_limiter.check(
        key=f"auth:register:{client_ip}",
        max_requests=10,
        window_seconds=60,
        detail="Too many registration attempts. Please wait a minute and try again.",
    )

    existing = await db.users.find_one({"email": payload.email})
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    now = datetime.now(timezone.utc)
    user_doc = {
        "name": payload.name,
        "email": payload.email,
        "password_hash": hash_password(payload.password),
        "role": "user",
        "token_version": 1,
        "created_at": now,
    }
    try:
        result = await db.users.insert_one(user_doc)
    except DuplicateKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        ) from exc

    user_doc["_id"] = result.inserted_id
    token = create_access_token(str(result.inserted_id), payload.email, token_version=1)
    return AuthTokenResponse(access_token=token, user=_serialize_user(user_doc))


@router.post("/login", response_model=AuthTokenResponse)
async def login_user(
    payload: UserLoginRequest,
    request: Request,
    db: AsyncDatabase = Depends(get_database),
) -> AuthTokenResponse:
    client_ip = get_client_ip(request)
    rate_limiter.check(
        key=f"auth:login:{client_ip}",
        max_requests=15,
        window_seconds=60,
        detail="Too many sign-in requests from this network. Please wait a minute.",
    )
    login_tracker.assert_not_locked(payload.email)

    user_doc = await db.users.find_one({"email": payload.email})
    if user_doc is None or not verify_password(payload.password, user_doc.get("password_hash", "")):
        login_tracker.record_failure(payload.email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    login_tracker.record_success(payload.email)
    token_version = int(user_doc.get("token_version", 1))
    token = create_access_token(str(user_doc["_id"]), user_doc["email"], token_version=token_version)
    return AuthTokenResponse(access_token=token, user=_serialize_user(user_doc))


@router.post("/logout")
async def logout_current_session(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict[str, bool]:
    if credentials and credentials.scheme.lower() == "bearer":
        try:
            payload = decode_access_token(credentials.credentials)
            revoke_token_jti(payload.get("jti"), payload.get("exp"))
        except HTTPException:
            pass
    return {"logged_out": True}


@router.post("/logout-all")
async def logout_all_sessions(
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> dict[str, object]:
    new_version = int(current_user.get("token_version", 1)) + 1
    await db.users.update_one(
        {"_id": current_user["_id"]},
        {"$set": {"token_version": new_version}},
    )
    return {"revoked_all_sessions": True, "token_version": new_version}


@router.post("/change-password", response_model=AuthTokenResponse)
async def change_password(
    payload: ChangePasswordRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> AuthTokenResponse:
    if not verify_password(payload.current_password, current_user.get("password_hash", "")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )

    new_version = int(current_user.get("token_version", 1)) + 1
    await db.users.update_one(
        {"_id": current_user["_id"]},
        {
            "$set": {
                "password_hash": hash_password(payload.new_password),
                "token_version": new_version,
            }
        },
    )
    token = create_access_token(
        str(current_user["_id"]),
        current_user["email"],
        token_version=new_version,
    )
    return AuthTokenResponse(access_token=token, user=_serialize_user(current_user))


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: dict[str, Any] = Depends(get_current_user)) -> UserResponse:
    return _serialize_user(current_user)
