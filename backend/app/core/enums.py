"""Shared domain enumerations."""

from enum import StrEnum


class MembershipRole(StrEnum):
    ORGANIZATION_ADMIN = "organization_admin"
    OPERATOR = "operator"
    DRIVER = "driver"
    AUDITOR = "auditor"


class PickupStatus(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    ACKNOWLEDGED = "acknowledged"
    REJECTED = "rejected"


class IntegrationDeliveryStatus(StrEnum):
    NOT_CONFIGURED = "not_configured"
    PENDING = "pending"
    PROCESSING = "processing"
    SUCCEEDED = "succeeded"
    RETRY_WAIT = "retry_wait"
    FAILED = "failed"
    DEAD_LETTER = "dead_letter"


class PickupEventSource(StrEnum):
    MOBILE = "mobile"
    WEB = "web"
    SYSTEM = "system"
    INTEGRATION = "integration"


class ActorType(StrEnum):
    DRIVER = "driver"
    OPERATOR = "operator"
    ORGANIZATION_ADMIN = "organization_admin"
    AUDITOR = "auditor"
    SYSTEM = "system"


class IntegrationPurpose(StrEnum):
    PICKUP_DELIVERY = "pickup_delivery"
