"""Pytest configuration and shared fixtures."""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime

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

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

from app.config import settings  # noqa: E402
from app.db.session import get_auth_session, get_session  # noqa: E402
from app.main import app  # noqa: E402
from tests.factories import insert_org_bundle  # noqa: E402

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


async def _ensure_test_database() -> None:
    engine = create_async_engine(MAINTENANCE_URL, isolation_level="AUTOCOMMIT")
    async with engine.connect() as conn:
        exists = await conn.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :name"),
            {"name": TEST_DB},
        )
        if exists.scalar_one_or_none() is None:
            await conn.execute(text(f'CREATE DATABASE "{TEST_DB}"'))
    await engine.dispose()


def _run_alembic_upgrade() -> None:
    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option("sqlalchemy.url", TEST_DB_URL.replace("+asyncpg", ""))
    command.upgrade(alembic_cfg, "head")


async def _truncate_all(session: AsyncSession) -> None:
    for table in TRUNCATE_TABLES:
        await session.execute(text(f"TRUNCATE TABLE {table} RESTART IDENTITY CASCADE"))


@pytest.fixture(scope="session", autouse=True)
def prepare_database() -> None:
    asyncio.run(_ensure_test_database())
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
async def primary_org(db_session: AsyncSession) -> dict:
    return await insert_org_bundle(
        db_session,
        slug_prefix="primary",
        email_prefix="driver",
        with_integration=True,
    )


@pytest_asyncio.fixture
async def no_integration_org(db_session: AsyncSession) -> dict:
    return await insert_org_bundle(
        db_session,
        slug_prefix="noint",
        email_prefix="driver-noint",
        with_integration=False,
    )


def pickup_payload(org: dict, client_request_id: uuid.UUID | None = None) -> dict:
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


def auth_headers(org: dict) -> dict[str, str]:
    return {
        "Authorization": f"Bearer dev:{org['email']}",
        "X-Organization-Id": str(org["org_id"]),
    }
