"""Validation and error envelope tests."""

import uuid

import pytest

from tests.conftest import auth_headers, pickup_payload


@pytest.mark.asyncio
async def test_empty_items_returns_validation_error(client, primary_org):
    payload = pickup_payload(primary_org)
    payload["items"] = []
    headers = {
        **auth_headers(primary_org),
        "Idempotency-Key": payload["client_request_id"],
    }
    response = await client.post("/api/v1/pickup-requests", json=payload, headers=headers)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation.error"


@pytest.mark.asyncio
async def test_duplicate_client_line_id_returns_stable_code(client, primary_org):
    line_id = str(uuid.uuid4())
    payload = pickup_payload(primary_org)
    payload["items"] = [
        {
            "client_line_id": line_id,
            "item_id": str(primary_org["item_id"]),
            "quantity": "1",
            "unit": "ea",
        },
        {
            "client_line_id": line_id,
            "item_id": str(primary_org["item_id"]),
            "quantity": "2",
            "unit": "ea",
        },
    ]
    headers = {
        **auth_headers(primary_org),
        "Idempotency-Key": payload["client_request_id"],
    }
    response = await client.post("/api/v1/pickup-requests", json=payload, headers=headers)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "pickup.duplicate_client_line_id"


@pytest.mark.asyncio
async def test_naive_occurred_at_rejected(client, primary_org):
    payload = pickup_payload(primary_org)
    payload["occurred_at"] = "2026-06-06T12:00:00"
    headers = {
        **auth_headers(primary_org),
        "Idempotency-Key": payload["client_request_id"],
    }
    response = await client.post("/api/v1/pickup-requests", json=payload, headers=headers)
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation.error"
    assert "errors" in body["error"]["details"]


@pytest.mark.asyncio
async def test_validation_errors_are_json_serializable(client, primary_org):
    payload = pickup_payload(primary_org)
    payload["occurred_at"] = "2026-06-06T12:00:00"
    response = await client.post(
        "/api/v1/pickup-requests",
        json=payload,
        headers={
            **auth_headers(primary_org),
            "Idempotency-Key": payload["client_request_id"],
        },
    )
    details = response.json()["error"]["details"]
    assert isinstance(details["errors"], list)
