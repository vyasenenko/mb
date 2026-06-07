"""Auth model alignment constraints.

Revision ID: 003
Revises: 002
Create Date: 2026-06-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: str | None = "002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_auth_refresh_sessions_replaced_by_id",
        "auth_refresh_sessions",
        ["replaced_by_id"],
    )
    op.create_check_constraint(
        "chk_auth_refresh_sessions_client_platform",
        "auth_refresh_sessions",
        "client_platform IN ('web', 'mobile')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "chk_auth_refresh_sessions_client_platform",
        "auth_refresh_sessions",
        type_="check",
    )
    op.drop_index("ix_auth_refresh_sessions_replaced_by_id", table_name="auth_refresh_sessions")
