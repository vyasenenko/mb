"""Provisional development authentication."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.enums import ActorType, MembershipRole
from app.core.errors import AppError
from app.models.identity import OrganizationMembership, User


@dataclass
class RequestContext:
    user_id: UUID
    organization_id: UUID
    role: str
    actor_type: str
    correlation_id: UUID


def _actor_type_for_role(role: str) -> str:
    mapping = {
        MembershipRole.DRIVER: ActorType.DRIVER,
        MembershipRole.OPERATOR: ActorType.OPERATOR,
        MembershipRole.ORGANIZATION_ADMIN: ActorType.ORGANIZATION_ADMIN,
        MembershipRole.AUDITOR: ActorType.AUDITOR,
    }
    return mapping.get(role, ActorType.OPERATOR)


async def resolve_dev_context(
    session: AsyncSession,
    authorization: str | None,
    organization_id_header: str | None,
    correlation_id: UUID,
) -> RequestContext:
    if not settings.dev_auth_enabled:
        raise AppError(
            code="auth.dev_disabled",
            message="Development authentication is not enabled.",
            http_status=401,
        )

    if not authorization or not authorization.startswith("Bearer "):
        raise AppError(
            code="auth.dev_credentials_invalid",
            message="Missing or invalid Authorization header.",
            http_status=401,
        )

    token = authorization.removeprefix("Bearer ").strip()
    prefix = f"{settings.dev_auth_token_prefix}:"
    if not token.startswith(prefix):
        raise AppError(
            code="auth.dev_credentials_invalid",
            message="Invalid development token format.",
            http_status=401,
        )

    email = token.removeprefix(prefix).strip().lower()
    if not email:
        raise AppError(
            code="auth.dev_credentials_invalid",
            message="Invalid development token format.",
            http_status=401,
        )

    result = await session.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise AppError(
            code="auth.dev_credentials_invalid",
            message="Invalid development credentials.",
            http_status=401,
        )

    memberships_result = await session.execute(
        select(OrganizationMembership).where(
            OrganizationMembership.user_id == user.id,
            OrganizationMembership.is_active.is_(True),
        )
    )
    memberships = list(memberships_result.scalars().all())
    if not memberships:
        raise AppError(
            code="auth.organization_forbidden",
            message="No active organization membership.",
            http_status=403,
        )

    if organization_id_header:
        try:
            org_id = UUID(organization_id_header)
        except ValueError as exc:
            raise AppError(
                code="auth.organization_forbidden",
                message="Invalid X-Organization-Id header.",
                http_status=403,
            ) from exc
    elif len(memberships) == 1:
        org_id = memberships[0].organization_id
    else:
        raise AppError(
            code="auth.organization_forbidden",
            message="X-Organization-Id header is required.",
            http_status=403,
        )

    membership = next((m for m in memberships if m.organization_id == org_id), None)
    if membership is None:
        raise AppError(
            code="auth.organization_forbidden",
            message="Organization membership not found.",
            http_status=403,
        )

    return RequestContext(
        user_id=user.id,
        organization_id=org_id,
        role=membership.role,
        actor_type=_actor_type_for_role(membership.role),
        correlation_id=correlation_id,
    )
