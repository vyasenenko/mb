"""JWT access tokens and refresh session rotation."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

import asyncpg
import jwt
from jwt.exceptions import ExpiredSignatureError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.errors import AppError
from app.core.security import (
    generate_csrf_pair,
    generate_opaque_token,
    hash_secret,
    validate_csrf,
)
from app.db.session import postgres_dsn
from app.models.auth import AuthRefreshSession
from app.models.identity import OrganizationMembership, User

JWT_ALGORITHM = "HS256"


def _now_utc() -> datetime:
    return datetime.now(tz=UTC)


def _access_expiry(now: datetime | None = None) -> datetime:
    base = now or _now_utc()
    return base + timedelta(seconds=settings.access_token_ttl_seconds)


def create_access_token(
    *,
    user_id: uuid.UUID,
    organization_id: uuid.UUID,
    role: str,
    session_id: uuid.UUID,
) -> str:
    now = _now_utc()
    payload = {
        "sub": str(user_id),
        "org_id": str(organization_id),
        "role": role,
        "sid": str(session_id),
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(_access_expiry(now).timestamp()),
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "typ": "access",
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[JWT_ALGORITHM],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            leeway=settings.jwt_clock_skew_seconds,
            options={
                "require": [
                    "sub",
                    "org_id",
                    "role",
                    "sid",
                    "jti",
                    "iat",
                    "exp",
                    "iss",
                    "aud",
                    "typ",
                ],
            },
        )
    except ExpiredSignatureError as exc:
        raise AppError(
            code="auth.access_token_expired",
            message="Access token has expired.",
            http_status=401,
        ) from exc
    except jwt.PyJWTError as exc:
        raise AppError(
            code="auth.credentials_invalid",
            message="Invalid access token.",
            http_status=401,
        ) from exc
    if payload.get("typ") != "access":
        raise AppError(
            code="auth.credentials_invalid",
            message="Invalid token type.",
            http_status=401,
        )
    return payload


@dataclass
class RotationResult:
    session: AuthRefreshSession
    refresh_token: str
    csrf_token: str | None
    access_token: str


class RefreshOutcomeKind(StrEnum):
    ROTATED = "rotated"
    ALREADY_ROTATED = "already_rotated"
    REUSE_REVOKED = "reuse_revoked"
    INVALID = "invalid"


@dataclass
class RefreshOutcome:
    kind: RefreshOutcomeKind
    rotation: RotationResult | None = None
    client_platform: str | None = None


async def _load_active_membership(
    session: AsyncSession, user_id: uuid.UUID, organization_id: uuid.UUID
) -> OrganizationMembership:
    result = await session.execute(
        select(OrganizationMembership).where(
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.is_active.is_(True),
        )
    )
    membership = result.scalar_one_or_none()
    if membership is None:
        raise AppError(
            code="auth.organization_forbidden",
            message="No active organization membership.",
            http_status=403,
        )
    return membership


async def refresh_role_from_membership(
    db: AsyncSession, refresh_row: AuthRefreshSession
) -> OrganizationMembership:
    membership = await _load_active_membership(db, refresh_row.user_id, refresh_row.organization_id)
    refresh_row.membership_id = membership.id
    refresh_row.role = membership.role
    return membership


async def create_refresh_session(
    db: AsyncSession,
    *,
    user: User,
    membership: OrganizationMembership,
    client_platform: str,
    ip_hash: str | None,
    user_agent: str | None,
) -> RotationResult:
    refresh_token = generate_opaque_token()
    csrf_plain: str | None = None
    csrf_hash: str | None = None
    if client_platform == "web":
        csrf_plain, csrf_hash = generate_csrf_pair()

    now = _now_utc()
    family_id = uuid.uuid4()
    row = AuthRefreshSession(
        id=uuid.uuid4(),
        user_id=user.id,
        organization_id=membership.organization_id,
        membership_id=membership.id,
        role=membership.role,
        family_id=family_id,
        client_platform=client_platform,
        token_hash=hash_secret(refresh_token),
        csrf_token_hash=csrf_hash,
        expires_at=now + timedelta(seconds=settings.refresh_token_ttl_seconds),
        last_used_at=now,
        ip_hash=ip_hash,
        user_agent=user_agent,
    )
    db.add(row)
    await db.flush()
    access = create_access_token(
        user_id=user.id,
        organization_id=membership.organization_id,
        role=membership.role,
        session_id=row.id,
    )
    return RotationResult(
        session=row,
        refresh_token=refresh_token,
        csrf_token=csrf_plain,
        access_token=access,
    )


def _within_grace(revoked_at: datetime) -> bool:
    return (_now_utc() - revoked_at).total_seconds() <= settings.refresh_reuse_grace_seconds


async def _revoke_family(db: AsyncSession, family_id: uuid.UUID) -> None:
    now = _now_utc()
    await db.execute(
        update(AuthRefreshSession)
        .where(
            AuthRefreshSession.family_id == family_id,
            AuthRefreshSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )


async def commit_refresh_reuse_revocation(
    *,
    family_id: uuid.UUID,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
) -> None:
    """Revoke the refresh family in a committed transaction independent of the caller."""
    now = _now_utc()
    conn = await asyncpg.connect(postgres_dsn())
    try:
        async with conn.transaction():
            await conn.execute(
                """
                UPDATE auth_refresh_sessions
                SET revoked_at = $1
                WHERE family_id = $2 AND revoked_at IS NULL
                """,
                now,
                family_id,
            )
            await conn.execute(
                """
                INSERT INTO auth_audit_events (
                    id, organization_id, user_id, event_type, metadata
                )
                VALUES ($1, $2, $3, $4, $5::jsonb)
                """,
                uuid.uuid4(),
                organization_id,
                user_id,
                "auth.refresh.reuse_detected",
                json.dumps({"family_id": str(family_id)}),
            )
    finally:
        await conn.close()


async def _create_successor(
    db: AsyncSession,
    predecessor: AuthRefreshSession,
) -> tuple[AuthRefreshSession, str, str | None]:
    refresh_token = generate_opaque_token()
    csrf_plain: str | None = None
    csrf_hash: str | None = None
    if predecessor.client_platform == "web":
        csrf_plain, csrf_hash = generate_csrf_pair()

    now = _now_utc()
    successor = AuthRefreshSession(
        id=uuid.uuid4(),
        user_id=predecessor.user_id,
        organization_id=predecessor.organization_id,
        membership_id=predecessor.membership_id,
        role=predecessor.role,
        family_id=predecessor.family_id,
        client_platform=predecessor.client_platform,
        token_hash=hash_secret(refresh_token),
        csrf_token_hash=csrf_hash,
        expires_at=now + timedelta(seconds=settings.refresh_token_ttl_seconds),
        last_used_at=now,
        ip_hash=predecessor.ip_hash,
        user_agent=predecessor.user_agent,
    )
    db.add(successor)
    await db.flush()
    return successor, refresh_token, csrf_plain


async def rotate_refresh_session(
    db: AsyncSession,
    presented_token: str,
    *,
    csrf_token: str | None = None,
) -> RefreshOutcome:
    presented_hash = hash_secret(presented_token)
    now = _now_utc()

    result = await db.execute(
        select(AuthRefreshSession)
        .where(AuthRefreshSession.token_hash == presented_hash)
        .with_for_update()
    )
    row = result.scalar_one_or_none()

    if row and row.revoked_at is None and row.expires_at > now:
        if row.client_platform == "web":
            validate_csrf(row.csrf_token_hash, csrf_token)
        membership = await refresh_role_from_membership(db, row)
        successor, refresh_token, csrf_plain = await _create_successor(db, row)
        row.revoked_at = now
        row.replaced_by_id = successor.id
        row.last_used_at = now
        access = create_access_token(
            user_id=row.user_id,
            organization_id=row.organization_id,
            role=membership.role,
            session_id=successor.id,
        )
        return RefreshOutcome(
            kind=RefreshOutcomeKind.ROTATED,
            rotation=RotationResult(
                session=successor,
                refresh_token=refresh_token,
                csrf_token=csrf_plain,
                access_token=access,
            ),
            client_platform=row.client_platform,
        )

    if row and row.revoked_at and row.replaced_by_id and _within_grace(row.revoked_at):
        return RefreshOutcome(
            kind=RefreshOutcomeKind.ALREADY_ROTATED,
            client_platform=row.client_platform,
        )

    if row and row.revoked_at:
        await commit_refresh_reuse_revocation(
            family_id=row.family_id,
            organization_id=row.organization_id,
            user_id=row.user_id,
        )
        return RefreshOutcome(
            kind=RefreshOutcomeKind.REUSE_REVOKED,
            client_platform=row.client_platform,
        )

    return RefreshOutcome(
        kind=RefreshOutcomeKind.INVALID,
        client_platform=row.client_platform if row else None,
    )


async def load_session_for_update(db: AsyncSession, presented_token: str) -> AuthRefreshSession:
    presented_hash = hash_secret(presented_token)
    now = _now_utc()
    result = await db.execute(
        select(AuthRefreshSession)
        .where(AuthRefreshSession.token_hash == presented_hash)
        .with_for_update()
    )
    row = result.scalar_one_or_none()
    if row is None or row.revoked_at is not None or row.expires_at <= now:
        raise AppError(
            code="auth.refresh_invalid",
            message="Invalid or expired refresh session.",
            http_status=401,
        )
    return row


async def load_session_for_logout(
    db: AsyncSession, presented_token: str
) -> AuthRefreshSession | None:
    presented_hash = hash_secret(presented_token)
    result = await db.execute(
        select(AuthRefreshSession)
        .where(AuthRefreshSession.token_hash == presented_hash)
        .with_for_update()
    )
    return result.scalar_one_or_none()


async def revoke_session(db: AsyncSession, row: AuthRefreshSession) -> None:
    if row.revoked_at is None:
        row.revoked_at = _now_utc()
