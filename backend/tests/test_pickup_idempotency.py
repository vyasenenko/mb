"""Pickup idempotency tests."""

import uuid

import pytest
from sqlalchemy import select

from app.models.identity import OrganizationRequestCounter
from tests.conftest import auth_headers, pickup_payload


@pytest.mark.asyncio
async def test_exact_replay_returns_200(client, primary_org, db_session):
    payload = pickup_payload(primary_org, client_request_id=uuid.uuid4())
    headers = {
        **auth_headers(primary_org),
        "Idempotency-Key": payload["client_request_id"],
    }
    first = await client.post("/api/v1/pickup-requests", json=payload, headers=headers)
    assert first.status_code == 201
    second = await client.post("/api/v1/pickup-requests", json=payload, headers=headers)
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]

    db_session.expire_all()
    counter = (
        await db_session.execute(
            select(OrganizationRequestCounter).where(
                OrganizationRequestCounter.organization_id == primary_org["org_id"]
            )
        )
    ).scalar_one()
    assert counter.last_number == 1


@pytest.mark.asyncio
async def test_fingerprint_mismatch_returns_409(client, primary_org):
    client_request_id = uuid.uuid4()
    payload = pickup_payload(primary_org, client_request_id=client_request_id)
    headers = {
        **auth_headers(primary_org),
        "Idempotency-Key": payload["client_request_id"],
    }
    first = await client.post("/api/v1/pickup-requests", json=payload, headers=headers)
    assert first.status_code == 201

    payload["notes"] = "Changed notes"
    second = await client.post("/api/v1/pickup-requests", json=payload, headers=headers)
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "pickup.idempotency_payload_mismatch"


@pytest.mark.asyncio
async def test_idempotency_key_mismatch_returns_422(client, primary_org):
    payload = pickup_payload(primary_org)
    headers = {
        **auth_headers(primary_org),
        "Idempotency-Key": str(uuid.uuid4()),
    }
    response = await client.post("/api/v1/pickup-requests", json=payload, headers=headers)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "pickup.idempotency_key_mismatch"


@pytest.mark.asyncio
async def test_missing_idempotency_key_returns_422(client, primary_org):
    payload = pickup_payload(primary_org)
    response = await client.post(
        "/api/v1/pickup-requests", json=payload, headers=auth_headers(primary_org)
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "pickup.idempotency_key_required"
