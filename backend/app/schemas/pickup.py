"""Pickup API schemas."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class PickupItemSubmit(BaseModel):
    client_line_id: UUID
    item_id: UUID
    quantity: Decimal = Field(gt=0)
    unit: str | None = None
    condition: str | None = None
    notes: str | None = None


class PickupSubmitRequest(BaseModel):
    client_request_id: UUID
    driver_profile_id: UUID
    warehouse_id: UUID
    project_id: UUID | None = None
    notes: str | None = None
    occurred_at: datetime
    offline_created: bool = False
    gps_metadata: dict[str, Any] | None = None
    device_metadata: dict[str, Any] | None = None
    items: list[PickupItemSubmit] = Field(min_length=1)

    @field_validator("occurred_at")
    @classmethod
    def validate_occurred_at_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
            raise ValueError("occurred_at must be timezone-aware")
        return value.astimezone(UTC)


class PickupItemResponse(BaseModel):
    id: UUID
    client_line_id: UUID
    item_id: UUID
    quantity: Decimal
    unit: str
    condition: str | None = None
    notes: str | None = None


class PickupResponse(BaseModel):
    id: UUID
    organization_id: UUID
    client_request_id: UUID
    request_number: str
    status: str
    integration_status: str
    revision: int
    occurred_at: datetime
    submitted_at: datetime
    offline_created: bool
    notes: str | None = None
    driver_profile_id: UUID
    warehouse_id: UUID
    project_id: UUID | None = None
    gps_metadata: dict[str, Any] | None = None
    device_metadata: dict[str, Any] | None = None
    items: list[PickupItemResponse]
    created_at: datetime
    updated_at: datetime


class PickupEventResponse(BaseModel):
    id: UUID
    sequence: int
    event_type: str
    actor_type: str
    actor_id: UUID | None = None
    source: str
    occurred_at: datetime
    prior_status: str | None = None
    new_status: str | None = None
    payload: dict[str, Any]
    correlation_id: UUID | None = None
    created_at: datetime
