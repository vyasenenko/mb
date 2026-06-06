"""Idempotency canonicalization unit tests."""

import copy
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from app.services.idempotency import compute_idempotency_fingerprint


def _base_body(**overrides):
    body = {
        "client_request_id": uuid4(),
        "driver_profile_id": uuid4(),
        "warehouse_id": uuid4(),
        "project_id": uuid4(),
        "notes": "note",
        "occurred_at": datetime(2026, 6, 6, 12, 0, tzinfo=UTC),
        "offline_created": False,
        "gps_metadata": {"lat": 1, "lon": 2},
        "device_metadata": {"battery": 90},
        "items": [
            {
                "client_line_id": uuid4(),
                "item_id": uuid4(),
                "quantity": Decimal("1"),
                "unit": "ea",
            }
        ],
    }
    body.update(overrides)
    return body


def test_metadata_key_order_equivalent():
    body_a = _base_body(gps_metadata={"b": 2, "a": 1})
    body_b = copy.deepcopy(body_a)
    body_b["gps_metadata"] = {"a": 1, "b": 2}
    assert compute_idempotency_fingerprint(body_a) == compute_idempotency_fingerprint(body_b)


def test_metadata_scalar_type_change_mismatch():
    body_int = _base_body(device_metadata={"level": 1})
    body_str = copy.deepcopy(body_int)
    body_str["device_metadata"] = {"level": "1"}
    assert compute_idempotency_fingerprint(body_int) != compute_idempotency_fingerprint(body_str)


def test_gps_metadata_change_mismatch():
    body_a = _base_body(gps_metadata={"lat": 1.0, "lon": 2.0})
    body_b = copy.deepcopy(body_a)
    body_b["gps_metadata"] = {"lat": 1.5, "lon": 2.0}
    assert compute_idempotency_fingerprint(body_a) != compute_idempotency_fingerprint(body_b)
