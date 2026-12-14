"""Authentication utilities: scrypt hashing, JWT verification, rate limiting, and token revocation."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from bson import ObjectId
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pymongo.asynchronous.database import AsyncDatabase

try:
    from .config import settings
    from .database import get_database
except ImportError:
    from config import settings
    from database import get_database

bearer_scheme = HTTPBearer(auto_error=False)

SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SALT_BYTES = 16


# ---------------------------------------------------------------------------
# Sliding-Window Rate Limiter & Brute-Force Protection
# ---------------------------------------------------------------------------

class SlidingWindowLimiter:
    """In-memory sliding-window rate limiter keyed by endpoint bucket and client identity."""

    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, max_requests: int, window_seconds: int, detail: str) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        bucket = self._events[key]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= max_requests:
            retry_after = max(1, int(bucket[0] + window_seconds - now) + 1)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=detail,
                headers={"Retry-After": str(retry_after)},
            )
        bucket.append(now)


class LoginAttemptTracker:
    """Tracks consecutive failed logins per email to mitigate credential brute-force attacks."""

    def __init__(self, max_failures: int = 5, lockout_seconds: int = 300) -> None:
        self.max_failures = max_failures
        self.lockout_seconds = lockout_seconds
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._locked_until: dict[str, float] = {}

    def assert_not_locked(self, email: str) -> None:
        now = time.monotonic()
        locked_until = self._locked_until.get(email, 0.0)
        if locked_until > now:
            retry_after = max(1, int(locked_until - now) + 1)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many failed sign-in attempts. Please wait {retry_after} seconds and try again.",
                headers={"Retry-After": str(retry_after)},
            )
        if email in self._locked_until:
            del self._locked_until[email]

    def record_failure(self, email: str) -> None:
        now = time.monotonic()
        cutoff = now - self.lockout_seconds
        bucket = self._failures[email]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        bucket.append(now)
        if len(bucket) >= self.max_failures:
            self._locked_until[email] = now + self.lockout_seconds
            bucket.clear()

    def record_success(self, email: str) -> None:
        self._failures.pop(email, None)
        self._locked_until.pop(email, None)


rate_limiter = SlidingWindowLimiter()
login_tracker = LoginAttemptTracker()

# Revoked JWT IDs (jti -> exp epoch) for immediate single-session logout revocation
_revoked_jtis: dict[str, float] = {}


def revoke_token_jti(jti: str | None, exp_ts: int | float | None) -> None:
    """Record a JWT ID as revoked until its natural expiration."""
    now = time.time()
    expired = [key for key, exp in _revoked_jtis.items() if exp <= now]
    for key in expired:
        _revoked_jtis.pop(key, None)
    if jti:
        _revoked_jtis[jti] = float(exp_ts or (now + 86400))


def get_client_ip(request: Request) -> str:
    """Resolve client IP without blindly trusting spoofable proxy headers unless local."""
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


# ---------------------------------------------------------------------------
# Password Hashing & JWT Lifecycle
# ---------------------------------------------------------------------------

def hash_password(password: str) -> str:
    """Hash a password with stdlib scrypt and a unique random salt."""
    salt = secrets.token_bytes(SALT_BYTES)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
    )
    salt_b64 = base64.b64encode(salt).decode("ascii")
    hash_b64 = base64.b64encode(derived).decode("ascii")
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt_b64}${hash_b64}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored scrypt hash in constant time."""
    try:
        scheme, n_str, r_str, p_str, salt_b64, expected_b64 = stored_hash.split("$", 5)
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64.encode("ascii"))
        expected = base64.b64decode(expected_b64.encode("ascii"))
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_str),
            r=int(r_str),
            p=int(p_str),
        )
        return hmac.compare_digest(derived, expected)
    except (ValueError, TypeError):
        return False


def create_access_token(user_id: str, email: str, token_version: int = 1) -> str:
    """Create a signed JWT token with explicit expiration, jti, and token_version."""
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=settings.jwt_expire_minutes)
    payload: dict[str, Any] = {
        "sub": user_id,
        "email": email,
        "tv": token_version,
        "jti": secrets.token_urlsafe(16),
        "iat": int(now.timestamp()),
        "exp": int(expires.timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT access token."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "exp"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please sign in again.",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
        ) from exc

    jti = payload.get("jti")
    if isinstance(jti, str) and jti in _revoked_jtis and _revoked_jtis[jti] > time.time():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has been signed out. Please sign in again.",
        )
    return payload


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncDatabase = Depends(get_database),
) -> dict[str, Any]:
    """FastAPI dependency returning the authenticated user document from MongoDB."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please sign in.",
        )
    payload = decode_access_token(credentials.credentials)
    user_id_str = payload.get("sub")
    if not isinstance(user_id_str, str) or not ObjectId.is_valid(user_id_str):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication subject.",
        )
    user = await db.users.find_one({"_id": ObjectId(user_id_str)})
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account no longer exists.",
        )

    expected_tv = int(user.get("token_version", 1))
    token_tv = int(payload.get("tv", 1))
    if token_tv != expected_tv:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session invalidated. Please sign in again.",
        )
    return user
