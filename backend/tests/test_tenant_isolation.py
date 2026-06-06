"""Tenant isolation tests."""

import uuid

import pytest

from tests.conftest import auth_headers, pickup_payload


@pytest.mark.asyncio
async def test_foreign_org_read_returns_404(client, primary_org, no_integration_org):
    payload = pickup_payload(primary_org)
    headers = {
        **auth_headers(primary_org),
        "Idempotency-Key": payload["client_request_id"],
    }
    created = await client.post("/api/v1/pickup-requests", json=payload, headers=headers)
    pickup_id = created.json()["id"]

    foreign_headers = auth_headers(no_integration_org)
    by_id = await client.get(f"/api/v1/pickup-requests/{pickup_id}", headers=foreign_headers)
    assert by_id.status_code == 404
    assert by_id.json()["error"]["code"] == "pickup.not_found"

    by_client = await client.get(
        f"/api/v1/pickup-requests/by-client-id/{payload['client_request_id']}",
        headers=foreign_headers,
    )
    assert by_client.status_code == 404


@pytest.mark.asyncio
async def test_invalid_org_context_returns_403(client, primary_org, db_session):
    payload = pickup_payload(primary_org)
    headers = {
        "Authorization": f"Bearer dev:{primary_org['email']}",
        "X-Organization-Id": str(uuid.uuid4()),
        "Idempotency-Key": payload["client_request_id"],
    }
    response = await client.post("/api/v1/pickup-requests", json=payload, headers=headers)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "auth.organization_forbidden"


@pytest.mark.asyncio
async def test_by_client_id_route_is_registered(client, primary_org):
    random_id = uuid.uuid4()
    response = await client.get(
        f"/api/v1/pickup-requests/by-client-id/{random_id}",
        headers=auth_headers(primary_org),
    )
    assert response.status_code == 404
