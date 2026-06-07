"""Transactional rollback tests."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.core.auth_context import DEV_SESSION_ID, RequestContext
from app.models.identity import OrganizationRequestCounter
from app.models.integration import IntegrationDelivery
from app.models.outbox import OutboxMessage
from app.models.pickup import PickupEvent, PickupRequest, PickupRequestItem
from app.services.pickup_submission import submit_pickup_request


@pytest.mark.asyncio
async def test_injected_failure_rolls_back(db_session, primary_org):
    client_request_id = uuid.uuid4()
    body = {
        "client_request_id": client_request_id,
        "driver_profile_id": primary_org["driver_profile_id"],
        "warehouse_id": primary_org["warehouse_id"],
        "project_id": primary_org["project_id"],
        "notes": "Test pickup",
        "occurred_at": datetime.now(tz=UTC),
        "offline_created": False,
        "items": [
            {
                "client_line_id": uuid.uuid4(),
                "item_id": primary_org["item_id"],
                "quantity": Decimal("1"),
                "unit": "ea",
            }
        ],
    }
    ctx = RequestContext(
        user_id=uuid.uuid4(),
        organization_id=primary_org["org_id"],
        role="driver",
        actor_type="driver",
        session_id=DEV_SESSION_ID,
        correlation_id=uuid.uuid4(),
    )

    with pytest.raises(RuntimeError, match="Injected failure"):
        await submit_pickup_request(
            db_session,
            ctx,
            body,
            inject_failure_after_insert=True,
        )

    db_session.expire_all()

    assert (
        await db_session.execute(select(func.count()).select_from(PickupRequest))
    ).scalar_one() == 0
    assert (
        await db_session.execute(select(func.count()).select_from(PickupRequestItem))
    ).scalar_one() == 0
    assert (
        await db_session.execute(select(func.count()).select_from(PickupEvent))
    ).scalar_one() == 0
    assert (
        await db_session.execute(select(func.count()).select_from(IntegrationDelivery))
    ).scalar_one() == 0
    assert (
        await db_session.execute(select(func.count()).select_from(OutboxMessage))
    ).scalar_one() == 0

    counter = (
        await db_session.execute(
            select(OrganizationRequestCounter).where(
                OrganizationRequestCounter.organization_id == primary_org["org_id"]
            )
        )
    ).scalar_one()
    assert counter.last_number == 0
