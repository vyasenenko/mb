#!/usr/bin/env python3
"""
Compare environment-like files against templates.

Supported inputs:
- dotenv files: .env, .env.example, frontend/.env.local
- Kubernetes ConfigMap/Secret YAML files with data/stringData blocks
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.env_canary import canary_unsafe_matches, parse_canary_unsafe_rules  # noqa: E402

# Match a single env assignment line (KEY=value), optional leading whitespace and export.
_ENV_LINE = re.compile(
    r"^\s*(?:export\s+)?(?P<key>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?P<value>.*)\s*$"
)
_YAML_ENV_LINE = re.compile(r"^\s*(?P<key>[A-Za-z_][A-Za-z0-9_]*)\s*:\s*(?P<value>.*)\s*$")
_PRIORITY_MARK = re.compile(r"\bP(?P<level>[0-3])\b")
_METADATA_LINE = re.compile(r"^@(?P<name>[a-zA-Z_][a-zA-Z0-9_-]*)\s*:?\s*(?P<value>.*)$")

KNOWN_EXTRA_KEYS = {
    "NEXT_PUBLIC_API_URL": "frontend: также допустим в корневом .env для docker-compose",
    "ANTHROPIC_API_KEY": "legacy: AI-agent runtime; не используется pickup backend Phase 01",
    "OPENAI_API_KEY": "legacy: AI-agent runtime; не используется pickup backend Phase 01",
    "QDRANT_HOST": "legacy: vector store из AI-agent; удалён из compose",
    "QDRANT_PORT": "legacy: vector store из AI-agent; удалён из compose",
    "QDRANT_COLLECTION": "legacy: vector store из AI-agent; удалён из compose",
    "LANGCHAIN_API_KEY": "legacy: LangSmith tracing из AI-agent",
    "LANGCHAIN_TRACING_V2": "legacy: LangSmith tracing из AI-agent",
    "LANGCHAIN_PROJECT": "legacy: LangSmith tracing из AI-agent",
    "ELEVENLABS_API_KEY": "legacy: media generation из AI-agent",
    "API_SECRET_KEY": "legacy: AI-agent internal secret; не используется pickup backend Phase 01",
    "PRIMARY_MODEL": "legacy: AI-agent LLM config; не используется pickup backend Phase 01",
    "FALLBACK_MODEL": "legacy: AI-agent LLM config; не используется pickup backend Phase 01",
    "ELEVENLABS_DEFAULT_VOICE_ID": "legacy: media generation из AI-agent",
}


class Palette:
    """Small ANSI palette for readable terminal reports."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled
        self.reset = "\033[0m" if enabled else ""
        self.bold = "\033[1m" if enabled else ""
        self.dim = "\033[2m" if enabled else ""
        self.red = "\033[31m" if enabled else ""
        self.green = "\033[32m" if enabled else ""
        self.yellow = "\033[33m" if enabled else ""
        self.blue = "\033[34m" if enabled else ""
        self.magenta = "\033[35m" if enabled else ""
        self.cyan = "\033[36m" if enabled else ""

    def paint(self, text: str, *styles: str) -> str:
        if not self.enabled:
            return text
        return "".join(styles) + text + self.reset


def should_use_color(mode: str) -> bool:
    if mode == "always":
        return True
    if mode == "never":
        return False
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    return sys.stdout.isatty()


def parse_env_file(path: Path) -> dict[str, str]:
    """Parse KEY=value pairs; later lines override earlier ones (same as typical dotenv)."""
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = _ENV_LINE.match(raw)
        if not m:
            continue
        key = m.group("key")
        value = m.group("value")
        # Strip optional surrounding quotes (single pass)
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        out[key] = value
    return out


def parse_k8s_yaml_env(path: Path) -> dict[str, str]:
    """Parse top-level keys inside Kubernetes data/stringData blocks.

    This intentionally avoids a PyYAML dependency: for ConfigMap/Secret manifests we only
    need KEY: value entries from data-like sections.
    """
    out: dict[str, str] = {}
    if not path.is_file():
        return out

    in_data_block = False
    data_indent: int | None = None

    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue

        indent = len(raw) - len(raw.lstrip(" "))
        if re.match(r"^(data|stringData):\s*$", stripped):
            in_data_block = True
            data_indent = indent
            continue

        if in_data_block and data_indent is not None and indent <= data_indent:
            in_data_block = False
            data_indent = None

        if not in_data_block:
            continue

        m = re.match(r"^\s*(?P<key>[A-Za-z_][A-Za-z0-9_]*)\s*:\s*(?P<value>.*)\s*$", raw)
        if not m:
            continue
        value = m.group("value").strip()
        if " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        out[m.group("key")] = value

    return out


def parse_key_file(path: Path) -> dict[str, str]:
    if path.suffix.lower() in {".yaml", ".yml"}:
        return parse_k8s_yaml_env(path)
    return parse_env_file(path)


def clean_comment(raw: str) -> str:
    comment = raw.strip()
    if not comment.startswith("#"):
        return ""
    comment = comment[1:].strip()
    if not comment:
        return ""
    if set(comment) <= {"=", "-", " "}:
        return ""
    return comment


def parse_env_comments(path: Path) -> dict[str, list[str]]:
    """Return contiguous comment lines immediately above each dotenv key."""
    comments_by_key: dict[str, list[str]] = {}
    pending: list[str] = []

    if not path.is_file():
        return comments_by_key

    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = raw.strip()
        if not stripped:
            pending = []
            continue
        if stripped.startswith("#"):
            comment = clean_comment(raw)
            if comment and not metadata_from_comment(raw):
                pending.append(comment)
            continue
        m = _ENV_LINE.match(raw)
        if m:
            if pending:
                comments_by_key[m.group("key")] = pending[:]
            pending = []
            continue
        pending = []

    return comments_by_key


def parse_k8s_yaml_comments(path: Path) -> dict[str, list[str]]:
    """Return contiguous comment lines immediately above each data/stringData key."""
    comments_by_key: dict[str, list[str]] = {}
    pending: list[str] = []
    in_data_block = False
    data_indent: int | None = None

    if not path.is_file():
        return comments_by_key

    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = raw.strip()
        indent = len(raw) - len(raw.lstrip(" "))

        if not stripped:
            pending = []
            continue

        if re.match(r"^(data|stringData):\s*$", stripped):
            in_data_block = True
            data_indent = indent
            pending = []
            continue

        if in_data_block and data_indent is not None and indent <= data_indent:
            in_data_block = False
            data_indent = None
            pending = []

        if not in_data_block:
            continue

        if stripped.startswith("#"):
            comment = clean_comment(raw)
            if comment and not metadata_from_comment(raw):
                pending.append(comment)
            continue

        m = _YAML_ENV_LINE.match(raw)
        if m:
            if pending:
                comments_by_key[m.group("key")] = pending[:]
            pending = []
            continue

        pending = []

    return comments_by_key


def parse_key_comments(path: Path) -> dict[str, list[str]]:
    if path.suffix.lower() in {".yaml", ".yml"}:
        return parse_k8s_yaml_comments(path)
    return parse_env_comments(path)


def warn_placeholder_values(actual: dict[str, str], palette: Palette) -> list[str]:
    warnings: list[str] = []
    if actual.get("POSTGRES_PASSWORD", "").strip() in {
        "",
        "changeme_in_production",
        "changeme",
        "devpassword",
    } and actual.get("APP_ENVIRONMENT", "development").strip().lower() == "production":
        warnings.append("POSTGRES_PASSWORD looks like a dev placeholder in production")
    if actual.get("DEV_AUTH_ENABLED", "").strip().lower() == "true":
        if actual.get("APP_ENVIRONMENT", "development").strip().lower() == "production":
            warnings.append("DEV_AUTH_ENABLED=true is unsafe for production")
    for warning in warnings:
        print(palette.paint("⚠️  " + warning, palette.yellow, palette.bold))
    return warnings


def metadata_from_comment(raw: str) -> tuple[str, str] | None:
    comment = clean_comment(raw)
    if not comment:
        return None
    match = _METADATA_LINE.match(comment)
    if not match:
        return None
    return match.group("name").strip().lower(), match.group("value").strip()


def priority_from_comment(raw: str) -> str | None:
    comment = clean_comment(raw)
    if not comment:
        return None
    meta = metadata_from_comment(raw)
    if meta and meta[0] == "priority":
        match = _PRIORITY_MARK.search(meta[1])
        return f"P{match.group('level')}" if match else None
    match = _PRIORITY_MARK.search(comment)
    if not match:
        return None
    return f"P{match.group('level')}"


def parse_env_metadata(path: Path) -> dict[str, dict[str, str]]:
    metadata_by_key: dict[str, dict[str, str]] = {}
    pending: dict[str, str] = {}

    if not path.is_file():
        return metadata_by_key

    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = raw.strip()
        if not stripped:
            pending = {}
            continue
        if stripped.startswith("#"):
            meta = metadata_from_comment(raw)
            if meta:
                pending[meta[0]] = meta[1] or "true"
            continue
        m = _ENV_LINE.match(raw)
        if m:
            if pending:
                metadata_by_key[m.group("key")] = pending.copy()
            pending = {}
            continue
        pending = {}

    return metadata_by_key


def parse_k8s_yaml_metadata(path: Path) -> dict[str, dict[str, str]]:
    metadata_by_key: dict[str, dict[str, str]] = {}
    pending: dict[str, str] = {}
    in_data_block = False
    data_indent: int | None = None

    if not path.is_file():
        return metadata_by_key

    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = raw.strip()
        indent = len(raw) - len(raw.lstrip(" "))

        if not stripped:
            pending = {}
            continue

        if re.match(r"^(data|stringData):\s*$", stripped):
            in_data_block = True
            data_indent = indent
            pending = {}
            continue

        if in_data_block and data_indent is not None and indent <= data_indent:
            in_data_block = False
            data_indent = None
            pending = {}

        if not in_data_block:
            continue

        if stripped.startswith("#"):
            meta = metadata_from_comment(raw)
            if meta:
                pending[meta[0]] = meta[1] or "true"
            continue

        m = _YAML_ENV_LINE.match(raw)
        if m:
            if pending:
                metadata_by_key[m.group("key")] = pending.copy()
            pending = {}
            continue

        pending = {}

    return metadata_by_key


def parse_key_metadata(path: Path) -> dict[str, dict[str, str]]:
    if path.suffix.lower() in {".yaml", ".yml"}:
        return parse_k8s_yaml_metadata(path)
    return parse_env_metadata(path)


def parse_env_priorities(path: Path) -> dict[str, str]:
    priorities: dict[str, str] = {}
    current_priority: str | None = None

    if not path.is_file():
        return priorities

    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = raw.strip()
        if stripped.startswith("#"):
            found = priority_from_comment(raw)
            if found:
                current_priority = found
            continue
        m = _ENV_LINE.match(raw)
        if m and current_priority:
            priorities[m.group("key")] = current_priority

    return priorities


def parse_k8s_yaml_priorities(path: Path) -> dict[str, str]:
    priorities: dict[str, str] = {}
    current_priority: str | None = None
    in_data_block = False
    data_indent: int | None = None

    if not path.is_file():
        return priorities

    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = raw.strip()
        indent = len(raw) - len(raw.lstrip(" "))

        if re.match(r"^(data|stringData):\s*$", stripped):
            in_data_block = True
            data_indent = indent
            current_priority = None
            continue

        if in_data_block and data_indent is not None and indent <= data_indent:
            in_data_block = False
            data_indent = None
            current_priority = None

        if not in_data_block:
            continue

        if stripped.startswith("#"):
            found = priority_from_comment(raw)
            if found:
                current_priority = found
            continue

        m = _YAML_ENV_LINE.match(raw)
        if m and current_priority:
            priorities[m.group("key")] = current_priority

    return priorities


def parse_key_priorities(path: Path) -> dict[str, str]:
    if path.suffix.lower() in {".yaml", ".yml"}:
        return parse_k8s_yaml_priorities(path)
    return parse_env_priorities(path)


def apply_metadata_priorities(
    priorities: dict[str, str], metadata: dict[str, dict[str, str]]
) -> dict[str, str]:
    out = priorities.copy()
    for key, values in metadata.items():
        priority = values.get("priority")
        if not priority:
            continue
        match = _PRIORITY_MARK.search(priority)
        if match:
            out[key] = f"P{match.group('level')}"
    return out


def priority_label(priority: str | None) -> tuple[str, str]:
    if priority == "P0":
        return "🚨 PROD-URGENT: дефолт/пустое значение нельзя считать production-ready", "red"
    if priority == "P1":
        return "⚠️ PROD-IMPORTANT: нужно проверить перед production rollout", "yellow"
    if priority == "P2":
        return "🔎 FEATURE/ROLLOUT: влияет на качество, фичи или поведение", "blue"
    if priority == "P3":
        return "🛠️ TUNING: диагностика, лимиты или тонкая настройка", "magenta"
    return "", ""


def palette_color(palette: Palette, color_name: str) -> str:
    return {
        "red": palette.red,
        "yellow": palette.yellow,
        "blue": palette.blue,
        "magenta": palette.magenta,
    }.get(color_name, palette.dim)


def boolish(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "y", "on", "required"}


def parse_backend_defaults(path: Path) -> dict[str, str]:
    """Extract Settings field defaults from a pydantic BaseSettings config file."""
    if not path.is_file():
        return {}

    try:
        module = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return {}

    settings_class = None
    for node in module.body:
        if isinstance(node, ast.ClassDef) and node.name == "Settings":
            settings_class = node
            break
    if settings_class is None:
        return {}

    defaults: dict[str, str] = {}
    for node in settings_class.body:
        if not isinstance(node, ast.AnnAssign) or not isinstance(node.target, ast.Name):
            continue
        key = node.target.id.upper()
        if node.value is None:
            continue
        try:
            rendered = ast.unparse(node.value)
        except Exception:
            continue
        defaults[key] = rendered
    return defaults


def print_key_report_item(
    key: str,
    color: str,
    palette: Palette,
    descriptions: dict[str, list[str]],
    defaults: dict[str, str],
    priorities: dict[str, str],
    metadata: dict[str, dict[str, str]],
) -> None:
    print(f"  {palette.paint('-', color)} {palette.paint(key, color)}")
    key_metadata = metadata.get(key, {})
    label, label_color_name = priority_label(priorities.get(key))
    if label:
        label_color = palette_color(palette, label_color_name)
        print(f"    {palette.paint('↳', label_color)} {palette.paint(label, label_color, palette.bold)}")
    badges: list[str] = []
    if boolish(key_metadata.get("prod_required")):
        badges.append("prod_required")
    if boolish(key_metadata.get("secret")):
        badges.append("secret")
    if key_metadata.get("replaces"):
        badges.append(f"replaces: {key_metadata['replaces']}")
    if badges:
        print(f"    {palette.paint('↳', palette.magenta)} {palette.paint('metadata: ' + ', '.join(badges), palette.magenta)}")
    source = key_metadata.get("source", "").strip()
    if source:
        print(
            f"    {palette.paint('↳', palette.cyan)} "
            f"{palette.paint('Получить (outside): ', palette.dim)}"
            f"{palette.paint(source, palette.cyan, palette.bold)}"
        )
    source_local = key_metadata.get("source_local", "").strip()
    if source_local:
        print(
            f"    {palette.paint('↳', palette.cyan)} "
            f"{palette.paint('Сгенерировать локально: ', palette.dim)}"
            f"{palette.paint(source_local, palette.cyan)}"
        )
    if key in defaults:
        print(
            f"    {palette.paint('↳', palette.dim)} "
            f"{palette.paint('Не блокирует загрузку: в коде есть default = ', palette.dim)}"
            f"{palette.paint(defaults[key], palette.cyan)}"
        )
    for line in descriptions.get(key, []):
        print(f"    {palette.paint('↳', palette.dim)} {palette.paint(line, palette.dim)}")


def classify_extra_key(key: str) -> str:
    if key in KNOWN_EXTRA_KEYS:
        return KNOWN_EXTRA_KEYS[key]
    if key.startswith("NEXT_PUBLIC_"):
        return "frontend: вероятно, ключ должен жить во frontend/.env.local"
    if key.startswith("PLAYWRIGHT_") or key in {"CI", "NODE_ENV"}:
        return "tooling: ключ для frontend tooling/test runner, не backend Settings"
    return "unknown: backend Settings этот ключ не читает; проверьте, не legacy ли это"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="List variables from a template that are missing or empty in another env-like file"
    )
    root = Path(__file__).resolve().parents[1]
    parser.add_argument(
        "--example",
        type=Path,
        default=root / ".env.example",
        help="Path to .env.example (default: repo root)",
    )
    parser.add_argument(
        "--env",
        type=Path,
        default=root / ".env",
        help="Path to actual env/config file (default: repo root .env)",
    )
    parser.add_argument(
        "--allow-empty",
        action="append",
        default=[],
        metavar="KEY",
        help="Key that is allowed to be present with an empty value. Can be passed multiple times.",
    )
    parser.add_argument(
        "--ignore",
        action="append",
        default=[],
        metavar="KEY",
        help="Key to ignore completely while comparing. Can be passed multiple times.",
    )
    parser.add_argument(
        "--ignore-keys-from",
        action="append",
        default=[],
        type=Path,
        metavar="PATH",
        help="Ignore every key parsed from another env-like file. Can be passed multiple times.",
    )
    parser.add_argument(
        "--restrict-to-keys-from",
        action="append",
        default=[],
        type=Path,
        metavar="PATH",
        help=(
            "Keep only template keys that also appear in another env-like file "
            "(e.g. secrets.example.yaml for Secret checks). Can be passed multiple times."
        ),
    )
    parser.add_argument(
        "--merge-env-from",
        action="append",
        default=[],
        type=Path,
        metavar="PATH",
        help=(
            "Merge keys from other env-like files for @canary_unsafe evaluation only "
            "(e.g. ConfigMap + Secret together in Kubernetes)."
        ),
    )
    parser.add_argument(
        "--show-extra",
        action="store_true",
        help="Also print keys that exist in --env but not in --example.",
    )
    parser.add_argument(
        "--fail-on-extra",
        action="store_true",
        help="Return non-zero when --env contains keys that are not in --example.",
    )
    parser.add_argument(
        "--color",
        choices=("auto", "always", "never"),
        default="auto",
        help="Colorize output: auto, always, or never (default: auto).",
    )
    parser.add_argument(
        "--no-descriptions",
        action="store_true",
        help="Do not print comments from the template under missing/empty keys.",
    )
    parser.add_argument(
        "--backend-config",
        type=Path,
        default=None,
        help="Optional backend Settings file; prints code defaults for missing/empty keys.",
    )
    parser.add_argument(
        "--no-defaults",
        action="store_true",
        help="Do not print backend code defaults under missing/empty keys.",
    )
    parser.add_argument(
        "--strict-canary",
        action="store_true",
        help="Return exit code 2 when @canary_unsafe rules match the target env.",
    )
    args = parser.parse_args()
    palette = Palette(should_use_color(args.color))

    example_path: Path = args.example
    env_path: Path = args.env

    if not example_path.is_file():
        print(
            palette.paint("Ошибка: ", palette.red, palette.bold)
            + f"файл не найден: {example_path}",
            file=sys.stderr,
        )
        return 2

    expected = parse_key_file(example_path)
    descriptions = {} if args.no_descriptions else parse_key_comments(example_path)
    metadata = parse_key_metadata(example_path)
    priorities = apply_metadata_priorities(parse_key_priorities(example_path), metadata)
    backend_config = args.backend_config
    if backend_config is None:
        candidate = example_path.resolve().parent / "backend" / "app" / "config.py"
        backend_config = candidate if candidate.is_file() else None
    defaults = {} if args.no_defaults or backend_config is None else parse_backend_defaults(backend_config)
    actual = parse_key_file(env_path)
    canary_actual = dict(actual)
    for merge_path in args.merge_env_from:
        merged = parse_key_file(merge_path)
        for key, value in merged.items():
            canary_actual.setdefault(key, value)
    allow_empty = set(args.allow_empty)
    ignored = set(args.ignore)
    for ignore_path in args.ignore_keys_from:
        ignored.update(parse_key_file(ignore_path))
    allowed: set[str] | None = None
    for restrict_path in args.restrict_to_keys_from:
        keys = set(parse_key_file(restrict_path))
        allowed = keys if allowed is None else allowed & keys
    expected = {key: value for key, value in expected.items() if key not in ignored}
    if allowed is not None:
        expected = {key: value for key, value in expected.items() if key in allowed}
    descriptions = {key: value for key, value in descriptions.items() if key not in ignored}
    metadata = {key: value for key, value in metadata.items() if key not in ignored}
    priorities = {key: value for key, value in priorities.items() if key not in ignored}
    defaults = {key: value for key, value in defaults.items() if key not in ignored}
    actual = {key: value for key, value in actual.items() if key not in ignored}

    missing: list[str] = []
    empty: list[str] = []

    for key in expected:
        if key not in actual:
            missing.append(key)
            continue
        if actual[key].strip() == "" and key not in allow_empty:
            empty.append(key)

    extra = [key for key in actual if key not in expected]

    checked = len(expected)
    ok_count = checked - len(missing) - len(empty)
    urgent_count = sum(1 for key in [*missing, *empty] if priorities.get(key) == "P0")
    important_count = sum(1 for key in [*missing, *empty] if priorities.get(key) == "P1")
    status_is_ok = not missing and not empty and not (args.fail_on_extra and extra)
    status_color = palette.green if status_is_ok else palette.red
    status_text = "OK" if status_is_ok else "NEEDS ATTENTION"

    print(palette.paint("ENV CHECK", palette.bold, palette.cyan))
    print(palette.paint("─" * 72, palette.dim))
    print(f"{palette.paint('Status:   ', palette.bold)}{palette.paint(status_text, status_color, palette.bold)}")
    print(f"{palette.paint('Template: ', palette.bold)}{example_path}")
    print(f"{palette.paint('Target:   ', palette.bold)}{env_path}")
    print(
        f"{palette.paint('Priority: ', palette.bold)}"
        "from nearest P0/P1/P2/P3 comments in template"
    )
    print(
        f"{palette.paint('Summary:  ', palette.bold)}"
        f"{palette.paint(str(ok_count), palette.green, palette.bold)}/{checked} ready"
        f"  {palette.paint(str(len(missing)), palette.red, palette.bold)} missing"
        f"  {palette.paint(str(len(empty)), palette.yellow, palette.bold)} empty"
        f"  {palette.paint(str(len(extra)), palette.magenta, palette.bold)} extra"
    )
    if urgent_count or important_count:
        print(
            f"{palette.paint('Prod:     ', palette.bold)}"
            f"{palette.paint('🚨 ' + str(urgent_count) + ' urgent', palette.red, palette.bold)}"
            f"  {palette.paint('⚠️ ' + str(important_count) + ' important', palette.yellow, palette.bold)}"
        )
    print(palette.paint("─" * 72, palette.dim))

    if not expected:
        print(palette.paint("В шаблоне не найдено ни одной переменной KEY=value.", palette.yellow))
        return 1

    warn_placeholder_values(actual, palette)
    canary_hits: list[dict[str, str | None]] = []
    for rule in parse_canary_unsafe_rules(example_path):
        try:
            if canary_unsafe_matches(canary_actual, rule["expr"]):
                canary_hits.append(rule)
        except (ValueError, KeyError) as exc:
            print(palette.paint(f"Canary rule parse error: {exc}", palette.red, palette.bold))
            return 2
    if canary_hits:
        print(palette.paint("Canary-unsafe env combinations:", palette.yellow, palette.bold))
        for rule in canary_hits:
            print(f"  {palette.paint('-', palette.yellow)} {rule['expr']}")
            if rule.get("reason"):
                print(f"    {palette.paint('↳', palette.dim)} {rule['reason']}")
        if args.strict_canary:
            return 2

    if missing:
        print(palette.paint("Отсутствуют в проверяемом файле:", palette.red, palette.bold))
        for k in missing:
            print_key_report_item(k, palette.red, palette, descriptions, defaults, priorities, metadata)
        print()

    if empty:
        print(palette.paint("Есть, но значение пустое:", palette.yellow, palette.bold))
        for k in empty:
            print_key_report_item(k, palette.yellow, palette, descriptions, defaults, priorities, metadata)
        print()

    if extra and (args.show_extra or args.fail_on_extra):
        color = palette.red if args.fail_on_extra else palette.magenta
        print(palette.paint("Есть в проверяемом файле, но нет в шаблоне:", color, palette.bold))
        for k in extra:
            print(f"  {palette.paint('-', color)} {palette.paint(k, color)}")
            print(f"    {palette.paint('↳', palette.dim)} {palette.paint(classify_extra_key(k), palette.dim)}")
        print()

    if status_is_ok:
        print(
            palette.paint("Готово: ", palette.green, palette.bold)
            + "все ключи из шаблона присутствуют и заполнены."
        )
        return 0

    if not missing and not empty and args.fail_on_extra and extra:
        print(
            palette.paint("Проверьте extra keys: ", palette.red, palette.bold)
            + "режим --fail-on-extra считает их ошибкой."
        )
        return 1

    print(
        palette.paint("Что сделать дальше: ", palette.blue, palette.bold)
        + "добавьте отсутствующие строки из шаблона и заполните пустые значения; "
        + "для допустимо пустых ключей используйте --allow-empty KEY."
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
