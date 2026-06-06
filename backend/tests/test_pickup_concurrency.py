"""Concurrent pickup submission tests."""

import asyncio
import uuid

import pytest
from sqlalchemy import func, select

from app.models.identity import OrganizationRequestCounter
from app.models.pickup import PickupRequest
from tests.conftest import auth_headers, pickup_payload
from tests.factories import insert_org_bundle


@pytest.mark.asyncio
async def test_concurrent_duplicate_submit(client, primary_org, db_session):
    client_request_id = uuid.uuid4()
    payload = pickup_payload(primary_org, client_request_id=client_request_id)
    headers = {
        **auth_headers(primary_org),
        "Idempotency-Key": payload["client_request_id"],
    }

    async def submit():
        return await client.post("/api/v1/pickup-requests", json=payload, headers=headers)

    results = await asyncio.gather(submit(), submit())
    status_codes = sorted(response.status_code for response in results)
    assert status_codes == [200, 201]

    db_session.expire_all()
    count = (await db_session.execute(select(func.count()).select_from(PickupRequest))).scalar_one()
    counter = (
        await db_session.execute(
            select(OrganizationRequestCounter).where(
                OrganizationRequestCounter.organization_id == primary_org["org_id"]
            )
        )
    ).scalar_one()
    assert count == 1
    assert counter.last_number == 1


@pytest.mark.asyncio
async def test_parallel_first_submit_for_new_org(client, db_session):
    org = await insert_org_bundle(
        db_session,
        slug_prefix="fresh",
        email_prefix="fresh",
        with_integration=False,
        with_counter=False,
    )
    payload = pickup_payload(org)
    headers = {**auth_headers(org), "Idempotency-Key": payload["client_request_id"]}

    results = await asyncio.gather(
        client.post("/api/v1/pickup-requests", json=payload, headers=headers),
        client.post("/api/v1/pickup-requests", json=payload, headers=headers),
    )

    assert sorted(r.status_code for r in results) == [200, 201]
    db_session.expire_all()
    counter = (
        await db_session.execute(
            select(OrganizationRequestCounter).where(
                OrganizationRequestCounter.organization_id == org["org_id"]
            )
        )
    ).scalar_one()
    assert counter.last_number == 1
