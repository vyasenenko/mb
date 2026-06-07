"""Authentication API schemas."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.email import NormalizedEmail


class LoginRequest(BaseModel):
    email: NormalizedEmail
    password: str = Field(min_length=1)
    organization_id: UUID | None = None


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    refresh_token: str | None = None
    user_id: UUID
    organization_id: UUID
    role: str


class RefreshRequest(BaseModel):
    refresh_token: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    refresh_token: str | None = None


class SelectOrganizationRequest(BaseModel):
    organization_id: UUID
    refresh_token: str | None = None


class AcceptInvitationRequest(BaseModel):
    token: str = Field(min_length=1)
    email: NormalizedEmail
    password: str = Field(min_length=8)
    display_name: str = Field(min_length=1, max_length=255)


class AcceptInvitationResponse(BaseModel):
    user_id: UUID
    organization_id: UUID
    membership_id: UUID
    role: str


class MembershipSummary(BaseModel):
    organization_id: UUID
    organization_name: str
    role: str
    is_active: bool


class MeResponse(BaseModel):
    user_id: UUID
    email: str
    display_name: str
    organization_id: UUID
    role: str
    session_id: UUID
    memberships: list[MembershipSummary]
    permissions: list[str]


class OrganizationResponse(BaseModel):
    id: UUID
    name: str
    slug: str
    timezone: str
    default_locale: str
    settings: dict


class OrganizationUpdateRequest(BaseModel):
    name: str | None = None
    timezone: str | None = None
    default_locale: str | None = None
    settings: dict | None = None


class MemberResponse(BaseModel):
    membership_id: UUID
    user_id: UUID
    email: str
    display_name: str
    role: str
    is_active: bool


class AttachMemberRequest(BaseModel):
    email: NormalizedEmail
    role: str


class CreateInvitationRequest(BaseModel):
    email: NormalizedEmail
    role: str


class InvitationResponse(BaseModel):
    id: UUID
    email: str
    role: str
    expires_at: datetime
    token: str | None = None


class UpdateMembershipRequest(BaseModel):
    role: str | None = None
    is_active: bool | None = None
