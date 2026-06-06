#!/usr/bin/env python3
"""Grouped, colorized `make help` for Pickup Operations Platform."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

TARGET_RE = re.compile(r"^([a-zA-Z0-9_.%+-]+):\s*.*?##\s*(.+)$")

ROOT_SECTIONS: list[tuple[str, list[str]]] = [
    ("Help", ["help"]),
    (
        "Quick start",
        [
            "doctor",
            "env-init",
            "check-env",
            "up",
            "down",
            "stop",
            "ps",
            "build",
            "rebuild",
            "pull",
            "logs",
            "logs-backend",
            "logs-frontend",
        ],
    ),
    (
        "Environment",
        [
            "check-env-all",
            "sync-env",
            "sync-env-dry",
            "sync-env-rewrite",
            "sync-env-rewrite-dry",
            "set-env",
            "set-postgres-password",
            "apply-env-bundle",
            "apply-env-bundle-dry",
            "list-env-bundles",
            "check-env-frontend",
            "sync-env-frontend",
        ],
    ),
    (
        "Database & seed",
        [
            "migrate",
            "migrate-current",
            "migrate-downgrade",
            "seed",
            "seed-all-demos",
        ],
    ),
    (
        "Quality & tests",
        [
            "lint",
            "test",
            "test-quick",
            "verify",
            "check-api",
        ],
    ),
    (
        "Shells",
        ["sh-backend", "sh-postgres", "sh-frontend", "install-frontend"],
    ),
    (
        "Worker (optional profile)",
        ["worker-dev"],
    ),
    (
        "Danger zone",
        ["clean"],
    ),
]

AUTO_PREFIX_SECTIONS: list[tuple[str, tuple[str, ...]]] = [
    ("Environment (auto)", ("check-env-", "sync-env-", "set-env", "apply-env-")),
    ("Database (auto)", ("migrate-", "seed-")),
    ("Tests (auto)", ("test-", "lint-")),
]


class Palette:
    def __init__(self, *, enabled: bool) -> None:
        if not enabled:
            self.reset = self.bold = self.dim = self.cyan = self.green = self.yellow = self.white = self.magenta = ""
            return
        self.reset = "\033[0m"
        self.bold = "\033[1m"
        self.dim = "\033[2m"
        self.cyan = "\033[36m"
        self.green = "\033[32m"
        self.yellow = "\033[33m"
        self.white = "\033[37m"
        self.magenta = "\033[35m"


def parse_targets(makefile: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not makefile.is_file():
        return out
    for line in makefile.read_text(encoding="utf-8").splitlines():
        match = TARGET_RE.match(line.strip())
        if match:
            out.setdefault(match.group(1), match.group(2).strip())
    return out


def collect_descriptions(root: Path) -> dict[str, str]:
    descriptions: dict[str, str] = {}
    for path in [root / "Makefile"]:
        for name, desc in parse_targets(path).items():
            descriptions.setdefault(name, desc)
    return descriptions


def split_tags(desc: str) -> tuple[str, list[str]]:
    tags: list[str] = []
    rest = desc
    while rest.startswith("["):
        end = rest.find("]")
        if end == -1:
            break
        tags.append(rest[1:end])
        rest = rest[end + 1 :].lstrip()
    return rest, tags


def format_desc(p: Palette, desc: str) -> str:
    text, tags = split_tags(desc)
    parts: list[str] = []
    for tag in tags:
        color = p.magenta if tag == "docker" else p.yellow if tag == "local" else p.cyan
        parts.append(f"{color}[{tag}]{p.reset}")
    if parts:
        parts.append(text)
        return " ".join(parts)
    return text


def print_header(p: Palette) -> None:
    bar = "═" * 76
    print()
    print(f"  {p.dim}{bar}{p.reset}")
    print(f"  {p.bold}{p.cyan}Pickup Operations Platform{p.reset}")
    print(
        f"  {p.dim}API → http://localhost:8000  ·  UI → http://localhost:3000  ·  "
        f"make <target>{p.reset}"
    )
    print(f"  {p.dim}{bar}{p.reset}")
    print()
    print(f"  {p.bold}{p.yellow}Typical flows{p.reset}")
    flows = [
        ("First-time setup", "make env-init && make check-env && make up"),
        ("Run migrations + seed", "make migrate && make seed-all-demos"),
        ("Full verification", "make verify"),
        ("Smoke API", "make check-api"),
    ]
    for label, cmd in flows:
        print(f"    {p.dim}{label:<22}{p.reset} {p.green}{cmd}{p.reset}")
    print()


def print_section(p: Palette, title: str, rows: list[tuple[str, str]]) -> None:
    if not rows:
        return
    print(f"  {p.bold}{p.white}{title}{p.reset}  {p.dim}({len(rows)}){p.reset}")
    print(f"  {p.dim}{'─' * min(74, max(20, len(title) + 6))}{p.reset}")
    width = max(28, min(40, max(len(name) for name, _ in rows) + 1))
    for name, desc in rows:
        print(f"    {p.green}{name}{p.reset}{' ' * max(1, width - len(name))}{format_desc(p, desc)}")
    print()


def print_footer(p: Palette) -> None:
    print(f"  {p.bold}{p.white}Variables{p.reset}")
    vars_ = [
        ("POSTGRES_PASSWORD=…", "пароль БД (make set-postgres-password)"),
        ("KEY=… SET_ENV_VALUE=…", "make set-env KEY=DEV_AUTH_ENABLED SET_ENV_VALUE=true"),
        ("ENV_BUNDLE=dev-local", "make apply-env-bundle ENV_BUNDLE=dev-local"),
        ("CHECK_ENV_ARGS=--strict-canary", "доп. аргументы для make check-env"),
    ]
    for name, note in vars_:
        print(f"    {p.cyan}{name:<42}{p.reset}{p.dim}{note}{p.reset}")
    print()


def auto_bucket(name: str) -> str | None:
    for section_title, prefixes in AUTO_PREFIX_SECTIONS:
        if any(name.startswith(prefix) for prefix in prefixes):
            return section_title
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "root",
        nargs="?",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Repository root (default: parent of scripts/)",
    )
    parser.add_argument("--no-color", action="store_true", help="Disable ANSI colors")
    args = parser.parse_args()
    root = args.root.resolve()
    makefile = root / "Makefile"
    if not makefile.is_file():
        print(f"Makefile not found: {makefile}", file=sys.stderr)
        return 1

    use_color = not args.no_color and sys.stdout.isatty()
    p = Palette(enabled=use_color)
    descriptions = collect_descriptions(root)
    print_header(p)

    used: set[str] = set()
    for section_title, names in ROOT_SECTIONS:
        rows = [(n, descriptions[n]) for n in names if n in descriptions]
        used.update(n for n, _ in rows)
        print_section(p, section_title, rows)

    auto_groups: dict[str, list[tuple[str, str]]] = {}
    for name in sorted(descriptions):
        if name in used:
            continue
        bucket = auto_bucket(name)
        if bucket:
            auto_groups.setdefault(bucket, []).append((name, descriptions[name]))
            used.add(name)
    for bucket_title, _prefixes in AUTO_PREFIX_SECTIONS:
        rows = auto_groups.get(bucket_title, [])
        if rows:
            print_section(p, bucket_title, rows)
            used.update(n for n, _ in rows)

    rest = sorted(set(descriptions) - used)
    if rest:
        print_section(p, "Other", [(n, descriptions[n]) for n in rest])

    print_footer(p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
