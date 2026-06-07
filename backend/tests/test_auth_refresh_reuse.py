"""Refresh reuse family revocation persistence."""

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.config import settings
from app.models.auth import AuthRefreshSession
from tests.conftest import login_user


@pytest.mark.asyncio
async def test_post_grace_reuse_revokes_family_in_db(
    client: AsyncClient, primary_org: dict, session_factory
) -> None:
    original = settings.refresh_reuse_grace_seconds
    settings.refresh_reuse_grace_seconds = 0
    try:
        session = await login_user(client, email=primary_org["email"])
        refresh_token = session["refresh_token"]
        first = await client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": refresh_token},
            headers={"X-Client-Platform": "mobile"},
        )
        assert first.status_code == 200
        reuse = await client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": refresh_token},
            headers={"X-Client-Platform": "mobile"},
        )
        assert reuse.status_code == 401
        assert reuse.json()["error"]["code"] == "auth.session_revoked"

        async with session_factory() as verify_session:
            rows = await verify_session.execute(select(AuthRefreshSession))
            sessions = list(rows.scalars().all())
        assert sessions
        assert all(row.revoked_at is not None for row in sessions)
    finally:
        settings.refresh_reuse_grace_seconds = original
