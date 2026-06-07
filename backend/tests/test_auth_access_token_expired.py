"""JWT expiry error code."""

from uuid import UUID

import pytest
from httpx import AsyncClient

from app.config import settings
from app.services.tokens import create_access_token
from tests.conftest import login_user


@pytest.mark.asyncio
async def test_expired_access_token_returns_stable_code(
    client: AsyncClient, primary_org: dict
) -> None:
    session = await login_user(client, email=primary_org["email"])
    me = await client.get("/api/v1/me", headers=session["headers"])
    assert me.status_code == 200
    body = me.json()

    original_ttl = settings.access_token_ttl_seconds
    original_skew = settings.jwt_clock_skew_seconds
    settings.access_token_ttl_seconds = -120
    settings.jwt_clock_skew_seconds = 0
    try:
        expired = create_access_token(
            user_id=UUID(body["user_id"]),
            organization_id=UUID(body["organization_id"]),
            role=body["role"],
            session_id=UUID(body["session_id"]),
        )
    finally:
        settings.access_token_ttl_seconds = original_ttl
        settings.jwt_clock_skew_seconds = original_skew

    response = await client.get(
        "/api/v1/me",
        headers={"Authorization": f"Bearer {expired}"},
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "auth.access_token_expired"
