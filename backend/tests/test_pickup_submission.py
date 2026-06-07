"""Pickup submission integration tests."""

import uuid

import pytest
from sqlalchemy import func, select

from app.models.integration import IntegrationDelivery
from app.models.outbox import OutboxMessage
from app.models.pickup import PickupEvent, PickupRequest, PickupRequestItem
from tests.conftest import auth_headers, pickup_payload


async def _count(session, model) -> int:
    return (await session.execute(select(func.count()).select_from(model))).scalar_one()


@pytest.mark.asyncio
async def test_submission_with_integration(client, primary_org, db_session):
    payload = pickup_payload(primary_org)
    headers = {
        **auth_headers(primary_org),
        "Idempotency-Key": payload["client_request_id"],
    }
    response = await client.post("/api/v1/pickup-requests", json=payload, headers=headers)
    assert response.status_code == 201
    body = response.json()
    assert body["integration_status"] == "pending"
    assert body["request_number"] == "REQ-000001"
    assert body["submitted_at"] is not None

    db_session.expire_all()
    assert await _count(db_session, PickupRequest) == 1
    assert await _count(db_session, PickupRequestItem) == 1
    assert await _count(db_session, PickupEvent) == 2
    assert await _count(db_session, IntegrationDelivery) == 1

    outbox_rows = (await db_session.execute(select(OutboxMessage))).scalars().all()
    assert len(outbox_rows) == 1
    outbox = outbox_rows[0]
    assert outbox.event_type == "integration.delivery_requested"
    assert outbox.payload["delivery_id"]
    assert outbox.payload["pickup_request_id"]
    assert outbox.payload["integration_connection_id"]
    assert outbox.payload["adapter_type"] == "mock_trimble"
    assert outbox.payload["idempotency_key"]

    delivery = (await db_session.execute(select(IntegrationDelivery))).scalars().one()
    assert delivery.idempotency_key == outbox.payload["idempotency_key"]


@pytest.mark.asyncio
async def test_submission_without_integration(client, no_integration_org, db_session):
    payload = pickup_payload(no_integration_org)
    headers = {
        **auth_headers(no_integration_org),
        "Idempotency-Key": payload["client_request_id"],
    }
    response = await client.post("/api/v1/pickup-requests", json=payload, headers=headers)
    assert response.status_code == 201
    body = response.json()
    assert body["integration_status"] == "not_configured"

    assert await _count(db_session, IntegrationDelivery) == 0
    assert await _count(db_session, OutboxMessage) == 0
    events = (
        (
            await db_session.execute(
                select(PickupEvent).where(PickupEvent.event_type == "integration.not_configured")
            )
        )
        .scalars()
        .all()
    )
    assert len(events) == 1


@pytest.mark.asyncio
async def test_normal_post_succeeds(client, primary_org):
    payload = pickup_payload(primary_org)
    headers = {
        **auth_headers(primary_org),
        "Idempotency-Key": payload["client_request_id"],
    }
    response = await client.post("/api/v1/pickup-requests", json=payload, headers=headers)
    assert response.status_code == 201
    assert response.json()["request_number"] == "REQ-000001"


@pytest.mark.asyncio
async def test_event_source_is_mobile_for_driver(client, primary_org, db_session):
    payload = pickup_payload(primary_org)
    headers = {
        **auth_headers(primary_org),
        "Idempotency-Key": payload["client_request_id"],
    }
    response = await client.post("/api/v1/pickup-requests", json=payload, headers=headers)
    pickup_id = response.json()["id"]
    db_session.expire_all()
    events = (
        (
            await db_session.execute(
                select(PickupEvent).where(
                    PickupEvent.pickup_request_id == uuid.UUID(pickup_id),
                    PickupEvent.event_type == "pickup.submitted",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(events) == 1
    assert events[0].source == "mobile"
