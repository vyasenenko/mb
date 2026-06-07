"""Pickup submit RBAC tests."""

import pytest
from httpx import AsyncClient

from app.core.enums import MembershipRole
from tests.conftest import login_user, pickup_payload, seed_user_with_password


@pytest.mark.asyncio
async def test_driver_can_submit_pickup(client: AsyncClient, primary_org: dict) -> None:
    session = await login_user(client, email=primary_org["email"])
    payload = pickup_payload(primary_org)
    response = await client.post(
        "/api/v1/pickup-requests",
        json=payload,
        headers={
            **session["headers"],
            "Idempotency-Key": payload["client_request_id"],
        },
    )
    assert response.status_code == 201


@pytest.mark.asyncio
async def test_admin_cannot_submit_pickup(
    client: AsyncClient, primary_org: dict, db_session
) -> None:
    admin_email = f"admin-{primary_org['org_id'].hex[:8]}@demo.local"
    await seed_user_with_password(
        db_session,
        org_id=primary_org["org_id"],
        email=admin_email,
        role=MembershipRole.ORGANIZATION_ADMIN,
    )
    session = await login_user(client, email=admin_email)
    payload = pickup_payload(primary_org)
    response = await client.post(
        "/api/v1/pickup-requests",
        json=payload,
        headers={
            **session["headers"],
            "Idempotency-Key": payload["client_request_id"],
        },
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "auth.permission_denied"
