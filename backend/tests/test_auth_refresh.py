"""Refresh token rotation tests."""

import asyncio

import pytest
from httpx import AsyncClient

from tests.conftest import login_user


@pytest.mark.asyncio
async def test_refresh_rotates_token(client: AsyncClient, primary_org: dict) -> None:
    session = await login_user(client, email=primary_org["email"])
    refresh_token = session["refresh_token"]
    assert refresh_token

    response = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": refresh_token},
        headers={"X-Client-Platform": "mobile"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["access_token"]
    assert data["refresh_token"] != refresh_token


@pytest.mark.asyncio
async def test_refresh_grace_returns_409_without_family_revoke(
    client: AsyncClient, primary_org: dict
) -> None:
    session = await login_user(client, email=primary_org["email"])
    refresh_token = session["refresh_token"]

    async def refresh_once() -> int:
        resp = await client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": refresh_token},
            headers={"X-Client-Platform": "mobile"},
        )
        return resp.status_code

    results = await asyncio.gather(refresh_once(), refresh_once())
    assert 200 in results
    assert 409 in results

    retry = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": refresh_token},
        headers={"X-Client-Platform": "mobile"},
    )
    assert retry.status_code in (409, 401)
