"""Pickup read queries."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.pickup import PickupEvent, PickupRequest, PickupRequestItem


async def find_pickup_by_client_id(
    session: AsyncSession, org_id: UUID, client_request_id: UUID
) -> PickupRequest | None:
    result = await session.execute(
        select(PickupRequest).where(
            PickupRequest.organization_id == org_id,
            PickupRequest.client_request_id == client_request_id,
        )
    )
    return result.scalar_one_or_none()


async def get_pickup_by_id(
    session: AsyncSession, org_id: UUID, pickup_request_id: UUID
) -> PickupRequest | None:
    result = await session.execute(
        select(PickupRequest).where(
            PickupRequest.organization_id == org_id,
            PickupRequest.id == pickup_request_id,
        )
    )
    return result.scalar_one_or_none()


async def list_pickup_items(
    session: AsyncSession, pickup_request_id: UUID
) -> list[PickupRequestItem]:
    result = await session.execute(
        select(PickupRequestItem)
        .where(PickupRequestItem.pickup_request_id == pickup_request_id)
        .order_by(PickupRequestItem.created_at.asc())
    )
    return list(result.scalars().all())


async def list_pickup_events(
    session: AsyncSession, org_id: UUID, pickup_request_id: UUID
) -> list[PickupEvent]:
    result = await session.execute(
        select(PickupEvent)
        .where(
            PickupEvent.organization_id == org_id,
            PickupEvent.pickup_request_id == pickup_request_id,
        )
        .order_by(PickupEvent.sequence.asc())
    )
    return list(result.scalars().all())
