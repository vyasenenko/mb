"""Pytest configuration and shared fixtures."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

os.environ.setdefault("POSTGRES_HOST", "localhost")
os.environ.setdefault("POSTGRES_PORT", "5432")
os.environ.setdefault("POSTGRES_USER", "agent")
os.environ.setdefault("POSTGRES_PASSWORD", "devpassword")
os.environ["POSTGRES_DB"] = "pickup_test"
os.environ["DEV_AUTH_ENABLED"] = "true"
os.environ["JWT_SECRET"] = "test-jwt-secret-with-32-byte-minimum-length"
os.environ["AUTH_RATE_LIMIT_ENABLED"] = "false"
os.environ["DEMO_PASSWORD_UPGRADE_ENABLED"] = "true"

# isort: split

from alembic.config import Config  # noqa: E402

from alembic import command  # noqa: E402
from app.config import settings  # noqa: E402
from app.db.session import get_auth_session, get_session  # noqa: E402
from app.main import app  # noqa: E402
from app.models.identity import User  # noqa: E402
from app.services.password import DEMO_PASSWORD, hash_password  # noqa: E402
from tests.factories import insert_org_bundle  # noqa: E402


async def login_user(
    client: AsyncClient,
    *,
    email: str,
    password: str = DEMO_PASSWORD,
    organization_id: str | None = None,
    platform: str = "mobile",
) -> dict[str, Any]:
    payload: dict[str, Any] = {"email": email, "password": password}
    if organization_id:
        payload["organization_id"] = organization_id
    response = await client.post(
        "/api/v1/auth/login",
        json=payload,
        headers={"X-Client-Platform": platform},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    return {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token"),
        "headers": {"Authorization": f"Bearer {data['access_token']}"},
    }


async def seed_user_with_password(
    db_session: AsyncSession,
    *,
    org_id: uuid.UUID,
    email: str,
    role: str,
    password: str = DEMO_PASSWORD,
) -> User:
    from app.models.identity import OrganizationMembership

    user = User(
        id=uuid.uuid4(),
        email=email,
        display_name=email.split("@")[0],
        password_hash=hash_password(password),
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()
    membership = OrganizationMembership(
        id=uuid.uuid4(),
        organization_id=org_id,
        user_id=user.id,
        role=role,
        is_active=True,
    )
    db_session.add(membership)
    await db_session.commit()
    return user


TEST_DB = "pickup_test"
MAINTENANCE_URL = (
    f"postgresql+asyncpg://{settings.postgres_user}:{settings.postgres_password}"
    f"@{settings.postgres_host}:{settings.postgres_port}/postgres"
)
TEST_DB_URL = (
    f"postgresql+asyncpg://{settings.postgres_user}:{settings.postgres_password}"
    f"@{settings.postgres_host}:{settings.postgres_port}/{TEST_DB}"
)

TRUNCATE_TABLES = [
    "outbox_messages",
    "integration_deliveries",
    "integration_connections",
    "pickup_events",
    "pickup_signatures",
    "pickup_attachments",
    "pickup_request_items",
    "pickup_requests",
    "auth_rate_limit_buckets",
    "auth_audit_events",
    "organization_invitations",
    "auth_refresh_sessions",
    "organization_request_counters",
    "reference_catalog_versions",
    "items",
    "projects",
    "warehouses",
    "driver_profiles",
    "organization_memberships",
    "users",
    "organizations",
]


def _ensure_test_database() -> None:
    """Create the test database in an isolated subprocess to avoid event-loop pollution."""
    script = f"""
import asyncio
import asyncpg

TEST_DB = {TEST_DB!r}

async def main() -> None:
    conn = await asyncpg.connect(
        "postgresql://{settings.postgres_user}:{settings.postgres_password}"
        "@{settings.postgres_host}:{settings.postgres_port}/postgres"
    )
    try:
        exists = await conn.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = $1",
            TEST_DB,
        )
        if exists is None:
            await conn.execute('CREATE DATABASE "' + TEST_DB + '"')
    finally:
        await conn.close()

asyncio.run(main())
"""
    subprocess.run([sys.executable, "-c", script], check=True)


def _run_alembic_upgrade() -> None:
    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option("sqlalchemy.url", TEST_DB_URL.replace("+asyncpg", ""))
    command.upgrade(alembic_cfg, "head")


async def _truncate_all(session: AsyncSession) -> None:
    for table in TRUNCATE_TABLES:
        await session.execute(text(f"TRUNCATE TABLE {table} RESTART IDENTITY CASCADE"))


@pytest.fixture(scope="session", autouse=True)
def prepare_database() -> None:
    _ensure_test_database()
    _run_alembic_upgrade()


@pytest_asyncio.fixture
async def db_engine():
    engine = create_async_engine(TEST_DB_URL, echo=False)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def session_factory(db_engine):
    return async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)


@pytest_asyncio.fixture(autouse=True)
async def bind_app_db_session(db_engine, session_factory):
    """Keep app.db.session on the same async engine/event loop as the test client."""
    import app.db.session as app_db

    previous_engine = app_db.engine
    previous_factory = app_db.async_session
    app_db.engine = db_engine
    app_db.async_session = session_factory
    yield
    app_db.engine = previous_engine
    app_db.async_session = previous_factory


@pytest.fixture(autouse=True)
def reset_mutable_auth_settings():
    original = {
        "auth_rate_limit_enabled": settings.auth_rate_limit_enabled,
        "auth_rate_limit_login_max": settings.auth_rate_limit_login_max,
        "refresh_reuse_grace_seconds": settings.refresh_reuse_grace_seconds,
        "access_token_ttl_seconds": settings.access_token_ttl_seconds,
        "jwt_clock_skew_seconds": settings.jwt_clock_skew_seconds,
    }
    yield
    settings.auth_rate_limit_enabled = original["auth_rate_limit_enabled"]
    settings.auth_rate_limit_login_max = original["auth_rate_limit_login_max"]
    settings.refresh_reuse_grace_seconds = original["refresh_reuse_grace_seconds"]
    settings.access_token_ttl_seconds = original["access_token_ttl_seconds"]
    settings.jwt_clock_skew_seconds = original["jwt_clock_skew_seconds"]


@pytest_asyncio.fixture(autouse=True)
async def clean_database(session_factory):
    async with session_factory() as session:
        await _truncate_all(session)
        await session.commit()
    yield


@pytest_asyncio.fixture
async def db_session(session_factory) -> AsyncGenerator[AsyncSession, None]:
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def client(session_factory) -> AsyncGenerator[AsyncClient, None]:
    async def override_session() -> AsyncGenerator[AsyncSession, None]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_auth_session] = override_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def primary_org(db_session: AsyncSession) -> dict[str, Any]:
    return await insert_org_bundle(
        db_session,
        slug_prefix="primary",
        email_prefix="driver",
        with_integration=True,
    )


@pytest_asyncio.fixture
async def no_integration_org(db_session: AsyncSession) -> dict[str, Any]:
    return await insert_org_bundle(
        db_session,
        slug_prefix="noint",
        email_prefix="driver-noint",
        with_integration=False,
    )


def pickup_payload(
    org: dict[str, Any],
    client_request_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    return {
        "client_request_id": str(client_request_id or uuid.uuid4()),
        "driver_profile_id": str(org["driver_profile_id"]),
        "warehouse_id": str(org["warehouse_id"]),
        "project_id": str(org["project_id"]),
        "notes": "Test pickup",
        "occurred_at": datetime.now(tz=UTC).isoformat().replace("+00:00", "Z"),
        "offline_created": False,
        "items": [
            {
                "client_line_id": str(uuid.uuid4()),
                "item_id": str(org["item_id"]),
                "quantity": "1",
                "unit": "ea",
            }
        ],
    }


def auth_headers(org: dict[str, Any]) -> dict[str, str]:
    return {
        "Authorization": f"Bearer dev:{org['email']}",
        "X-Organization-Id": str(org["org_id"]),
    }
