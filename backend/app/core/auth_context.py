"""Authenticated request context."""

from dataclasses import dataclass
from uuid import UUID

from app.core.enums import ActorType, MembershipRole

# Sentinel session id for dev-auth requests (no refresh session row).
DEV_SESSION_ID = UUID(int=0)


@dataclass
class RequestContext:
    user_id: UUID
    organization_id: UUID
    role: str
    actor_type: str
    session_id: UUID
    correlation_id: UUID


def actor_type_for_role(role: str) -> str:
    mapping = {
        MembershipRole.DRIVER: ActorType.DRIVER,
        MembershipRole.OPERATOR: ActorType.OPERATOR,
        MembershipRole.ORGANIZATION_ADMIN: ActorType.ORGANIZATION_ADMIN,
        MembershipRole.AUDITOR: ActorType.AUDITOR,
    }
    return mapping.get(role, ActorType.OPERATOR)
