"""Membership role snapshot refresh on access issuance."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.enums import MembershipRole
from app.models.identity import OrganizationMembership, User
from tests.conftest import login_user


@pytest.mark.asyncio
async def test_role_change_reflected_on_refresh(
    client: AsyncClient, primary_org: dict[str, Any], db_session
) -> None:
    session = await login_user(client, email=primary_org["email"])
    refresh_token = session["refresh_token"]

    user_result = await db_session.execute(select(User).where(User.email == primary_org["email"]))
    user = user_result.scalar_one()
    membership_result = await db_session.execute(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == primary_org["org_id"],
            OrganizationMembership.user_id == user.id,
        )
    )
    membership = membership_result.scalar_one()
    membership.role = MembershipRole.OPERATOR
    await db_session.commit()

    response = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": refresh_token},
        headers={"X-Client-Platform": "mobile"},
    )
    assert response.status_code == 200
    new_access = response.json()["access_token"]

    me = await client.get("/api/v1/me", headers={"Authorization": f"Bearer {new_access}"})
    assert me.status_code == 200
    assert me.json()["role"] == MembershipRole.OPERATOR
