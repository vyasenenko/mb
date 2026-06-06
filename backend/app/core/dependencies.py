"""FastAPI dependencies."""

from uuid import UUID

from fastapi import Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dev_auth import RequestContext, resolve_dev_context
from app.db.session import get_auth_session


async def get_request_context(
    request: Request,
    session: AsyncSession = Depends(get_auth_session),
    authorization: str | None = Header(default=None),
    x_organization_id: str | None = Header(default=None, alias="X-Organization-Id"),
) -> RequestContext:
    correlation_id: UUID = getattr(request.state, "correlation_id", UUID(int=0))
    return await resolve_dev_context(
        session, authorization, x_organization_id, correlation_id
    )
