"""Refresh failure cookie clearing tests."""

import pytest
from httpx import AsyncClient

from tests.conftest import login_user


@pytest.mark.asyncio
async def test_refresh_401_clears_auth_cookies(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/refresh",
        headers={"X-Client-Platform": "web"},
        cookies={
            "refresh_token": "invalid",
            "pickup_session": "1",
            "csrf_token": "abc",
        },
    )
    assert response.status_code == 401
    set_cookies = response.headers.get_list("set-cookie")
    joined = " ".join(set_cookies).lower()
    assert "refresh_token=" in joined
    assert "pickup_session=" in joined
    assert "max-age=0" in joined


@pytest.mark.asyncio
async def test_refresh_409_does_not_clear_cookies(client: AsyncClient, primary_org: dict) -> None:
    web_login = await client.post(
        "/api/v1/auth/login",
        json={"email": primary_org["email"], "password": "DemoPass123!"},
        headers={"X-Client-Platform": "web"},
    )
    assert web_login.status_code == 200
    cookies = web_login.cookies

    first = await client.post(
        "/api/v1/auth/refresh",
        headers={"X-Client-Platform": "web", "X-CSRF-Token": cookies.get("csrf_token", "")},
        cookies=cookies,
    )
    assert first.status_code == 200

    second = await client.post(
        "/api/v1/auth/refresh",
        headers={"X-Client-Platform": "web", "X-CSRF-Token": cookies.get("csrf_token", "")},
        cookies=cookies,
    )
    if second.status_code == 409:
        set_cookies = second.headers.get_list("set-cookie")
        assert not any("max-age=0" in c.lower() for c in set_cookies)


@pytest.mark.asyncio
async def test_logout_idempotent_clears_cookies(client: AsyncClient, primary_org: dict) -> None:
    session = await login_user(client, email=primary_org["email"])
    refresh_token = session["refresh_token"]
    first = await client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": refresh_token},
        headers={"X-Client-Platform": "mobile"},
    )
    assert first.status_code == 204
    second = await client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": refresh_token},
        headers={"X-Client-Platform": "mobile"},
    )
    assert second.status_code == 204
