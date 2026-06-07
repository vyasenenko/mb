"""Test data factories with dependency-ordered inserts."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import IntegrationPurpose, MembershipRole
from app.models.catalog import Item, Project, Warehouse
from app.models.identity import (
    DriverProfile,
    Organization,
    OrganizationMembership,
    OrganizationRequestCounter,
    User,
)
from app.models.integration import IntegrationConnection
from app.services.password import hash_password


async def insert_org_bundle(
    session: AsyncSession,
    *,
    slug_prefix: str,
    email_prefix: str,
    with_integration: bool,
    with_counter: bool = True,
) -> dict[str, Any]:
    org_id = uuid.uuid4()
    driver_profile_id = uuid.uuid4()
    warehouse_id = uuid.uuid4()
    project_id = uuid.uuid4()
    item_id = uuid.uuid4()
    user_id = uuid.uuid4()
    membership_id = uuid.uuid4()
    email = f"{email_prefix}-{org_id.hex[:8]}@demo.local"

    session.add(
        Organization(
            id=org_id,
            name=f"Org {slug_prefix}",
            slug=f"{slug_prefix}-{org_id.hex[:8]}",
        )
    )
    await session.flush()

    session.add(
        User(
            id=user_id,
            email=email,
            display_name="Driver",
            password_hash=hash_password("DemoPass123!"),
        )
    )
    await session.flush()

    session.add(
        OrganizationMembership(
            id=membership_id,
            organization_id=org_id,
            user_id=user_id,
            role=MembershipRole.DRIVER,
            is_active=True,
        )
    )
    await session.flush()

    session.add(
        DriverProfile(
            id=driver_profile_id,
            organization_id=org_id,
            membership_id=membership_id,
            employee_ref=f"{slug_prefix}-DRV",
        )
    )
    await session.flush()

    session.add(
        Warehouse(
            id=warehouse_id,
            organization_id=org_id,
            code=f"{slug_prefix}-WH",
            name="Warehouse",
            is_active=True,
        )
    )
    await session.flush()

    session.add(
        Project(
            id=project_id,
            organization_id=org_id,
            code=f"{slug_prefix}-JOB",
            name="Project",
            is_active=True,
        )
    )
    await session.flush()

    session.add(
        Item(
            id=item_id,
            organization_id=org_id,
            code=f"{slug_prefix}-SKU",
            name="Item",
            unit="ea",
            is_active=True,
        )
    )
    await session.flush()

    if with_counter:
        session.add(OrganizationRequestCounter(organization_id=org_id, last_number=0))
        await session.flush()

    if with_integration:
        session.add(
            IntegrationConnection(
                id=uuid.uuid4(),
                organization_id=org_id,
                purpose=IntegrationPurpose.PICKUP_DELIVERY,
                is_enabled=True,
                provider="mock",
                adapter_type="mock_trimble",
                settings={},
                status="verified",
            )
        )
        await session.flush()

    await session.commit()

    return {
        "org_id": org_id,
        "driver_profile_id": driver_profile_id,
        "warehouse_id": warehouse_id,
        "project_id": project_id,
        "item_id": item_id,
        "email": email,
    }
