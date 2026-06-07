"""Organization administration endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_context import RequestContext
from app.core.permissions import require_permission
from app.core.rate_limit import client_ip_for_rate_limit
from app.core.security import hash_secret
from app.db.session import get_session
from app.schemas.auth import (
    AttachMemberRequest,
    CreateInvitationRequest,
    InvitationResponse,
    MemberResponse,
    OrganizationResponse,
    OrganizationUpdateRequest,
    UpdateMembershipRequest,
)
from app.services.membership_admin import (
    attach_existing_member,
    create_invitation,
    get_current_organization,
    list_members,
    update_current_organization,
    update_membership,
)

router = APIRouter(prefix="/organizations", tags=["organizations"])


def _ip_hash(request: Request) -> str:
    return hash_secret(client_ip_for_rate_limit(request))


def _user_agent(request: Request) -> str | None:
    ua = request.headers.get("User-Agent")
    return ua[:512] if ua else None


@router.get("/current", response_model=OrganizationResponse)
async def get_organization_current(
    ctx: RequestContext = Depends(require_permission("org.read")),
    session: AsyncSession = Depends(get_session),
) -> OrganizationResponse:
    org = await get_current_organization(session, ctx)
    return OrganizationResponse.model_validate(org, from_attributes=True)


@router.patch("/current", response_model=OrganizationResponse)
async def patch_organization_current(
    payload: OrganizationUpdateRequest,
    request: Request,
    ctx: RequestContext = Depends(require_permission("org.update")),
    session: AsyncSession = Depends(get_session),
) -> OrganizationResponse:
    async with session.begin():
        org = await update_current_organization(
            session,
            ctx,
            name=payload.name,
            timezone=payload.timezone,
            default_locale=payload.default_locale,
            settings=payload.settings,
            ip_hash=_ip_hash(request),
            user_agent=_user_agent(request),
        )
    return OrganizationResponse.model_validate(org, from_attributes=True)


@router.get("/current/members", response_model=list[MemberResponse])
async def get_organization_members(
    ctx: RequestContext = Depends(require_permission("membership.read")),
    session: AsyncSession = Depends(get_session),
) -> list[MemberResponse]:
    members = await list_members(session, ctx)
    return [MemberResponse.model_validate(m) for m in members]


@router.post("/current/members", response_model=MemberResponse, status_code=201)
async def post_organization_member(
    payload: AttachMemberRequest,
    request: Request,
    ctx: RequestContext = Depends(require_permission("membership.manage")),
    session: AsyncSession = Depends(get_session),
) -> MemberResponse:
    async with session.begin():
        membership, user = await attach_existing_member(
            session,
            ctx,
            email=payload.email,
            role=payload.role,
            ip_hash=_ip_hash(request),
            user_agent=_user_agent(request),
        )
    return MemberResponse(
        membership_id=membership.id,
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=membership.role,
        is_active=membership.is_active,
    )


@router.post("/current/invitations", response_model=InvitationResponse, status_code=201)
async def post_organization_invitation(
    payload: CreateInvitationRequest,
    request: Request,
    ctx: RequestContext = Depends(require_permission("invitation.create")),
    session: AsyncSession = Depends(get_session),
) -> InvitationResponse:
    async with session.begin():
        invitation = await create_invitation(
            session,
            ctx,
            email=payload.email,
            role=payload.role,
            ip_hash=_ip_hash(request),
            user_agent=_user_agent(request),
        )
    return InvitationResponse.model_validate(invitation)


@router.patch("/current/members/{membership_id}", response_model=MemberResponse)
async def patch_organization_member(
    membership_id: UUID,
    payload: UpdateMembershipRequest,
    request: Request,
    ctx: RequestContext = Depends(require_permission("membership.manage")),
    session: AsyncSession = Depends(get_session),
) -> MemberResponse:
    async with session.begin():
        membership, user = await update_membership(
            session,
            ctx,
            membership_id=membership_id,
            role=payload.role,
            is_active=payload.is_active,
            ip_hash=_ip_hash(request),
            user_agent=_user_agent(request),
        )
    return MemberResponse(
        membership_id=membership.id,
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=membership.role,
        is_active=membership.is_active,
    )
