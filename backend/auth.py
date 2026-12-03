"""Optional personal access gate for public HTTPS deployments (e.g. HF Spaces)."""

from __future__ import annotations

import hashlib
import hmac

from fastapi import Request

SESSION_COOKIE_NAME = "koriloop_session"
_SESSION_PURPOSE = b"koriloop-access-session-v1"

PUBLIC_API_PATHS: frozenset[str] = frozenset(
    {
        "/api/health",
        "/api/auth/status",
        "/api/auth/login",
        "/api/auth/logout",
    }
)


def make_session_cookie_value(access_token: str) -> str:
    """Derive a deterministic HMAC-SHA256 session value from the configured access token."""
    return hmac.new(access_token.encode("utf-8"), _SESSION_PURPOSE, hashlib.sha256).hexdigest()


def is_request_authenticated(request: Request, access_token: str) -> bool:
    """Return True if access control is disabled or the request carries valid credentials."""
    expected = (access_token or "").strip()
    if not expected:
        return True

    header_token = (request.headers.get("x-access-token") or "").strip()
    if header_token and hmac.compare_digest(header_token, expected):
        return True

    cookie_val = (request.cookies.get(SESSION_COOKIE_NAME) or "").strip()
    if cookie_val:
        expected_cookie = make_session_cookie_value(expected)
        if hmac.compare_digest(cookie_val, expected_cookie):
            return True

    return False


def is_https_request(request: Request) -> bool:
    """Detect whether the client connected via HTTPS (including reverse proxies like HF Spaces)."""
    forwarded = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if forwarded == "https":
        return True
    return request.url.scheme == "https"
