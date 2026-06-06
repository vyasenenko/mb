"""API error envelope schemas."""

from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
    correlation_id: UUID


class ErrorEnvelope(BaseModel):
    error: ErrorBody
