"""Select-organization session binding tests."""

import pytest
from httpx import AsyncClient

from tests.conftest import login_user


@pytest.mark.asyncio
async def test_select_organization_updates_access_token(
    client: AsyncClient, primary_org: dict, db_session
) -> None:
    from app.core.enums import MembershipRole
    from tests.conftest import seed_user_with_password

    admin_email = f"admin-sel-{primary_org['org_id'].hex[:8]}@demo.local"
    await seed_user_with_password(
        db_session,
        org_id=primary_org["org_id"],
        email=admin_email,
        role=MembershipRole.ORGANIZATION_ADMIN,
    )

    driver_session = await login_user(client, email=primary_org["email"])
    refresh_token = driver_session["refresh_token"]
    access_token = driver_session["access_token"]

    response = await client.post(
        "/api/v1/auth/select-organization",
        json={"organization_id": str(primary_org["org_id"]), "refresh_token": refresh_token},
        headers={
            "Authorization": f"Bearer {access_token}",
            "X-Client-Platform": "mobile",
        },
    )
    assert response.status_code == 200
    assert response.json()["access_token"]


@pytest.mark.asyncio
async def test_select_organization_sid_mismatch(client: AsyncClient, primary_org: dict) -> None:
    session_a = await login_user(client, email=primary_org["email"])
    session_b = await login_user(client, email=primary_org["email"])

    response = await client.post(
        "/api/v1/auth/select-organization",
        json={
            "organization_id": str(primary_org["org_id"]),
            "refresh_token": session_b["refresh_token"],
        },
        headers={
            "Authorization": f"Bearer {session_a['access_token']}",
            "X-Client-Platform": "mobile",
        },
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "auth.session_mismatch"
