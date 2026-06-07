"""Development database seed CLI."""

from __future__ import annotations

import argparse
import asyncio
import json
import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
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
from app.services.password import DEMO_PASSWORD, hash_password, is_legacy_dev_hash

PRIMARY_SLUG = "demo-logistics"
NO_INTEGRATION_SLUG = "demo-logistics-no-integration"

SEEDED_DEMO_USER_EMAILS = frozenset(
    {
        "admin@demo.local",
        "operator@demo.local",
        "driver@demo.local",
        "admin+noint@demo.local",
        "driver+noint@demo.local",
    }
)


async def _maybe_upgrade_password(session: AsyncSession, user: User) -> None:
    if not settings.demo_password_upgrade_enabled:
        return
    if user.email.lower() not in SEEDED_DEMO_USER_EMAILS:
        return
    if is_legacy_dev_hash(user.password_hash):
        user.password_hash = hash_password(DEMO_PASSWORD)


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
        user = User(
            id=uuid.uuid4(),
            email=email,
            display_name=display_name,
            password_hash=hash_password(DEMO_PASSWORD),
        )
        session.add(user)
        await session.flush()
    else:
        user.display_name = display_name
        user.is_active = True
        await _maybe_upgrade_password(session, user)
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
        select(ReferenceCatalogVersion).where(ReferenceCatalogVersion.organization_id == org_id)
    )
    if result.scalar_one_or_none() is None:
        session.add(ReferenceCatalogVersion(organization_id=org_id, version=1))


async def seed_primary_org(session: AsyncSession) -> dict:
    org = await _upsert_org(session, PRIMARY_SLUG, "Demo Logistics")
    admin = await _upsert_user(session, "admin@demo.local", "Demo Admin")
    operator = await _upsert_user(session, "operator@demo.local", "Demo Operator")
    driver_user = await _upsert_user(session, "driver@demo.local", "Demo Driver")
    await _upsert_membership(session, org.id, admin.id, MembershipRole.ORGANIZATION_ADMIN)
    await _upsert_membership(session, org.id, operator.id, MembershipRole.OPERATOR)
    driver_membership = await _upsert_membership(
        session, org.id, driver_user.id, MembershipRole.DRIVER
    )
    driver = await _upsert_driver(session, org.id, driver_membership.id, "DRV-001")
    warehouse = await _upsert_warehouse(session, org.id, "WH-01", "Main Warehouse")
    project = await _upsert_project(session, org.id, "JOB-100", "Demo Job 100")
    items = []
    for idx in range(1, 4):
        items.append(await _upsert_item(session, org.id, f"SKU-00{idx}", f"Demo Item {idx}"))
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
    return {
        "organization_id": org.id,
        "driver_profile_id": driver.id,
        "warehouse_id": warehouse.id,
        "project_id": project.id,
        "item_id": items[0].id,
        "driver_email": driver_user.email,
    }


async def seed_no_integration_org(session: AsyncSession) -> dict:
    org = await _upsert_org(session, NO_INTEGRATION_SLUG, "Demo Logistics (No Integration)")
    admin = await _upsert_user(session, "admin+noint@demo.local", "No-Integration Admin")
    driver_user = await _upsert_user(session, "driver+noint@demo.local", "No-Integration Driver")
    await _upsert_membership(session, org.id, admin.id, MembershipRole.ORGANIZATION_ADMIN)
    driver_membership = await _upsert_membership(
        session, org.id, driver_user.id, MembershipRole.DRIVER
    )
    driver = await _upsert_driver(session, org.id, driver_membership.id, "DRV-NI-001")
    warehouse = await _upsert_warehouse(session, org.id, "WH-NI-01", "No-Integration Warehouse")
    project = await _upsert_project(session, org.id, "JOB-NI-100", "No-Integration Job")
    items = []
    for idx in range(1, 4):
        items.append(
            await _upsert_item(session, org.id, f"SKU-NI-00{idx}", f"No-Integration Item {idx}")
        )
    await _ensure_catalog_version(session, org.id)
    return {
        "organization_id": org.id,
        "driver_profile_id": driver.id,
        "warehouse_id": warehouse.id,
        "project_id": project.id,
        "item_id": items[0].id,
        "driver_email": driver_user.email,
    }


async def run_seed(
    all_demos: bool,
    org_slug: str | None,
    print_context: bool = False,
) -> None:
    primary_ctx: dict | None = None
    no_int_ctx: dict | None = None

    async with async_session() as session:
        async with session.begin():
            if org_slug == PRIMARY_SLUG or (org_slug is None and not all_demos):
                primary_ctx = await seed_primary_org(session)
            elif org_slug == NO_INTEGRATION_SLUG:
                no_int_ctx = await seed_no_integration_org(session)
            elif all_demos:
                primary_ctx = await seed_primary_org(session)
                no_int_ctx = await seed_no_integration_org(session)
            elif org_slug:
                raise SystemExit(f"Unknown organization slug: {org_slug}")

    if print_context:
        if primary_ctx:
            print(json.dumps({k: str(v) for k, v in primary_ctx.items()}, sort_keys=True))
        elif no_int_ctx:
            print(json.dumps({k: str(v) for k, v in no_int_ctx.items()}, sort_keys=True))
        return

    if primary_ctx:
        print(f"Primary org ({PRIMARY_SLUG}) id: {primary_ctx['organization_id']}")
        print("  Login: driver@demo.local / DemoPass123!")
        print("  Dev auth: Bearer dev:driver@demo.local")
        print(f"  X-Organization-Id: {primary_ctx['organization_id']}")
    if no_int_ctx:
        print(f"No-integration org ({NO_INTEGRATION_SLUG}) id: {no_int_ctx['organization_id']}")
        print("  Login: driver+noint@demo.local / DemoPass123!")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed development demo organizations.")
    parser.add_argument("--all-demos", action="store_true", help="Seed both demo organizations.")
    parser.add_argument("--org", dest="org_slug", help="Seed a specific organization slug.")
    parser.add_argument(
        "--print-context",
        action="store_true",
        help="Print deterministic JSON context for verification.",
    )
    args = parser.parse_args()
    if args.print_context and not args.org_slug and not args.all_demos:
        args.org_slug = PRIMARY_SLUG
    asyncio.run(
        run_seed(
            all_demos=args.all_demos,
            org_slug=args.org_slug,
            print_context=args.print_context,
        )
    )


if __name__ == "__main__":
    main()
