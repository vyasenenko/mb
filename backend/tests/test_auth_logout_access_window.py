"""Logout access-token window tests."""

import pytest
from httpx import AsyncClient

from tests.conftest import login_user


@pytest.mark.asyncio
async def test_access_valid_after_logout_until_refresh_denied(
    client: AsyncClient, primary_org: dict
) -> None:
    session = await login_user(client, email=primary_org["email"])
    headers = session["headers"]
    refresh_token = session["refresh_token"]

    me_before = await client.get("/api/v1/me", headers=headers)
    assert me_before.status_code == 200

    logout = await client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": refresh_token},
        headers={"X-Client-Platform": "mobile"},
    )
    assert logout.status_code == 204

    me_after = await client.get("/api/v1/me", headers=headers)
    assert me_after.status_code == 200

    refresh = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": refresh_token},
        headers={"X-Client-Platform": "mobile"},
    )
    assert refresh.status_code == 401
