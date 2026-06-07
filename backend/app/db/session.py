"""Async database session factory."""

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings


def postgres_dsn() -> str:
    return (
        f"postgresql://{settings.postgres_user}:{settings.postgres_password}"
        f"@{settings.postgres_host}:{settings.postgres_port}/{settings.postgres_db}"
    )


engine = create_async_engine(settings.postgres_url, echo=False)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """Yield a write-scoped database session for API handlers."""
    async with async_session() as session:
        yield session


async def get_auth_session() -> AsyncGenerator[AsyncSession, None]:
    """Yield a read-only auth lookup session separate from write transactions."""
    async with async_session() as session:
        yield session
