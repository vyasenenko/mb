"""Parse and evaluate @canary_unsafe rules from env template comments."""

from __future__ import annotations

import re
from pathlib import Path

_CANARY_UNSAFE = re.compile(r"^@canary_unsafe\s+(.+)$", re.IGNORECASE)
_CANARY_REASON = re.compile(r"^@canary_reason\s+(.+)$", re.IGNORECASE)


def _clean_comment(raw: str) -> str:
    stripped = raw.strip()
    if not stripped.startswith("#"):
        return ""
    return stripped[1:].strip()


def parse_canary_unsafe_rules(path: Path) -> list[dict[str, str | None]]:
    """Return canary rules declared in template comments."""
    rules: list[dict[str, str | None]] = []
    pending_expr: str | None = None

    if not path.is_file():
        return rules

    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        comment = _clean_comment(raw)
        if not comment:
            continue

        unsafe_match = _CANARY_UNSAFE.match(comment)
        if unsafe_match:
            pending_expr = unsafe_match.group(1).strip()
            continue

        reason_match = _CANARY_REASON.match(comment)
        if reason_match and pending_expr:
            rules.append({"expr": pending_expr, "reason": reason_match.group(1).strip()})
            pending_expr = None

    if pending_expr:
        rules.append({"expr": pending_expr, "reason": None})

    return rules


def _parse_condition(part: str) -> tuple[str, str]:
    if "==" in part:
        key, expected = part.split("==", 1)
    elif "=" in part:
        key, expected = part.split("=", 1)
    else:
        raise ValueError(f"Unsupported canary fragment (expected KEY=value): {part!r}")
    return key.strip(), expected.strip().strip('"').strip("'")


def canary_unsafe_matches(env: dict[str, str], expr: str) -> bool:
    """Evaluate a simple `KEY=value && KEY2=value2` canary expression."""
    parts = [part.strip() for part in expr.split("&&") if part.strip()]
    if not parts:
        raise ValueError("Empty canary expression")

    for part in parts:
        key, expected = _parse_condition(part)
        actual = env.get(key, "")
        if actual != expected:
            return False
    return True
