"""
JARVIS Multi-User Authentication & Rate Limiting Service
Provides secure registration, PBKDF2-HMAC-SHA256 password hashing,
token-based session management, and per-user rate limiting.
"""

import hashlib
import hmac
import secrets
import datetime
import time
from collections import defaultdict
from typing import Dict, Any, Optional, Tuple, List

from database.db_manager import db
from utils.logger import logger


class RateLimiter:
    """In-memory sliding-window rate limiter per user."""

    def __init__(self, max_requests: int = 30, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: Dict[str, List[float]] = defaultdict(list)

    def allow(self, key: str) -> Tuple[bool, int]:
        """Returns (allowed, retry_after_seconds)."""
        now = time.time()
        cutoff = now - self.window_seconds
        recent = [t for t in self._hits[key] if t > cutoff]
        self._hits[key] = recent
        if len(recent) >= self.max_requests:
            retry_after = max(1, int(self.window_seconds - (now - recent[0])))
            return False, retry_after
        recent.append(now)
        return True, 0


class AuthService:
    """Handles user accounts, password verification, and session tokens."""

    SESSION_TTL_HOURS = 24 * 7  # 7 days

    def __init__(self, db_manager=None):
        self.db = db_manager or db
        self.rate_limiter = RateLimiter(max_requests=30, window_seconds=60)

    @staticmethod
    def _hash_password(password: str, salt: Optional[str] = None) -> Tuple[str, str]:
        salt = salt or secrets.token_hex(16)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
        return dk.hex(), salt

    def register(self, username: str, password: str, email: Optional[str] = None) -> Dict[str, Any]:
        username = (username or "").strip()
        if len(username) < 3 or len(username) > 32:
            return {"success": False, "message": "Username must be between 3 and 32 characters."}
        if not password or len(password) < 6:
            return {"success": False, "message": "Password must be at least 6 characters."}

        pw_hash, salt = self._hash_password(password)
        user_id = self.db.create_user(username=username, email=email, password_hash=pw_hash, salt=salt)
        if not user_id:
            return {"success": False, "message": "Username or email is already registered."}

        token = self._issue_session(user_id)
        logger.info(f"Registered new user: {username}")
        return {
            "success": True,
            "user": {"id": user_id, "username": username, "email": email},
            "token": token,
        }

    def login(self, username: str, password: str) -> Dict[str, Any]:
        username = (username or "").strip()
        user = self.db.get_user_by_username(username)
        if not user:
            return {"success": False, "message": "Invalid username or password."}

        computed_hash, _ = self._hash_password(password or "", salt=user["salt"])
        if not hmac.compare_digest(computed_hash, user["password_hash"]):
            return {"success": False, "message": "Invalid username or password."}

        token = self._issue_session(user["id"])
        logger.info(f"User logged in: {username}")
        return {
            "success": True,
            "user": {"id": user["id"], "username": user["username"], "email": user.get("email")},
            "token": token,
        }

    def _issue_session(self, user_id: str) -> str:
        token = secrets.token_urlsafe(32)
        expires_at = (datetime.datetime.now() + datetime.timedelta(hours=self.SESSION_TTL_HOURS)).isoformat()
        self.db.create_session(token=token, user_id=user_id, expires_at=expires_at)
        return token

    def verify_token(self, token: Optional[str]) -> Optional[Dict[str, Any]]:
        if not token:
            return None
        sess = self.db.get_session(token)
        if not sess:
            return None
        try:
            exp = datetime.datetime.fromisoformat(sess["expires_at"])
            if datetime.datetime.now() > exp:
                self.db.delete_session(token)
                return None
        except Exception:
            return None
        return self.db.get_user_by_id(sess["user_id"])

    def logout(self, token: str) -> bool:
        return self.db.delete_session(token)


auth_service = AuthService()
