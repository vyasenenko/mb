"""Development database seed CLI."""

from __future__ import annotations

import argparse
import asyncio
import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import IntegrationPurpose, MembershipRole
from app.db.session import async_session
from app.models.catalog import Item, Project, ReferenceCatalogVersion, Warehouse
from app.models.identity import (
    DriverProfile,
    Organization,
    OrganizationMembership,
    OrganizationRequestCounter,
    User,
)
from app.models.integration import IntegrationConnection

PRIMARY_SLUG = "demo-logistics"
NO_INTEGRATION_SLUG = "demo-logistics-no-integration"


async def _upsert_org(session: AsyncSession, slug: str, name: str) -> Organization:
    result = await session.execute(select(Organization).where(Organization.slug == slug))
    org = result.scalar_one_or_none()
    if org is None:
        org = Organization(id=uuid.uuid4(), name=name, slug=slug)
        session.add(org)
        await session.flush()
    else:
        org.name = name
    await session.execute(
        insert(OrganizationRequestCounter)
        .values(organization_id=org.id, last_number=0)
        .on_conflict_do_nothing(index_elements=["organization_id"])
    )
    return org


async def _upsert_user(session: AsyncSession, email: str, display_name: str) -> User:
    result = await session.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user is None:
        user = User(id=uuid.uuid4(), email=email, display_name=display_name, password_hash="dev")
        session.add(user)
        await session.flush()
    else:
        user.display_name = display_name
        user.is_active = True
    return user


async def _upsert_membership(
    session: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID, role: str
) -> OrganizationMembership:
    result = await session.execute(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == org_id,
            OrganizationMembership.user_id == user_id,
        )
    )
    membership = result.scalar_one_or_none()
    if membership is None:
        membership = OrganizationMembership(
            id=uuid.uuid4(),
            organization_id=org_id,
            user_id=user_id,
            role=role,
            is_active=True,
        )
        session.add(membership)
        await session.flush()
    else:
        membership.role = role
        membership.is_active = True
    return membership


async def _upsert_driver(
    session: AsyncSession, org_id: uuid.UUID, membership_id: uuid.UUID, employee_ref: str
) -> DriverProfile:
    result = await session.execute(
        select(DriverProfile).where(
            DriverProfile.organization_id == org_id,
            DriverProfile.membership_id == membership_id,
        )
    )
    driver = result.scalar_one_or_none()
    if driver is None:
        driver = DriverProfile(
            id=uuid.uuid4(),
            organization_id=org_id,
            membership_id=membership_id,
            employee_ref=employee_ref,
        )
        session.add(driver)
        await session.flush()
    return driver


async def _upsert_warehouse(
    session: AsyncSession, org_id: uuid.UUID, code: str, name: str
) -> Warehouse:
    result = await session.execute(
        select(Warehouse).where(Warehouse.organization_id == org_id, Warehouse.code == code)
    )
    warehouse = result.scalar_one_or_none()
    if warehouse is None:
        warehouse = Warehouse(
            id=uuid.uuid4(), organization_id=org_id, code=code, name=name, is_active=True
        )
        session.add(warehouse)
        await session.flush()
    return warehouse


async def _upsert_project(
    session: AsyncSession, org_id: uuid.UUID, code: str, name: str
) -> Project:
    result = await session.execute(
        select(Project).where(Project.organization_id == org_id, Project.code == code)
    )
    project = result.scalar_one_or_none()
    if project is None:
        project = Project(
            id=uuid.uuid4(), organization_id=org_id, code=code, name=name, is_active=True
        )
        session.add(project)
        await session.flush()
    return project


async def _upsert_item(session: AsyncSession, org_id: uuid.UUID, code: str, name: str) -> Item:
    result = await session.execute(
        select(Item).where(Item.organization_id == org_id, Item.code == code)
    )
    item = result.scalar_one_or_none()
    if item is None:
        item = Item(
            id=uuid.uuid4(),
            organization_id=org_id,
            code=code,
            name=name,
            unit="ea",
            is_active=True,
        )
        session.add(item)
        await session.flush()
    return item


async def _ensure_catalog_version(session: AsyncSession, org_id: uuid.UUID) -> None:
    result = await session.execute(
        select(ReferenceCatalogVersion).where(
            ReferenceCatalogVersion.organization_id == org_id
        )
    )
    if result.scalar_one_or_none() is None:
        session.add(ReferenceCatalogVersion(organization_id=org_id, version=1))


async def seed_primary_org(session: AsyncSession) -> Organization:
    org = await _upsert_org(session, PRIMARY_SLUG, "Demo Logistics")
    admin = await _upsert_user(session, "admin@demo.local", "Demo Admin")
    operator = await _upsert_user(session, "operator@demo.local", "Demo Operator")
    driver_user = await _upsert_user(session, "driver@demo.local", "Demo Driver")
    await _upsert_membership(
        session, org.id, admin.id, MembershipRole.ORGANIZATION_ADMIN
    )
    await _upsert_membership(session, org.id, operator.id, MembershipRole.OPERATOR)
    driver_membership = await _upsert_membership(
        session, org.id, driver_user.id, MembershipRole.DRIVER
    )
    await _upsert_driver(session, org.id, driver_membership.id, "DRV-001")
    await _upsert_warehouse(session, org.id, "WH-01", "Main Warehouse")
    await _upsert_project(session, org.id, "JOB-100", "Demo Job 100")
    for idx in range(1, 4):
        await _upsert_item(session, org.id, f"SKU-00{idx}", f"Demo Item {idx}")
    await _ensure_catalog_version(session, org.id)

    result = await session.execute(
        select(IntegrationConnection).where(
            IntegrationConnection.organization_id == org.id,
            IntegrationConnection.purpose == IntegrationPurpose.PICKUP_DELIVERY,
        )
    )
    connection = result.scalar_one_or_none()
    if connection is None:
        session.add(
            IntegrationConnection(
                id=uuid.uuid4(),
                organization_id=org.id,
                purpose=IntegrationPurpose.PICKUP_DELIVERY,
                is_enabled=True,
                provider="mock",
                adapter_type="mock_trimble",
                settings={"mode": "success"},
                status="verified",
            )
        )
    else:
        connection.is_enabled = True
        connection.purpose = IntegrationPurpose.PICKUP_DELIVERY
    return org


async def seed_no_integration_org(session: AsyncSession) -> Organization:
    org = await _upsert_org(session, NO_INTEGRATION_SLUG, "Demo Logistics (No Integration)")
    admin = await _upsert_user(session, "admin+noint@demo.local", "No-Integration Admin")
    driver_user = await _upsert_user(session, "driver+noint@demo.local", "No-Integration Driver")
    await _upsert_membership(session, org.id, admin.id, MembershipRole.ORGANIZATION_ADMIN)
    driver_membership = await _upsert_membership(
        session, org.id, driver_user.id, MembershipRole.DRIVER
    )
    await _upsert_driver(session, org.id, driver_membership.id, "DRV-NI-001")
    await _upsert_warehouse(session, org.id, "WH-NI-01", "No-Integration Warehouse")
    await _upsert_project(session, org.id, "JOB-NI-100", "No-Integration Job")
    for idx in range(1, 4):
        await _upsert_item(session, org.id, f"SKU-NI-00{idx}", f"No-Integration Item {idx}")
    await _ensure_catalog_version(session, org.id)
    return org


async def run_seed(all_demos: bool, org_slug: str | None) -> None:
    primary_org_id: uuid.UUID | None = None
    no_int_org_id: uuid.UUID | None = None

    async with async_session() as session:
        async with session.begin():
            if org_slug == PRIMARY_SLUG or (org_slug is None and not all_demos):
                primary_org = await seed_primary_org(session)
                primary_org_id = primary_org.id
            elif org_slug == NO_INTEGRATION_SLUG:
                no_int_org = await seed_no_integration_org(session)
                no_int_org_id = no_int_org.id
            elif all_demos:
                primary_org = await seed_primary_org(session)
                no_int_org = await seed_no_integration_org(session)
                primary_org_id = primary_org.id
                no_int_org_id = no_int_org.id
            elif org_slug:
                raise SystemExit(f"Unknown organization slug: {org_slug}")

    if primary_org_id:
        print(f"Primary org ({PRIMARY_SLUG}) id: {primary_org_id}")
        print("  Authorization: Bearer dev:driver@demo.local")
        print(f"  X-Organization-Id: {primary_org_id}")
    if no_int_org_id:
        print(f"No-integration org ({NO_INTEGRATION_SLUG}) id: {no_int_org_id}")
        print("  Authorization: Bearer dev:driver+noint@demo.local")
        print(f"  X-Organization-Id: {no_int_org_id}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed development demo organizations.")
    parser.add_argument("--all-demos", action="store_true", help="Seed both demo organizations.")
    parser.add_argument("--org", dest="org_slug", help="Seed a specific organization slug.")
    args = parser.parse_args()
    asyncio.run(run_seed(all_demos=args.all_demos, org_slug=args.org_slug))


if __name__ == "__main__":
    main()
