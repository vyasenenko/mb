#!/usr/bin/env python3
"""
Safely append missing environment variables from a template into an env file.

The script never overwrites existing keys. Before writing, it creates a timestamped
backup in a dedicated backup directory.
"""

from __future__ import annotations

import argparse
import re
import shutil
from datetime import datetime
from pathlib import Path

_ENV_LINE = re.compile(
    r"^\s*(?:export\s+)?(?P<key>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?P<value>.*)\s*$"
)


def parse_env_keys(path: Path) -> set[str]:
    keys: set[str] = set()
    if not path.is_file():
        return keys
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = _ENV_LINE.match(raw)
        if m:
            keys.add(m.group("key"))
    return keys


def parse_env_values(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = _ENV_LINE.match(raw)
        if m:
            values[m.group("key")] = m.group("value")
    return values


def extract_template_blocks(path: Path) -> list[tuple[str, list[str]]]:
    """Return (key, block) where block is comments immediately above KEY plus KEY=value."""
    blocks: list[tuple[str, list[str]]] = []
    pending_comments: list[str] = []

    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = raw.strip()
        if not stripped:
            pending_comments = []
            continue
        if stripped.startswith("#"):
            pending_comments.append(raw)
            continue

        m = _ENV_LINE.match(raw)
        if m:
            blocks.append((m.group("key"), [*pending_comments, raw]))
            pending_comments = []
            continue

        pending_comments = []

    return blocks


def rewrite_from_template(example_path: Path, env_path: Path, original: str) -> str:
    current_values = parse_env_values(env_path)
    template_keys = parse_env_keys(example_path)
    out: list[str] = []

    for raw in example_path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = _ENV_LINE.match(raw)
        if not m:
            out.append(raw)
            continue
        key = m.group("key")
        value = current_values.get(key, m.group("value"))
        prefix = raw[: raw.index("=") + 1]
        out.append(prefix + value)

    extra_keys = [key for key in current_values if key not in template_keys]
    if extra_keys:
        out.append("")
        out.append("# ===================================================")
        out.append("# Extra keys preserved from previous env file.")
        out.append("# They are not present in the template; review before production use.")
        out.append("# ===================================================")
        for key in extra_keys:
            out.append(f"{key}={current_values[key]}")

    return "\n".join(out).rstrip() + "\n"


def default_backup_dir() -> Path:
    return Path.cwd() / ".env-backups"


def backup_path_for(env_path: Path, backup_dir: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    safe_parent = str(env_path.resolve().parent).strip("/").replace("/", "__") or "root"
    backup_dir.mkdir(parents=True, exist_ok=True)
    return backup_dir / f"{safe_parent}__{env_path.name}.backup-{stamp}"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Append missing KEY=value entries from .env.example into .env with backup"
    )
    root = Path(__file__).resolve().parents[1]
    parser.add_argument("--example", type=Path, default=root / ".env.example")
    parser.add_argument("--env", type=Path, default=root / ".env")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would be appended, but do not create backup or modify the env file.",
    )
    parser.add_argument(
        "--create",
        action="store_true",
        help="Create the target env file if it does not exist.",
    )
    parser.add_argument(
        "--mode",
        choices=("append", "rewrite"),
        default="append",
        help="append missing blocks, or rewrite using template order while preserving values.",
    )
    parser.add_argument(
        "--backup-dir",
        type=Path,
        default=None,
        help="Directory for backups (default: .env-backups in current working directory).",
    )
    args = parser.parse_args()

    example_path: Path = args.example
    env_path: Path = args.env

    if not example_path.is_file():
        print(f"Template not found: {example_path}")
        return 2
    if not env_path.is_file() and not args.create:
        print(f"Target env file not found: {env_path}")
        print("Pass --create if you want to create it from missing keys.")
        return 2

    existing = parse_env_keys(env_path)
    blocks = extract_template_blocks(example_path)
    missing_blocks = [(key, block) for key, block in blocks if key not in existing]

    print(f"Template: {example_path}")
    print(f"Target:   {env_path}")
    print(f"Missing:  {len(missing_blocks)}")

    if not missing_blocks and args.mode != "rewrite":
        print("Nothing to append.")
        return 0

    for key, _ in missing_blocks:
        print(f"  - {key}")

    if args.dry_run:
        print()
        print("Dry run only. No files were changed.")
        if args.mode == "rewrite":
            extra = [key for key in parse_env_values(env_path) if key not in parse_env_keys(example_path)]
            print(f"Rewrite mode would preserve {len(extra)} extra keys at the bottom.")
        return 0

    if env_path.is_file():
        backup_path = backup_path_for(env_path, args.backup_dir or default_backup_dir())
        shutil.copy2(env_path, backup_path)
        original = env_path.read_text(encoding="utf-8", errors="replace")
    else:
        backup_path = None
        original = ""

    if args.mode == "rewrite":
        env_path.write_text(rewrite_from_template(example_path, env_path, original), encoding="utf-8")
    else:
        addition: list[str] = []
        addition.append("")
        addition.append("# ===================================================")
        addition.append(f"# Added by scripts/sync_env.py from {example_path}")
        addition.append("# Review values before using this environment.")
        addition.append("# ===================================================")
        for _, block in missing_blocks:
            addition.append("")
            addition.extend(block)

        separator = "" if not original or original.endswith("\n") else "\n"
        env_path.write_text(original + separator + "\n".join(addition) + "\n", encoding="utf-8")

    if backup_path:
        print(f"Backup:   {backup_path}")
    else:
        print("Backup:   skipped because target file was newly created")
    action = "Rewritten" if args.mode == "rewrite" else "Appended"
    print(f"{action}: {len(missing_blocks)} missing keys handled")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
