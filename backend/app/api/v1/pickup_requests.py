"""Pickup request API endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_context import RequestContext
from app.core.enums import IntegrationDeliveryStatus
from app.core.errors import AppError
from app.core.permissions import require_permission
from app.db.session import get_session
from app.models.integration import IntegrationDelivery
from app.schemas.pickup import PickupEventResponse, PickupResponse, PickupSubmitRequest
from app.services.pickup_queries import (
    find_pickup_by_client_id,
    get_pickup_by_id,
    list_pickup_events,
)
from app.services.pickup_submission import build_pickup_response, submit_pickup_request

router = APIRouter(tags=["pickup-requests"])


def _validate_idempotency_key(idempotency_key: str | None, client_request_id: UUID) -> None:
    if not idempotency_key:
        raise AppError(
            code="pickup.idempotency_key_required",
            message="Idempotency-Key header is required.",
            http_status=422,
        )
    try:
        key_uuid = UUID(idempotency_key)
    except ValueError as exc:
        raise AppError(
            code="pickup.idempotency_key_invalid",
            message="Idempotency-Key must be a UUID.",
            http_status=422,
        ) from exc
    if key_uuid != client_request_id:
        raise AppError(
            code="pickup.idempotency_key_mismatch",
            message="Idempotency-Key must equal client_request_id.",
            http_status=422,
        )


async def _pickup_response_for(session: AsyncSession, pickup_id: UUID, pickup) -> PickupResponse:
    delivery_result = await session.execute(
        select(IntegrationDelivery).where(IntegrationDelivery.pickup_request_id == pickup_id)
    )
    has_delivery = delivery_result.scalar_one_or_none() is not None
    integration_status = (
        IntegrationDeliveryStatus.PENDING
        if has_delivery
        else IntegrationDeliveryStatus.NOT_CONFIGURED
    )
    data = await build_pickup_response(session, pickup, integration_status)
    return PickupResponse.model_validate(data)


@router.post("/pickup-requests", response_model=PickupResponse)
async def create_pickup_request(
    payload: PickupSubmitRequest,
    response: Response,
    ctx: RequestContext = Depends(require_permission("pickup.submit")),
    session: AsyncSession = Depends(get_session),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> PickupResponse:
    _validate_idempotency_key(idempotency_key, payload.client_request_id)
    line_ids = [item.client_line_id for item in payload.items]
    if len(line_ids) != len(set(line_ids)):
        raise AppError(
            code="pickup.duplicate_client_line_id",
            message="Duplicate client_line_id within request.",
            http_status=422,
        )
    body = payload.model_dump(mode="python")
    result, status_code = await submit_pickup_request(session, ctx, body)
    response.status_code = status_code
    return PickupResponse.model_validate(result)


@router.get("/pickup-requests/by-client-id/{client_request_id}", response_model=PickupResponse)
async def get_pickup_by_client_id(
    client_request_id: UUID,
    ctx: RequestContext = Depends(require_permission("pickup.read")),
    session: AsyncSession = Depends(get_session),
) -> PickupResponse:
    pickup = await find_pickup_by_client_id(session, ctx.organization_id, client_request_id)
    if pickup is None:
        raise AppError(
            code="pickup.not_found",
            message="Pickup request not found.",
            http_status=404,
        )
    return await _pickup_response_for(session, pickup.id, pickup)


@router.get("/pickup-requests/{pickup_request_id}", response_model=PickupResponse)
async def get_pickup_request(
    pickup_request_id: UUID,
    ctx: RequestContext = Depends(require_permission("pickup.read")),
    session: AsyncSession = Depends(get_session),
) -> PickupResponse:
    pickup = await get_pickup_by_id(session, ctx.organization_id, pickup_request_id)
    if pickup is None:
        raise AppError(
            code="pickup.not_found",
            message="Pickup request not found.",
            http_status=404,
        )
    return await _pickup_response_for(session, pickup.id, pickup)


@router.get(
    "/pickup-requests/{pickup_request_id}/events",
    response_model=list[PickupEventResponse],
)
async def get_pickup_events(
    pickup_request_id: UUID,
    ctx: RequestContext = Depends(require_permission("pickup.read")),
    session: AsyncSession = Depends(get_session),
) -> list[PickupEventResponse]:
    pickup = await get_pickup_by_id(session, ctx.organization_id, pickup_request_id)
    if pickup is None:
        raise AppError(
            code="pickup.not_found",
            message="Pickup request not found.",
            http_status=404,
        )
    events = await list_pickup_events(session, ctx.organization_id, pickup_request_id)
    return [PickupEventResponse.model_validate(event, from_attributes=True) for event in events]
