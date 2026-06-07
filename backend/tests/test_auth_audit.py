"""Auth audit transaction semantics."""

from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_login_failure_audit_best_effort(client: AsyncClient) -> None:
    with patch(
        "app.services.auth_service.record_auth_audit_best_effort",
        new_callable=AsyncMock,
    ) as audit_mock:
        response = await client.post(
            "/api/v1/auth/login",
            json={"email": "missing@demo.local", "password": "wrong"},
            headers={"X-Client-Platform": "mobile"},
        )
        assert response.status_code == 401
        audit_mock.assert_awaited()
