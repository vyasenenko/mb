"""Shared SQLAlchemy column types."""

from sqlalchemy import DateTime

UTCDateTime = DateTime(timezone=True)
