"""Current user endpoint."""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_context import RequestContext
from app.core.dependencies import get_request_context
from app.core.errors import AppError
from app.db.session import get_auth_session
from app.models.identity import Organization, OrganizationMembership, User
from app.schemas.auth import MembershipSummary, MeResponse
from app.services.membership_admin import permissions_for_role

router = APIRouter(tags=["me"])


@router.get("/me", response_model=MeResponse)
async def get_me(
    ctx: RequestContext = Depends(get_request_context),
    session: AsyncSession = Depends(get_auth_session),
) -> MeResponse:
    user_result = await session.execute(select(User).where(User.id == ctx.user_id))
    user = user_result.scalar_one_or_none()
    if user is None:
        raise AppError(
            code="auth.credentials_invalid",
            message="User not found.",
            http_status=401,
        )

    memberships_result = await session.execute(
        select(OrganizationMembership, Organization)
        .join(Organization, Organization.id == OrganizationMembership.organization_id)
        .where(
            OrganizationMembership.user_id == ctx.user_id,
            OrganizationMembership.is_active.is_(True),
        )
        .order_by(Organization.name)
    )
    memberships = [
        MembershipSummary(
            organization_id=membership.organization_id,
            organization_name=org.name,
            role=membership.role,
            is_active=membership.is_active,
        )
        for membership, org in memberships_result.all()
    ]

    return MeResponse(
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
        organization_id=ctx.organization_id,
        role=ctx.role,
        session_id=ctx.session_id,
        memberships=memberships,
        permissions=permissions_for_role(ctx.role),
    )
