"""Authentication endpoints."""

from fastapi import APIRouter, Body, Cookie, Depends, Header, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.rate_limit import client_ip_for_rate_limit
from app.core.security import (
    REFRESH_COOKIE,
    clear_auth_cookies,
    hash_secret,
    set_auth_cookies,
)
from app.db.session import get_session
from app.schemas.auth import (
    AcceptInvitationRequest,
    AcceptInvitationResponse,
    LoginRequest,
    LoginResponse,
    RefreshRequest,
    SelectOrganizationRequest,
    TokenResponse,
)
from app.services.auth_service import (
    accept_invitation_public,
    login,
    logout,
    refresh,
    resolve_refresh_credential,
    select_organization,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _ip_hash(request: Request) -> str:
    return hash_secret(client_ip_for_rate_limit(request))


def _user_agent(request: Request) -> str | None:
    ua = request.headers.get("User-Agent")
    return ua[:512] if ua else None


def _apply_web_tokens(response: Response, refresh_token: str, csrf_token: str | None) -> None:
    if csrf_token:
        set_auth_cookies(response, refresh_token=refresh_token, csrf_token=csrf_token)


def _auth_error(exc: AppError, *, platform: str | None = None) -> AppError:
    if platform == "web" and exc.http_status in (401, 403, 422):
        if exc.http_status == 409 and exc.code == "auth.refresh_already_rotated":
            return exc
        if not exc.clear_auth_cookies:
            return AppError(
                code=exc.code,
                message=exc.message,
                http_status=exc.http_status,
                details=exc.details,
                headers=exc.headers,
                clear_auth_cookies=True,
            )
    return exc


@router.post("/login", response_model=LoginResponse)
async def auth_login(
    payload: LoginRequest,
    response: Response,
    request: Request,
    session: AsyncSession = Depends(get_session),
    x_client_platform: str | None = Header(default=None, alias="X-Client-Platform"),
) -> LoginResponse:
    platform = x_client_platform if x_client_platform in ("web", "mobile") else None
    if platform is None:
        raise AppError(
            code="auth.client_platform_mismatch",
            message="X-Client-Platform must be web or mobile.",
            http_status=422,
        )
    bucket = f"login:{_ip_hash(request)}"
    try:
        async with session.begin():
            result = await login(
                session,
                email=payload.email,
                password=payload.password,
                organization_id=payload.organization_id,
                client_platform=platform,
                ip_hash=_ip_hash(request),
                user_agent=_user_agent(request),
                bucket_key=bucket,
            )
    except AppError as exc:
        raise _auth_error(exc, platform=platform) from exc
    if platform == "web" and result.csrf_token and result.refresh_token:
        _apply_web_tokens(response, result.refresh_token, result.csrf_token)
    return LoginResponse(
        access_token=result.access_token,
        refresh_token=result.refresh_token if platform == "mobile" else None,
        user_id=result.user_id,
        organization_id=result.organization_id,
        role=result.role,
    )


@router.post("/refresh", response_model=TokenResponse)
async def auth_refresh(
    response: Response,
    request: Request,
    session: AsyncSession = Depends(get_session),
    x_client_platform: str | None = Header(default=None, alias="X-Client-Platform"),
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
    refresh_cookie: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
    body: RefreshRequest | None = Body(default=None),
) -> TokenResponse:
    if x_client_platform not in ("web", "mobile"):
        raise AppError(
            code="auth.client_platform_mismatch",
            message="X-Client-Platform must be web or mobile.",
            http_status=422,
            clear_auth_cookies=True,
        )
    body_token = body.refresh_token if body else None
    try:
        refresh_token = resolve_refresh_credential(x_client_platform, refresh_cookie, body_token)
        bucket = f"refresh:{_ip_hash(request)}"
        async with session.begin():
            rotation = await refresh(
                session,
                refresh_token=refresh_token,
                csrf_token=x_csrf_token,
                ip_hash=_ip_hash(request),
                user_agent=_user_agent(request),
                bucket_key=bucket,
            )
    except AppError as exc:
        raise _auth_error(exc, platform=x_client_platform) from exc
    if x_client_platform == "web":
        _apply_web_tokens(response, rotation.refresh_token, rotation.csrf_token)
        return TokenResponse(access_token=rotation.access_token)
    return TokenResponse(
        access_token=rotation.access_token,
        refresh_token=rotation.refresh_token,
    )


@router.post("/logout", status_code=204)
async def auth_logout(
    response: Response,
    request: Request,
    session: AsyncSession = Depends(get_session),
    x_client_platform: str | None = Header(default=None, alias="X-Client-Platform"),
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
    refresh_cookie: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
    body: RefreshRequest | None = Body(default=None),
) -> None:
    if x_client_platform not in ("web", "mobile"):
        raise AppError(
            code="auth.client_platform_mismatch",
            message="X-Client-Platform must be web or mobile.",
            http_status=422,
            clear_auth_cookies=True,
        )
    body_token = body.refresh_token if body else None
    try:
        refresh_token = resolve_refresh_credential(x_client_platform, refresh_cookie, body_token)
        async with session.begin():
            await logout(
                session,
                refresh_token=refresh_token,
                csrf_token=x_csrf_token,
                ip_hash=_ip_hash(request),
                user_agent=_user_agent(request),
            )
    except AppError as exc:
        raise _auth_error(exc, platform=x_client_platform) from exc
    clear_auth_cookies(response)


@router.post("/select-organization", response_model=TokenResponse)
async def auth_select_organization(
    payload: SelectOrganizationRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    authorization: str | None = Header(default=None),
    x_client_platform: str | None = Header(default=None, alias="X-Client-Platform"),
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
    refresh_cookie: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
) -> TokenResponse:
    if not authorization or not authorization.startswith("Bearer "):
        raise AppError(
            code="auth.credentials_invalid",
            message="Authorization header required.",
            http_status=401,
            clear_auth_cookies=x_client_platform == "web",
        )
    if x_client_platform not in ("web", "mobile"):
        raise AppError(
            code="auth.client_platform_mismatch",
            message="X-Client-Platform must be web or mobile.",
            http_status=422,
            clear_auth_cookies=x_client_platform == "web",
        )
    access_token = authorization.removeprefix("Bearer ").strip()
    try:
        refresh_token = resolve_refresh_credential(
            x_client_platform, refresh_cookie, payload.refresh_token
        )
        async with session.begin():
            new_access = await select_organization(
                session,
                access_token=access_token,
                refresh_token=refresh_token,
                target_organization_id=payload.organization_id,
                csrf_token=x_csrf_token,
                ip_hash=_ip_hash(request),
                user_agent=_user_agent(request),
            )
    except AppError as exc:
        raise _auth_error(exc, platform=x_client_platform) from exc
    return TokenResponse(access_token=new_access)


@router.post("/accept-invitation", response_model=AcceptInvitationResponse)
async def auth_accept_invitation(
    payload: AcceptInvitationRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> AcceptInvitationResponse:
    bucket = f"invitation:{_ip_hash(request)}"
    async with session.begin():
        membership, user = await accept_invitation_public(
            session,
            token=payload.token,
            email=payload.email,
            password=payload.password,
            display_name=payload.display_name,
            ip_hash=_ip_hash(request),
            user_agent=_user_agent(request),
            bucket_key=bucket,
        )
    return AcceptInvitationResponse(
        user_id=user.id,
        organization_id=membership.organization_id,
        membership_id=membership.id,
        role=membership.role,
    )
