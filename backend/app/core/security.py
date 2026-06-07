"""Cookie and CSRF helpers for web auth sessions."""

import hashlib
import secrets

from fastapi import Response

from app.config import settings

REFRESH_COOKIE = "refresh_token"
SESSION_COOKIE = "pickup_session"
CSRF_COOKIE = "csrf_token"
SESSION_PRESENCE_VALUE = "1"
REFRESH_PATH = "/api/v1/auth"
SESSION_PATH = "/"


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def generate_opaque_token() -> str:
    return secrets.token_urlsafe(32)


def generate_csrf_pair() -> tuple[str, str]:
    plain = secrets.token_urlsafe(32)
    return plain, hash_secret(plain)


def _cookie_kwargs() -> dict[str, str | bool]:
    kwargs: dict[str, str | bool] = {
        "httponly": True,
        "secure": settings.cookie_secure,
        "samesite": "lax",
    }
    if settings.auth_cookie_domain:
        kwargs["domain"] = settings.auth_cookie_domain
    return kwargs


def set_auth_cookies(
    response: Response,
    *,
    refresh_token: str,
    csrf_token: str,
) -> None:
    base = _cookie_kwargs()
    response.set_cookie(
        key=REFRESH_COOKIE,
        value=refresh_token,
        path=REFRESH_PATH,
        max_age=settings.refresh_token_ttl_seconds,
        **base,
    )
    response.set_cookie(
        key=SESSION_COOKIE,
        value=SESSION_PRESENCE_VALUE,
        path=SESSION_PATH,
        max_age=settings.refresh_token_ttl_seconds,
        **base,
    )
    response.set_cookie(
        key=CSRF_COOKIE,
        value=csrf_token,
        path=SESSION_PATH,
        max_age=settings.refresh_token_ttl_seconds,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        domain=settings.auth_cookie_domain,
    )


def validate_csrf(session_csrf_hash: str | None, presented: str | None) -> None:
    from app.core.errors import AppError

    if session_csrf_hash is None:
        return
    if not presented or hash_secret(presented) != session_csrf_hash:
        raise AppError(
            code="auth.csrf_invalid",
            message="Invalid CSRF token.",
            http_status=403,
            clear_auth_cookies=True,
        )


def clear_auth_cookies(response: Response) -> None:
    for key, path in (
        (REFRESH_COOKIE, REFRESH_PATH),
        (SESSION_COOKIE, SESSION_PATH),
        (CSRF_COOKIE, SESSION_PATH),
    ):
        response.set_cookie(
            key=key,
            value="",
            path=path,
            max_age=0,
            httponly=key != CSRF_COOKIE,
            secure=settings.cookie_secure,
            samesite="lax",
            domain=settings.auth_cookie_domain,
        )
