"""Normalized email type allowing demo/local addresses."""

from typing import Annotated

from pydantic import BeforeValidator


def normalize_email(value: str) -> str:
    email = value.strip().lower()
    if "@" not in email or email.startswith("@") or email.endswith("@"):
        raise ValueError("Invalid email address.")
    local, domain = email.rsplit("@", 1)
    if not local or not domain or "." not in domain:
        raise ValueError("Invalid email address.")
    return email


NormalizedEmail = Annotated[str, BeforeValidator(normalize_email)]
