"""API v1 router aggregation."""

from fastapi import APIRouter

from app.api.v1.pickup_requests import router as pickup_requests_router

router = APIRouter(prefix="/api/v1")
router.include_router(pickup_requests_router)
