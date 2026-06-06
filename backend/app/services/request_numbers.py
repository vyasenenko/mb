"""Organization-scoped request number allocation."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import OrganizationRequestCounter


def format_request_number(last_number: int) -> str:
    return f"REQ-{last_number:06d}"


async def lock_counter_row_for_update(
    session: AsyncSession, org_id: UUID
) -> OrganizationRequestCounter:
    await session.execute(
        insert(OrganizationRequestCounter)
        .values(organization_id=org_id, last_number=0)
        .on_conflict_do_nothing(index_elements=["organization_id"])
    )
    result = await session.execute(
        select(OrganizationRequestCounter)
        .where(OrganizationRequestCounter.organization_id == org_id)
        .with_for_update()
    )
    return result.scalar_one()
