"""Canonical idempotency fingerprint for pickup submissions."""

import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID


def _normalize_string(value: str | None) -> str | None:
    if value is None:
        return None
    trimmed = value.strip()
    return trimmed if trimmed else None


def _normalize_timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    else:
        value = value.astimezone(UTC)
    return value.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _normalize_decimal(value: Decimal | float | int | str) -> str:
    dec = Decimal(str(value)).quantize(Decimal("0.000001"))
    normalized = format(dec.normalize(), "f")
    if "." in normalized:
        normalized = normalized.rstrip("0").rstrip(".")
    return normalized


def _normalize_json_scalar(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value
    if isinstance(value, str):
        return _normalize_string(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return _normalize_timestamp(value)
    if isinstance(value, Decimal):
        return _normalize_decimal(value)
    return value


def _normalize_json_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _normalize_json_value(v) for k, v in sorted(value.items())}
    if isinstance(value, list):
        return [_normalize_json_value(v) for v in value]
    return _normalize_json_scalar(value)


def _canonicalize_item(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "client_line_id": str(item["client_line_id"]),
        "item_id": str(item["item_id"]),
        "quantity": _normalize_decimal(item["quantity"]),
        "unit": _normalize_string(item.get("unit")),
        "condition": _normalize_string(item.get("condition")),
        "notes": _normalize_string(item.get("notes")),
    }


def build_idempotency_payload(body: dict[str, Any]) -> dict[str, Any]:
    items = [_canonicalize_item(item) for item in body["items"]]
    items.sort(key=lambda row: row["client_line_id"])
    return {
        "client_request_id": str(body["client_request_id"]),
        "driver_profile_id": str(body["driver_profile_id"]),
        "warehouse_id": str(body["warehouse_id"]),
        "project_id": str(body["project_id"]) if body.get("project_id") else None,
        "notes": _normalize_string(body.get("notes")),
        "occurred_at": _normalize_timestamp(body["occurred_at"]),
        "offline_created": bool(body.get("offline_created", False)),
        "gps_metadata": _normalize_json_value(body.get("gps_metadata")),
        "device_metadata": _normalize_json_value(body.get("device_metadata")),
        "items": items,
    }


def compute_idempotency_fingerprint(body: dict[str, Any]) -> str:
    payload = build_idempotency_payload(body)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
