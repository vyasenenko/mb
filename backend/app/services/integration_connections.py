"""Enabled pickup integration connection lookup."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import IntegrationPurpose
from app.core.errors import AppError
from app.models.integration import IntegrationConnection


async def get_enabled_pickup_connection(
    session: AsyncSession, org_id: UUID
) -> IntegrationConnection | None:
    result = await session.execute(
        select(IntegrationConnection).where(
            IntegrationConnection.organization_id == org_id,
            IntegrationConnection.purpose == IntegrationPurpose.PICKUP_DELIVERY,
            IntegrationConnection.is_enabled.is_(True),
        )
    )
    connections = list(result.scalars().all())
    if len(connections) > 1:
        raise AppError(
            code="integration.configuration_invalid",
            message="Multiple enabled pickup integration connections found.",
            http_status=500,
        )
    return connections[0] if connections else None
