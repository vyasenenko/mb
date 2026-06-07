"""Membership admin audit rollback semantics."""

from typing import Any
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.enums import MembershipRole
from app.models.identity import OrganizationMembership
from tests.conftest import login_user, seed_user_with_password


@pytest.mark.asyncio
async def test_membership_update_rolls_back_when_audit_fails(
    client: AsyncClient,
    primary_org: dict[str, Any],
    session_factory,
) -> None:
    admin_email = f"admin-rb-{primary_org['org_id'].hex[:8]}@demo.local"
    target_email = f"target-{primary_org['org_id'].hex[:8]}@demo.local"
    async with session_factory() as seed_session:
        await seed_user_with_password(
            seed_session,
            org_id=primary_org["org_id"],
            email=admin_email,
            role=MembershipRole.ORGANIZATION_ADMIN,
        )
        target = await seed_user_with_password(
            seed_session,
            org_id=primary_org["org_id"],
            email=target_email,
            role=MembershipRole.OPERATOR,
        )
        membership_result = await seed_session.execute(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == primary_org["org_id"],
                OrganizationMembership.user_id == target.id,
            )
        )
        membership = membership_result.scalar_one()

    session = await login_user(client, email=admin_email)

    with patch(
        "app.services.membership_admin.record_auth_audit",
        side_effect=RuntimeError("audit failed"),
    ):
        response = await client.patch(
            f"/api/v1/organizations/current/members/{membership.id}",
            json={"role": MembershipRole.AUDITOR},
            headers=session["headers"],
        )
        assert response.status_code == 500

    async with session_factory() as verify_session:
        refreshed = await verify_session.execute(
            select(OrganizationMembership).where(OrganizationMembership.id == membership.id)
        )
        row = refreshed.scalar_one()
    assert row.role == MembershipRole.OPERATOR
