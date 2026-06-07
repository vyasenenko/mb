"""Atomic Postgres-backed auth rate limiting."""

from __future__ import annotations

import ipaddress
import random
from datetime import UTC, datetime, timedelta

import asyncpg
from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.errors import AppError
from app.db.session import postgres_dsn

CLEANUP_AGE_SECONDS = 7200

_RATE_LIMIT_UPSERT_SQL = """
INSERT INTO auth_rate_limit_buckets (bucket_key, window_start, request_count, updated_at)
VALUES (:bucket_key, :window_start, 1, :now)
ON CONFLICT (bucket_key) DO UPDATE
  SET request_count = CASE
        WHEN auth_rate_limit_buckets.window_start < EXCLUDED.window_start THEN 1
        ELSE auth_rate_limit_buckets.request_count + 1
      END,
      window_start = GREATEST(
          auth_rate_limit_buckets.window_start,
          EXCLUDED.window_start
      ),
      updated_at = EXCLUDED.updated_at
RETURNING request_count, window_start
"""

_RATE_LIMIT_UPSERT_SQL_ASYNCPG = """
INSERT INTO auth_rate_limit_buckets (bucket_key, window_start, request_count, updated_at)
VALUES ($1, $2, 1, $3)
ON CONFLICT (bucket_key) DO UPDATE
  SET request_count = CASE
        WHEN auth_rate_limit_buckets.window_start < EXCLUDED.window_start THEN 1
        ELSE auth_rate_limit_buckets.request_count + 1
      END,
      window_start = GREATEST(
          auth_rate_limit_buckets.window_start,
          EXCLUDED.window_start
      ),
      updated_at = EXCLUDED.updated_at
RETURNING request_count, window_start
"""


def floor_utc_window(now: datetime, window_seconds: int) -> datetime:
    epoch = int(now.timestamp())
    floored = epoch - (epoch % window_seconds)
    return datetime.fromtimestamp(floored, tz=UTC)


async def _maybe_cleanup(db: AsyncSession) -> None:
    if random.random() > 0.01:
        return
    cutoff = datetime.now(tz=UTC) - timedelta(seconds=CLEANUP_AGE_SECONDS)
    await db.execute(
        text("DELETE FROM auth_rate_limit_buckets WHERE updated_at < :cutoff"),
        {"cutoff": cutoff},
    )


async def check_rate_limit(
    db: AsyncSession,
    *,
    bucket_key: str,
    limit: int,
    window_seconds: int,
) -> None:
    if not settings.auth_rate_limit_enabled:
        return

    now = datetime.now(tz=UTC)
    window_start = floor_utc_window(now, window_seconds)

    result = await db.execute(
        text(_RATE_LIMIT_UPSERT_SQL),
        {"bucket_key": bucket_key, "window_start": window_start, "now": now},
    )
    row = result.one()
    request_count = row.request_count
    stored_window = row.window_start

    await _maybe_cleanup(db)

    if request_count > limit:
        retry_after = int((stored_window + timedelta(seconds=window_seconds) - now).total_seconds())
        retry_after = max(retry_after, 1)
        raise AppError(
            code="auth.rate_limited",
            message="Too many authentication attempts.",
            http_status=429,
            details={"retry_after": retry_after},
            headers={"Retry-After": str(retry_after)},
        )


async def check_rate_limit_committed(
    *,
    bucket_key: str,
    limit: int,
    window_seconds: int,
) -> None:
    """Persist rate-limit increments in an independent committed transaction."""
    if not settings.auth_rate_limit_enabled:
        return

    now = datetime.now(tz=UTC)
    window_start = floor_utc_window(now, window_seconds)
    conn = await asyncpg.connect(postgres_dsn())
    try:
        async with conn.transaction():
            row = await conn.fetchrow(
                _RATE_LIMIT_UPSERT_SQL_ASYNCPG,
                bucket_key,
                window_start,
                now,
            )
            request_count = row["request_count"]
            stored_window = row["window_start"]

            if random.random() <= 0.01:
                cutoff = datetime.now(tz=UTC) - timedelta(seconds=CLEANUP_AGE_SECONDS)
                await conn.execute(
                    "DELETE FROM auth_rate_limit_buckets WHERE updated_at < $1",
                    cutoff,
                )
    finally:
        await conn.close()

    if request_count > limit:
        retry_after = int((stored_window + timedelta(seconds=window_seconds) - now).total_seconds())
        retry_after = max(retry_after, 1)
        raise AppError(
            code="auth.rate_limited",
            message="Too many authentication attempts.",
            http_status=429,
            details={"retry_after": retry_after},
            headers={"Retry-After": str(retry_after)},
        )


def _ip_from_request(request: Request) -> ipaddress.ip_address:
    raw = request.client.host if request.client else "127.0.0.1"
    if settings.trusted_proxy_enabled:
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            candidate = forwarded.split(",")[0].strip()
            try:
                ip = ipaddress.ip_address(candidate)
                remote_host = request.client.host if request.client else "127.0.0.1"
                if _trusted_proxy_allowed(remote_host):
                    return ip
            except ValueError:
                pass
    return ipaddress.ip_address(raw)


def _trusted_proxy_allowed(remote_host: str) -> bool:
    cidrs = settings.trusted_proxy_cidr_list
    if not cidrs:
        return False
    try:
        remote_ip = ipaddress.ip_address(remote_host)
    except ValueError:
        return False
    for cidr in cidrs:
        try:
            if remote_ip in ipaddress.ip_network(cidr, strict=False):
                return True
        except ValueError:
            continue
    return False


def client_ip_for_rate_limit(request: Request) -> str:
    return str(_ip_from_request(request))


async def reset_rate_limits(db: AsyncSession) -> None:
    await db.execute(text("DELETE FROM auth_rate_limit_buckets"))
