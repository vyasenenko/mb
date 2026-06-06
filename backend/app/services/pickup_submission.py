"""Pickup submission service."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dev_auth import RequestContext
from app.core.enums import (
    ActorType,
    IntegrationDeliveryStatus,
    PickupStatus,
)
from app.core.errors import AppError
from app.models.catalog import Item, Project, Warehouse
from app.models.identity import DriverProfile
from app.models.integration import IntegrationDelivery
from app.models.outbox import OutboxMessage
from app.models.pickup import PickupEvent, PickupRequest, PickupRequestItem
from app.services.event_source import event_source_for_actor
from app.services.idempotency import compute_idempotency_fingerprint
from app.services.integration_connections import get_enabled_pickup_connection
from app.services.pickup_queries import find_pickup_by_client_id, list_pickup_items
from app.services.request_numbers import format_request_number, lock_counter_row_for_update


def _now_utc() -> datetime:
    return datetime.now(tz=UTC)


async def _load_driver(
    session: AsyncSession, org_id: UUID, driver_profile_id: UUID
) -> DriverProfile:
    result = await session.execute(
        select(DriverProfile).where(
            DriverProfile.organization_id == org_id,
            DriverProfile.id == driver_profile_id,
            DriverProfile.archived_at.is_(None),
        )
    )
    driver = result.scalar_one_or_none()
    if driver is None:
        raise AppError(
            code="pickup.invalid_reference",
            message="Driver profile not found.",
            http_status=422,
        )
    return driver


async def _load_warehouse(
    session: AsyncSession, org_id: UUID, warehouse_id: UUID
) -> Warehouse:
    result = await session.execute(
        select(Warehouse).where(
            Warehouse.organization_id == org_id,
            Warehouse.id == warehouse_id,
            Warehouse.is_active.is_(True),
            Warehouse.archived_at.is_(None),
        )
    )
    warehouse = result.scalar_one_or_none()
    if warehouse is None:
        raise AppError(
            code="pickup.invalid_reference",
            message="Warehouse not found.",
            http_status=422,
        )
    return warehouse


async def _load_project(
    session: AsyncSession, org_id: UUID, project_id: UUID | None
) -> Project | None:
    if project_id is None:
        return None
    result = await session.execute(
        select(Project).where(
            Project.organization_id == org_id,
            Project.id == project_id,
            Project.is_active.is_(True),
            Project.archived_at.is_(None),
        )
    )
    project = result.scalar_one_or_none()
    if project is None:
        raise AppError(
            code="pickup.invalid_reference",
            message="Project not found.",
            http_status=422,
        )
    return project


async def _load_items(
    session: AsyncSession, org_id: UUID, item_ids: list[UUID]
) -> dict[UUID, Item]:
    result = await session.execute(
        select(Item).where(
            Item.organization_id == org_id,
            Item.id.in_(item_ids),
            Item.is_active.is_(True),
            Item.archived_at.is_(None),
        )
    )
    items = {item.id: item for item in result.scalars().all()}
    missing = [item_id for item_id in item_ids if item_id not in items]
    if missing:
        raise AppError(code="pickup.invalid_reference", message="Item not found.", http_status=422)
    return items


async def build_pickup_response(
    session: AsyncSession, pickup: PickupRequest, integration_status: str
) -> dict[str, Any]:
    items = await list_pickup_items(session, pickup.id)
    return {
        "id": pickup.id,
        "organization_id": pickup.organization_id,
        "client_request_id": pickup.client_request_id,
        "request_number": pickup.request_number,
        "status": pickup.status,
        "integration_status": integration_status,
        "revision": pickup.revision,
        "occurred_at": pickup.occurred_at,
        "submitted_at": pickup.submitted_at,
        "offline_created": pickup.offline_created,
        "notes": pickup.notes,
        "driver_profile_id": pickup.driver_profile_id,
        "warehouse_id": pickup.warehouse_id,
        "project_id": pickup.project_id,
        "gps_metadata": pickup.gps_metadata,
        "device_metadata": pickup.device_metadata,
        "items": [
            {
                "id": line.id,
                "client_line_id": line.client_line_id,
                "item_id": line.item_id,
                "quantity": line.quantity,
                "unit": line.unit,
                "condition": line.condition,
                "notes": line.notes,
            }
            for line in items
        ],
        "created_at": pickup.created_at,
        "updated_at": pickup.updated_at,
    }


async def _compare_and_respond(
    session: AsyncSession,
    existing: PickupRequest,
    fingerprint: str,
) -> tuple[dict[str, Any], int]:
    if existing.idempotency_fingerprint != fingerprint:
        raise AppError(
            code="pickup.idempotency_payload_mismatch",
            message="A pickup with this client request ID already exists with different data.",
            http_status=409,
        )

    delivery_result = await session.execute(
        select(IntegrationDelivery).where(
            IntegrationDelivery.pickup_request_id == existing.id,
        )
    )
    has_delivery = delivery_result.scalar_one_or_none() is not None
    integration_status = (
        IntegrationDeliveryStatus.PENDING
        if has_delivery
        else IntegrationDeliveryStatus.NOT_CONFIGURED
    )
    return await build_pickup_response(session, existing, integration_status), 200


async def submit_pickup_request(
    session: AsyncSession,
    ctx: RequestContext,
    body: dict[str, Any],
    *,
    inject_failure_after_insert: bool = False,
) -> tuple[dict[str, Any], int]:
    org_id = ctx.organization_id
    client_request_id = body["client_request_id"]
    fingerprint = compute_idempotency_fingerprint(body)

    async with session.begin():
        existing = await find_pickup_by_client_id(session, org_id, client_request_id)
        if existing is not None:
            return await _compare_and_respond(session, existing, fingerprint)

        counter = await lock_counter_row_for_update(session, org_id)

        existing = await find_pickup_by_client_id(session, org_id, client_request_id)
        if existing is not None:
            return await _compare_and_respond(session, existing, fingerprint)

        driver = await _load_driver(session, org_id, body["driver_profile_id"])
        warehouse = await _load_warehouse(session, org_id, body["warehouse_id"])
        project = await _load_project(session, org_id, body.get("project_id"))
        item_ids = [line["item_id"] for line in body["items"]]
        catalog_items = await _load_items(session, org_id, item_ids)

        counter.last_number += 1
        request_number = format_request_number(counter.last_number)
        submitted_at = _now_utc()
        source = event_source_for_actor(ctx.actor_type)

        pickup = PickupRequest(
            organization_id=org_id,
            client_request_id=client_request_id,
            request_number=request_number,
            idempotency_fingerprint=fingerprint,
            driver_profile_id=driver.id,
            warehouse_id=warehouse.id,
            project_id=project.id if project else None,
            status=PickupStatus.SUBMITTED,
            notes=body.get("notes"),
            occurred_at=body["occurred_at"],
            submitted_at=submitted_at,
            offline_created=bool(body.get("offline_created", False)),
            gps_metadata=body.get("gps_metadata"),
            device_metadata=body.get("device_metadata"),
            driver_snapshot={"employee_ref": driver.employee_ref, "phone": driver.phone},
            warehouse_snapshot={"code": warehouse.code, "name": warehouse.name},
            project_snapshot={"code": project.code, "name": project.name} if project else None,
            revision=1,
        )
        session.add(pickup)
        await session.flush()

        for line in body["items"]:
            item = catalog_items[line["item_id"]]
            session.add(
                PickupRequestItem(
                    organization_id=org_id,
                    pickup_request_id=pickup.id,
                    item_id=item.id,
                    client_line_id=line["client_line_id"],
                    quantity=Decimal(str(line["quantity"])),
                    unit=line.get("unit") or item.unit,
                    condition=line.get("condition"),
                    notes=line.get("notes"),
                    item_snapshot={"code": item.code, "name": item.name, "unit": item.unit},
                )
            )

        session.add(
            PickupEvent(
                organization_id=org_id,
                pickup_request_id=pickup.id,
                sequence=1,
                event_type="pickup.submitted",
                actor_type=ctx.actor_type,
                actor_id=ctx.user_id,
                source=source,
                occurred_at=submitted_at,
                prior_status=None,
                new_status=PickupStatus.SUBMITTED,
                payload={},
                correlation_id=ctx.correlation_id,
            )
        )

        connection = await get_enabled_pickup_connection(session, org_id)
        integration_status = IntegrationDeliveryStatus.NOT_CONFIGURED

        if connection is not None:
            delivery_key = f"{pickup.id}:{connection.id}"
            delivery = IntegrationDelivery(
                organization_id=org_id,
                pickup_request_id=pickup.id,
                integration_connection_id=connection.id,
                idempotency_key=delivery_key,
                status=IntegrationDeliveryStatus.PENDING,
            )
            session.add(delivery)
            await session.flush()

            delivery_payload = {
                "delivery_id": str(delivery.id),
                "pickup_request_id": str(pickup.id),
                "integration_connection_id": str(connection.id),
                "adapter_type": connection.adapter_type,
                "idempotency_key": delivery_key,
            }
            session.add(
                OutboxMessage(
                    organization_id=org_id,
                    aggregate_id=delivery.id,
                    aggregate_type="integration_delivery",
                    event_type="integration.delivery_requested",
                    payload=delivery_payload,
                )
            )
            session.add(
                PickupEvent(
                    organization_id=org_id,
                    pickup_request_id=pickup.id,
                    sequence=2,
                    event_type="integration.delivery_enqueued",
                    actor_type=ActorType.SYSTEM,
                    actor_id=None,
                    source="system",
                    occurred_at=submitted_at,
                    prior_status=None,
                    new_status=IntegrationDeliveryStatus.PENDING,
                    payload=delivery_payload,
                    correlation_id=ctx.correlation_id,
                )
            )
            integration_status = IntegrationDeliveryStatus.PENDING
        else:
            session.add(
                PickupEvent(
                    organization_id=org_id,
                    pickup_request_id=pickup.id,
                    sequence=2,
                    event_type="integration.not_configured",
                    actor_type=ActorType.SYSTEM,
                    actor_id=None,
                    source="system",
                    occurred_at=submitted_at,
                    prior_status=None,
                    new_status=IntegrationDeliveryStatus.NOT_CONFIGURED,
                    payload={},
                    correlation_id=ctx.correlation_id,
                )
            )

        if inject_failure_after_insert:
            raise RuntimeError("Injected failure for rollback test")

        return await build_pickup_response(session, pickup, integration_status), 201
