"""RBAC permission matrix and FastAPI dependencies."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends

from app.core.auth_context import RequestContext
from app.core.dependencies import get_request_context
from app.core.enums import MembershipRole
from app.core.errors import AppError

PERMISSION_MATRIX: dict[str, frozenset[str]] = {
    "pickup.submit": frozenset({MembershipRole.DRIVER}),
    "pickup.read": frozenset(
        {
            MembershipRole.DRIVER,
            MembershipRole.OPERATOR,
            MembershipRole.ORGANIZATION_ADMIN,
            MembershipRole.AUDITOR,
        }
    ),
    "org.read": frozenset(
        {
            MembershipRole.ORGANIZATION_ADMIN,
            MembershipRole.OPERATOR,
            MembershipRole.AUDITOR,
        }
    ),
    "org.update": frozenset({MembershipRole.ORGANIZATION_ADMIN}),
    "membership.read": frozenset(
        {
            MembershipRole.ORGANIZATION_ADMIN,
            MembershipRole.OPERATOR,
            MembershipRole.AUDITOR,
        }
    ),
    "membership.manage": frozenset({MembershipRole.ORGANIZATION_ADMIN}),
    "invitation.create": frozenset({MembershipRole.ORGANIZATION_ADMIN}),
}


def has_permission(role: str, permission: str) -> bool:
    allowed = PERMISSION_MATRIX.get(permission)
    if allowed is None:
        return False
    return role in allowed


def require_permission(permission: str) -> Callable:
    async def _dependency(
        ctx: Annotated[RequestContext, Depends(get_request_context)],
    ) -> RequestContext:
        if not has_permission(ctx.role, permission):
            raise AppError(
                code="auth.permission_denied",
                message="Insufficient permissions.",
                http_status=403,
                details={"permission": permission},
            )
        return ctx

    return _dependency
