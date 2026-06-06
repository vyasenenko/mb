"""Derive pickup event source from authenticated actor."""

from app.core.enums import ActorType, PickupEventSource


def event_source_for_actor(actor_type: str) -> str:
    if actor_type == ActorType.DRIVER:
        return PickupEventSource.MOBILE
    if actor_type in {
        ActorType.OPERATOR,
        ActorType.ORGANIZATION_ADMIN,
        ActorType.AUDITOR,
    }:
        return PickupEventSource.WEB
    return PickupEventSource.SYSTEM
