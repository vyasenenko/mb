"""Shared API schema primitives."""

from pydantic import BaseModel

from app.config import settings


class HealthResponse(BaseModel):
    status: str = "ok"
    version: str = settings.app_version
