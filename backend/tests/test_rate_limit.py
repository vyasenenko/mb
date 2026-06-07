"""Atomic auth rate limit tests."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.errors import AppError
from app.core.rate_limit import (
    check_rate_limit,
    check_rate_limit_committed,
    floor_utc_window,
    reset_rate_limits,
)


@pytest.mark.asyncio
async def test_rate_limit_upsert_sql_executes_on_postgres(db_session: AsyncSession) -> None:
    """Regression: broken GREATEST(...) SQL must not raise on the real upsert path."""
    settings.auth_rate_limit_enabled = True
    await reset_rate_limits(db_session)
    await db_session.commit()

    async with db_session.begin():
        await check_rate_limit(
            db_session,
            bucket_key="login:regression-test",
            limit=100,
            window_seconds=60,
        )

    await check_rate_limit_committed(
        bucket_key="login:regression-committed",
        limit=100,
        window_seconds=60,
    )


@pytest.mark.asyncio
async def test_increments_respect_limit(db_session: AsyncSession) -> None:
    settings.auth_rate_limit_enabled = True
    await reset_rate_limits(db_session)
    await db_session.commit()

    for _ in range(5):
        async with db_session.begin():
            await check_rate_limit(
                db_session,
                bucket_key="test:bucket",
                limit=5,
                window_seconds=60,
            )

    with pytest.raises(AppError) as exc:
        async with db_session.begin():
            await check_rate_limit(
                db_session,
                bucket_key="test:bucket",
                limit=5,
                window_seconds=60,
            )
    assert exc.value.code == "auth.rate_limited"


@pytest.mark.asyncio
async def test_utc_window_floor_rollover() -> None:
    now = datetime(2026, 6, 6, 12, 0, 30, tzinfo=UTC)
    start = floor_utc_window(now, 60)
    assert start.second == 0
    assert start.minute == 0
