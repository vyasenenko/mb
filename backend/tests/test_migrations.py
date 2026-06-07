"""Alembic migration cycle tests."""

from alembic.config import Config

from alembic import command
from tests.conftest import TEST_DB_URL


def test_upgrade_and_downgrade_cycle() -> None:
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", TEST_DB_URL.replace("+asyncpg", ""))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
