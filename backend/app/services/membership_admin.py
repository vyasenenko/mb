"""Organization membership and invitation administration."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.auth_context import RequestContext
from app.core.enums import MembershipRole
from app.core.errors import AppError
from app.core.permissions import PERMISSION_MATRIX, has_permission
from app.core.security import generate_opaque_token, hash_secret
from app.models.auth import OrganizationInvitation
from app.models.identity import Organization, OrganizationMembership, User
from app.services.auth_audit import record_auth_audit


def validate_membership_role(role: str) -> str:
    allowed = {member.value for member in MembershipRole}
    if role not in allowed:
        raise AppError(
            code="membership.invalid_role",
            message="Invalid membership role.",
            http_status=422,
            details={"allowed_roles": sorted(allowed)},
        )
    return role


async def _count_active_admins(db: AsyncSession, organization_id: uuid.UUID) -> int:
    result = await db.execute(
        select(func.count())
        .select_from(OrganizationMembership)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.is_active.is_(True),
            OrganizationMembership.role == MembershipRole.ORGANIZATION_ADMIN,
        )
    )
    return int(result.scalar_one())


async def _ensure_not_last_active_admin(
    db: AsyncSession,
    membership: OrganizationMembership,
    *,
    role: str | None,
    is_active: bool | None,
) -> None:
    if membership.role != MembershipRole.ORGANIZATION_ADMIN:
        return
    demoting = role is not None and role != MembershipRole.ORGANIZATION_ADMIN
    deactivating = is_active is False
    if not demoting and not deactivating:
        return
    admin_count = await _count_active_admins(db, membership.organization_id)
    if admin_count <= 1:
        raise AppError(
            code="membership.last_admin_guard",
            message="Cannot remove or demote the last active organization admin.",
            http_status=409,
        )


async def get_current_organization(db: AsyncSession, ctx: RequestContext) -> Organization:
    result = await db.execute(select(Organization).where(Organization.id == ctx.organization_id))
    org = result.scalar_one_or_none()
    if org is None:
        raise AppError(
            code="org.not_found",
            message="Organization not found.",
            http_status=404,
        )
    return org


async def update_current_organization(
    db: AsyncSession,
    ctx: RequestContext,
    *,
    name: str | None,
    timezone: str | None,
    default_locale: str | None,
    settings: dict[str, Any] | None,
    ip_hash: str | None,
    user_agent: str | None,
) -> Organization:
    org = await get_current_organization(db, ctx)
    if name is not None:
        org.name = name
    if timezone is not None:
        org.timezone = timezone
    if default_locale is not None:
        org.default_locale = default_locale
    if settings is not None:
        merged = dict(org.settings or {})
        merged.update(settings)
        org.settings = merged
    await db.flush()
    await record_auth_audit(
        db,
        event_type="membership.organization.updated",
        organization_id=org.id,
        user_id=ctx.user_id,
        ip_hash=ip_hash,
        user_agent=user_agent,
    )
    return org


async def list_members(db: AsyncSession, ctx: RequestContext) -> list[dict[str, Any]]:
    result = await db.execute(
        select(OrganizationMembership, User)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(OrganizationMembership.organization_id == ctx.organization_id)
        .order_by(User.email)
    )
    rows = result.all()
    return [
        {
            "membership_id": membership.id,
            "user_id": user.id,
            "email": user.email,
            "display_name": user.display_name,
            "role": membership.role,
            "is_active": membership.is_active,
        }
        for membership, user in rows
    ]


async def attach_existing_member(
    db: AsyncSession,
    ctx: RequestContext,
    *,
    email: str,
    role: str,
    ip_hash: str | None,
    user_agent: str | None,
) -> tuple[OrganizationMembership, User]:
    role = validate_membership_role(role)
    user_result = await db.execute(select(User).where(User.email == email.lower()))
    user = user_result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise AppError(
            code="membership.user_not_found",
            message="Existing user not found or inactive.",
            http_status=404,
        )

    existing = await db.execute(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == ctx.organization_id,
            OrganizationMembership.user_id == user.id,
        )
    )
    membership = existing.scalar_one_or_none()
    if membership is not None:
        raise AppError(
            code="membership.already_exists",
            message="User is already a member of this organization.",
            http_status=409,
        )

    membership = OrganizationMembership(
        id=uuid.uuid4(),
        organization_id=ctx.organization_id,
        user_id=user.id,
        role=role,
        is_active=True,
    )
    db.add(membership)
    await db.flush()
    await record_auth_audit(
        db,
        event_type="membership.created",
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        ip_hash=ip_hash,
        user_agent=user_agent,
        metadata={
            "target_user_id": str(user.id),
            "role": role,
            "email_hash": hash_secret(email.lower()),
        },
    )
    return membership, user


async def create_invitation(
    db: AsyncSession,
    ctx: RequestContext,
    *,
    email: str,
    role: str,
    ip_hash: str | None,
    user_agent: str | None,
) -> dict[str, Any]:
    role = validate_membership_role(role)
    token = generate_opaque_token()
    invitation = OrganizationInvitation(
        id=uuid.uuid4(),
        organization_id=ctx.organization_id,
        email=email.lower(),
        role=role,
        token_hash=hash_secret(token),
        expires_at=datetime.now(tz=UTC) + timedelta(days=7),
        invited_by_user_id=ctx.user_id,
    )
    db.add(invitation)
    await db.flush()
    await record_auth_audit(
        db,
        event_type="invitation.created",
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        ip_hash=ip_hash,
        user_agent=user_agent,
        metadata={"email_hash": hash_secret(email.lower()), "role": role},
    )
    payload: dict[str, Any] = {
        "id": invitation.id,
        "email": invitation.email,
        "role": invitation.role,
        "expires_at": invitation.expires_at,
    }
    if settings.invitation_token_disclosure_enabled:
        payload["token"] = token
    return payload


async def update_membership(
    db: AsyncSession,
    ctx: RequestContext,
    *,
    membership_id: uuid.UUID,
    role: str | None,
    is_active: bool | None,
    ip_hash: str | None,
    user_agent: str | None,
) -> tuple[OrganizationMembership, User]:
    if role is not None:
        role = validate_membership_role(role)

    result = await db.execute(
        select(OrganizationMembership, User)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(
            OrganizationMembership.id == membership_id,
            OrganizationMembership.organization_id == ctx.organization_id,
        )
    )
    row = result.one_or_none()
    if row is None:
        raise AppError(
            code="membership.not_found",
            message="Membership not found.",
            http_status=404,
        )
    membership, user = row
    await _ensure_not_last_active_admin(db, membership, role=role, is_active=is_active)
    if role is not None:
        membership.role = role
    if is_active is not None:
        membership.is_active = is_active
    await db.flush()
    try:
        await record_auth_audit(
            db,
            event_type="membership.updated",
            organization_id=ctx.organization_id,
            user_id=ctx.user_id,
            ip_hash=ip_hash,
            user_agent=user_agent,
            metadata={"membership_id": str(membership_id)},
        )
    except Exception as exc:
        raise AppError(
            code="internal.audit_failed",
            message="Failed to persist audit event.",
            http_status=500,
        ) from exc
    return membership, user


def permissions_for_role(role: str) -> list[str]:
    return sorted(
        permission for permission in PERMISSION_MATRIX if has_permission(role, permission)
    )
