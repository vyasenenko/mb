"""Deterministic authentication resolver."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.auth_context import RequestContext, actor_type_for_role
from app.core.dev_auth import resolve_dev_context
from app.core.errors import AppError
from app.models.identity import OrganizationMembership, User
from app.services.tokens import decode_access_token


async def resolve_auth_context(
    session: AsyncSession,
    authorization: str | None,
    organization_id_header: str | None,
    correlation_id: UUID,
) -> RequestContext:
    if not authorization or not authorization.startswith("Bearer "):
        raise AppError(
            code="auth.credentials_invalid",
            message="Missing or invalid Authorization header.",
            http_status=401,
        )

    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise AppError(
            code="auth.credentials_invalid",
            message="Missing or invalid Authorization header.",
            http_status=401,
        )

    dev_prefix = f"{settings.dev_auth_token_prefix}:"
    if settings.dev_auth_enabled and token.startswith(dev_prefix):
        return await resolve_dev_context(
            session, authorization, organization_id_header, correlation_id
        )

    payload = decode_access_token(token)
    try:
        user_id = UUID(payload["sub"])
        org_id = UUID(payload["org_id"])
        session_id = UUID(payload["sid"])
        role_claim = payload["role"]
    except (KeyError, ValueError) as exc:
        raise AppError(
            code="auth.credentials_invalid",
            message="Invalid access token claims.",
            http_status=401,
        ) from exc

    user_result = await session.execute(select(User).where(User.id == user_id))
    user = user_result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise AppError(
            code="auth.credentials_invalid",
            message="User not found or inactive.",
            http_status=401,
        )

    membership_result = await session.execute(
        select(OrganizationMembership).where(
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.organization_id == org_id,
            OrganizationMembership.is_active.is_(True),
        )
    )
    membership = membership_result.scalar_one_or_none()
    if membership is None:
        raise AppError(
            code="auth.organization_forbidden",
            message="No active organization membership.",
            http_status=403,
        )

    if membership.role != role_claim:
        raise AppError(
            code="auth.credentials_invalid",
            message="Token role does not match membership.",
            http_status=401,
        )

    return RequestContext(
        user_id=user_id,
        organization_id=org_id,
        role=membership.role,
        actor_type=actor_type_for_role(membership.role),
        session_id=session_id,
        correlation_id=correlation_id,
    )
