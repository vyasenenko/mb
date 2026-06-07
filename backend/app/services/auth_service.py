"""Authentication business logic."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.errors import AppError
from app.core.rate_limit import check_rate_limit_committed
from app.core.security import hash_secret, validate_csrf
from app.models.auth import OrganizationInvitation
from app.models.identity import OrganizationMembership, User
from app.services.auth_audit import record_auth_audit, record_auth_audit_best_effort
from app.services.password import hash_password, verify_password
from app.services.tokens import (
    RefreshOutcomeKind,
    RotationResult,
    create_access_token,
    create_refresh_session,
    decode_access_token,
    load_session_for_logout,
    load_session_for_update,
    revoke_session,
    rotate_refresh_session,
)


@dataclass
class LoginResult:
    access_token: str
    refresh_token: str | None
    csrf_token: str | None
    user_id: uuid.UUID
    organization_id: uuid.UUID
    role: str


def resolve_refresh_credential(
    platform: str,
    cookie_token: str | None,
    body_token: str | None,
) -> str:
    has_cookie = bool(cookie_token)
    has_body = bool(body_token)
    if has_cookie and has_body:
        raise AppError(
            code="auth.refresh_source_ambiguous",
            message="Provide refresh token via cookie or body, not both.",
            http_status=422,
        )
    if platform == "web":
        if not has_cookie:
            raise AppError(
                code="auth.refresh_invalid",
                message="Refresh cookie is required for web clients.",
                http_status=401,
                clear_auth_cookies=True,
            )
        if has_body:
            raise AppError(
                code="auth.refresh_source_ambiguous",
                message="Web clients must not send refresh_token in body.",
                http_status=422,
                clear_auth_cookies=True,
            )
        return cookie_token  # type: ignore[return-value]
    if not has_body:
        raise AppError(
            code="auth.refresh_invalid",
            message="Refresh token body is required for mobile clients.",
            http_status=401,
        )
    if has_cookie:
        raise AppError(
            code="auth.refresh_source_ambiguous",
            message="Mobile clients must not send refresh cookie.",
            http_status=422,
        )
    return body_token  # type: ignore[return-value]


def _email_hash(email: str) -> str:
    return hash_secret(email.lower())


async def _resolve_login_membership(
    db: AsyncSession, user: User, organization_id: uuid.UUID | None
) -> OrganizationMembership:
    result = await db.execute(
        select(OrganizationMembership).where(
            OrganizationMembership.user_id == user.id,
            OrganizationMembership.is_active.is_(True),
        )
    )
    memberships = list(result.scalars().all())
    if not memberships:
        raise AppError(
            code="auth.organization_forbidden",
            message="No active organization membership.",
            http_status=403,
        )
    if organization_id is None:
        if len(memberships) == 1:
            return memberships[0]
        raise AppError(
            code="auth.organization_selection_required",
            message="organization_id is required when user belongs to multiple organizations.",
            http_status=409,
        )
    membership = next((m for m in memberships if m.organization_id == organization_id), None)
    if membership is None:
        raise AppError(
            code="auth.organization_forbidden",
            message="Organization membership not found.",
            http_status=403,
        )
    return membership


async def login(
    db: AsyncSession,
    *,
    email: str,
    password: str,
    organization_id: uuid.UUID | None,
    client_platform: str,
    ip_hash: str | None,
    user_agent: str | None,
    bucket_key: str,
) -> LoginResult:
    await check_rate_limit_committed(
        bucket_key=bucket_key,
        limit=settings.auth_rate_limit_login_max,
        window_seconds=settings.auth_rate_limit_login_window_seconds,
    )

    normalized_email = email.lower()
    result = await db.execute(select(User).where(User.email == normalized_email))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active or not verify_password(password, user.password_hash):
        await record_auth_audit_best_effort(
            event_type="auth.login.failure",
            user_id=user.id if user else None,
            ip_hash=ip_hash,
            user_agent=user_agent,
            metadata={"email_hash": _email_hash(normalized_email)},
        )
        raise AppError(
            code="auth.credentials_invalid",
            message="Invalid email or password.",
            http_status=401,
        )

    membership = await _resolve_login_membership(db, user, organization_id)
    rotation = await create_refresh_session(
        db,
        user=user,
        membership=membership,
        client_platform=client_platform,
        ip_hash=ip_hash,
        user_agent=user_agent,
    )
    await record_auth_audit(
        db,
        event_type="auth.login.success",
        organization_id=membership.organization_id,
        user_id=user.id,
        ip_hash=ip_hash,
        user_agent=user_agent,
        metadata={"session_id": str(rotation.session.id)},
    )
    return LoginResult(
        access_token=rotation.access_token,
        refresh_token=rotation.refresh_token,
        csrf_token=rotation.csrf_token,
        user_id=user.id,
        organization_id=membership.organization_id,
        role=membership.role,
    )


async def refresh(
    db: AsyncSession,
    *,
    refresh_token: str,
    csrf_token: str | None,
    ip_hash: str | None,
    user_agent: str | None,
    bucket_key: str,
) -> RotationResult:
    await check_rate_limit_committed(
        bucket_key=bucket_key,
        limit=settings.auth_rate_limit_refresh_max,
        window_seconds=settings.auth_rate_limit_refresh_window_seconds,
    )
    outcome = await rotate_refresh_session(db, refresh_token, csrf_token=csrf_token)
    if outcome.kind == RefreshOutcomeKind.ALREADY_ROTATED:
        raise AppError(
            code="auth.refresh_already_rotated",
            message="Refresh token was already rotated.",
            http_status=409,
            details={"retry_after_ms": 500},
        )
    if outcome.kind == RefreshOutcomeKind.REUSE_REVOKED:
        raise AppError(
            code="auth.session_revoked",
            message="Refresh session revoked due to token reuse.",
            http_status=401,
            clear_auth_cookies=outcome.client_platform == "web",
        )
    if outcome.kind == RefreshOutcomeKind.INVALID or outcome.rotation is None:
        raise AppError(
            code="auth.refresh_invalid",
            message="Invalid refresh token.",
            http_status=401,
            clear_auth_cookies=outcome.client_platform == "web",
        )

    rotation = outcome.rotation
    await record_auth_audit(
        db,
        event_type="auth.refresh.success",
        organization_id=rotation.session.organization_id,
        user_id=rotation.session.user_id,
        ip_hash=ip_hash,
        user_agent=user_agent,
        metadata={"session_id": str(rotation.session.id)},
    )
    return rotation


async def logout(
    db: AsyncSession,
    *,
    refresh_token: str,
    csrf_token: str | None,
    ip_hash: str | None,
    user_agent: str | None,
) -> bool:
    row = await load_session_for_logout(db, refresh_token)
    if row is None:
        return False
    if row.client_platform == "web":
        validate_csrf(row.csrf_token_hash, csrf_token)
    if row.revoked_at is not None:
        return False
    await revoke_session(db, row)
    await record_auth_audit(
        db,
        event_type="auth.logout",
        organization_id=row.organization_id,
        user_id=row.user_id,
        ip_hash=ip_hash,
        user_agent=user_agent,
        metadata={"session_id": str(row.id)},
    )
    return True


async def select_organization(
    db: AsyncSession,
    *,
    access_token: str,
    refresh_token: str,
    target_organization_id: uuid.UUID,
    csrf_token: str | None,
    ip_hash: str | None,
    user_agent: str | None,
) -> str:
    payload = decode_access_token(access_token)
    user_id = uuid.UUID(payload["sub"])
    sid = uuid.UUID(payload["sid"])

    row = await load_session_for_update(db, refresh_token)
    if row.client_platform == "web":
        validate_csrf(row.csrf_token_hash, csrf_token)

    if row.id != sid or row.user_id != user_id:
        raise AppError(
            code="auth.session_mismatch",
            message="Access token session does not match refresh credential.",
            http_status=401,
            clear_auth_cookies=row.client_platform == "web",
        )

    membership_result = await db.execute(
        select(OrganizationMembership).where(
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.organization_id == target_organization_id,
            OrganizationMembership.is_active.is_(True),
        )
    )
    membership = membership_result.scalar_one_or_none()
    if membership is None:
        raise AppError(
            code="auth.organization_forbidden",
            message="Target organization membership not found.",
            http_status=403,
        )

    row.organization_id = membership.organization_id
    row.membership_id = membership.id
    row.role = membership.role
    await db.flush()

    access = create_access_token(
        user_id=user_id,
        organization_id=membership.organization_id,
        role=membership.role,
        session_id=row.id,
    )
    await record_auth_audit(
        db,
        event_type="auth.organization.selected",
        organization_id=membership.organization_id,
        user_id=user_id,
        ip_hash=ip_hash,
        user_agent=user_agent,
        metadata={"session_id": str(row.id)},
    )
    return access


async def accept_invitation_public(
    db: AsyncSession,
    *,
    token: str,
    email: str,
    password: str,
    display_name: str,
    ip_hash: str | None,
    user_agent: str | None,
    bucket_key: str,
) -> tuple[OrganizationMembership, User]:
    await check_rate_limit_committed(
        bucket_key=bucket_key,
        limit=settings.auth_rate_limit_login_max,
        window_seconds=settings.auth_rate_limit_login_window_seconds,
    )

    normalized_email = email.lower()
    token_hash = hash_secret(token)
    result = await db.execute(
        select(OrganizationInvitation).where(OrganizationInvitation.token_hash == token_hash)
    )
    invitation = result.scalar_one_or_none()
    if invitation is None or invitation.revoked_at is not None:
        raise AppError(
            code="auth.invitation_invalid",
            message="Invitation not found.",
            http_status=404,
        )
    if invitation.accepted_at is not None:
        raise AppError(
            code="auth.invitation_already_accepted",
            message="Invitation already accepted.",
            http_status=409,
        )
    if invitation.expires_at <= datetime.now(tz=UTC):
        raise AppError(
            code="auth.invitation_expired",
            message="Invitation has expired.",
            http_status=410,
        )
    if normalized_email != invitation.email.lower():
        raise AppError(
            code="auth.invitation_email_mismatch",
            message="Invitation email does not match.",
            http_status=403,
        )

    user_result = await db.execute(select(User).where(User.email == normalized_email))
    user = user_result.scalar_one_or_none()
    if user is None:
        user = User(
            id=uuid.uuid4(),
            email=normalized_email,
            display_name=display_name,
            password_hash=hash_password(password),
            is_active=True,
        )
        db.add(user)
        await db.flush()
    else:
        if not user.is_active:
            raise AppError(
                code="auth.invitation_user_inactive",
                message="User account is inactive.",
                http_status=403,
            )
        if not verify_password(password, user.password_hash):
            raise AppError(
                code="auth.credentials_invalid",
                message="Invalid password for existing user.",
                http_status=401,
            )

    existing = await db.execute(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == invitation.organization_id,
            OrganizationMembership.user_id == user.id,
        )
    )
    membership = existing.scalar_one_or_none()
    if membership is None:
        membership = OrganizationMembership(
            id=uuid.uuid4(),
            organization_id=invitation.organization_id,
            user_id=user.id,
            role=invitation.role,
            is_active=True,
        )
        db.add(membership)
    else:
        membership.role = invitation.role
        membership.is_active = True

    invitation.accepted_at = datetime.now(tz=UTC)
    await db.flush()

    await record_auth_audit(
        db,
        event_type="invitation.accepted",
        organization_id=invitation.organization_id,
        user_id=user.id,
        ip_hash=ip_hash,
        user_agent=user_agent,
        metadata={"invitation_id": str(invitation.id), "email_hash": _email_hash(normalized_email)},
    )
    return membership, user
