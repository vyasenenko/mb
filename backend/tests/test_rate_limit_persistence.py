"""Rate limit persistence and headers."""

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import settings
from app.core.rate_limit import reset_rate_limits


async def _clear_rate_limit_buckets(session_factory: async_sessionmaker[AsyncSession]) -> None:
    async with session_factory() as session:
        await reset_rate_limits(session)
        await session.commit()


@pytest.mark.asyncio
async def test_login_rate_limit_path_does_not_return_500(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    settings.auth_rate_limit_enabled = True
    await _clear_rate_limit_buckets(session_factory)

    response = await client.post(
        "/api/v1/auth/login",
        json={"email": "missing@demo.local", "password": "wrong"},
        headers={"X-Client-Platform": "mobile"},
    )
    assert response.status_code != 500, response.text
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_failed_login_still_increments_rate_limit(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    settings.auth_rate_limit_enabled = True
    await _clear_rate_limit_buckets(session_factory)

    for _ in range(3):
        response = await client.post(
            "/api/v1/auth/login",
            json={"email": "missing@demo.local", "password": "wrong"},
            headers={"X-Client-Platform": "mobile"},
        )
        assert response.status_code == 401, response.text

    async with session_factory() as session:
        result = await session.execute(
            text(
                "SELECT request_count FROM auth_rate_limit_buckets WHERE bucket_key LIKE 'login:%'"
            )
        )
        row = result.first()
    assert row is not None
    assert row.request_count == 3


@pytest.mark.asyncio
async def test_rate_limit_returns_retry_after_header(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    settings.auth_rate_limit_enabled = True
    settings.auth_rate_limit_login_max = 2
    await _clear_rate_limit_buckets(session_factory)

    for _ in range(2):
        await client.post(
            "/api/v1/auth/login",
            json={"email": "missing@demo.local", "password": "wrong"},
            headers={"X-Client-Platform": "mobile"},
        )

    blocked = await client.post(
        "/api/v1/auth/login",
        json={"email": "missing@demo.local", "password": "wrong"},
        headers={"X-Client-Platform": "mobile"},
    )
    assert blocked.status_code == 429
    assert blocked.headers.get("retry-after") is not None
