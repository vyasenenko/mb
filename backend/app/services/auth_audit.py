"""Auth audit event persistence."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import async_session
from app.models.auth import AuthAuditEvent


async def record_auth_audit(
    db: AsyncSession,
    *,
    event_type: str,
    organization_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    ip_hash: str | None = None,
    user_agent: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    db.add(
        AuthAuditEvent(
            organization_id=organization_id,
            user_id=user_id,
            event_type=event_type,
            ip_hash=ip_hash,
            user_agent=user_agent,
            metadata_=metadata or {},
        )
    )
    await db.flush()


async def record_auth_audit_best_effort(
    *,
    event_type: str,
    organization_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    ip_hash: str | None = None,
    user_agent: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    try:
        async with async_session() as session:
            async with session.begin():
                await record_auth_audit(
                    session,
                    event_type=event_type,
                    organization_id=organization_id,
                    user_id=user_id,
                    ip_hash=ip_hash,
                    user_agent=user_agent,
                    metadata=metadata,
                )
    except Exception:
        pass
