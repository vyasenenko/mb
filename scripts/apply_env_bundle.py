#!/usr/bin/env python3
"""
Apply a named rollout bundle to dotenv and Kubernetes manifest targets.

Bundles live in scripts/env_bundles/*.json. Values are never printed.
Optionally runs sync_env append step before applying keys.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from set_env_value import (
    backup_path_for,
    set_dotenv,
    set_k8s_deployment_env,
    set_k8s_yaml,
)

ROOT = Path(__file__).resolve().parents[1]
BUNDLE_DIR = Path(__file__).resolve().parent / "env_bundles"
BACKUP_DIR = Path.cwd() / ".env-backups"


def load_bundle(name: str) -> dict:
    path = BUNDLE_DIR / f"{name}.json"
    if not path.is_file():
        raise SystemExit(f"Bundle not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def list_bundles() -> list[str]:
    return sorted(p.stem for p in BUNDLE_DIR.glob("*.json"))


def run_sync(target: dict) -> None:
    sync = target.get("sync")
    if not sync:
        return
    example = ROOT / sync["example"]
    env = ROOT / sync["env"]
    cmd = [
        sys.executable,
        str(ROOT / "scripts" / "sync_env.py"),
        "--example",
        str(example),
        "--env",
        str(env),
        "--backup-dir",
        str(BACKUP_DIR),
    ]
    if sync.get("create"):
        cmd.append("--create")
    subprocess.run(cmd, check=True)


def apply_target(target: dict, *, dry_run: bool) -> list[str]:
    rel_file = target["file"]
    path = ROOT / rel_file
    fmt = target.get("format", "dotenv")
    section = target.get("yaml_section", "data")
    create = bool(target.get("create"))
    keys: dict[str, str] = target.get("keys") or {}
    lines: list[str] = []

    if dry_run:
        for key in keys:
            lines.append(f"  would set {rel_file} [{fmt}] {key}=<redacted>")
        return lines

    backup_path: Path | None = None
    if path.exists():
        backup_path = backup_path_for(path, BACKUP_DIR)
        shutil.copy2(path, backup_path)

    for key, value in keys.items():
        if fmt == "dotenv":
            action = set_dotenv(path, key, value, create=create or path.exists())
        elif fmt == "k8s-yaml":
            action = set_k8s_yaml(path, key, value, section=section)
        elif fmt == "k8s-deployment-env":
            action = set_k8s_deployment_env(path, key, value)
        else:
            raise SystemExit(f"Unsupported format: {fmt}")
        lines.append(f"  {rel_file} {key}: {action}")

    if backup_path:
        lines.append(f"  backup: {backup_path}")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply rollout env bundle(s).")
    parser.add_argument("bundle", nargs="?", help="Bundle name (see --list).")
    parser.add_argument("--list", action="store_true", help="List available bundles.")
    parser.add_argument("--dry-run", action="store_true", help="Print planned changes only.")
    args = parser.parse_args()

    if args.list:
        for name in list_bundles():
            bundle = load_bundle(name)
            print(f"{name}: {bundle.get('description', '')}")
        return 0

    if not args.bundle:
        parser.error("bundle name is required unless --list is passed")

    bundle = load_bundle(args.bundle)
    print(f"Bundle: {bundle.get('name', args.bundle)}")
    print(bundle.get("description", ""))
    print()

    for step in bundle.get("targets", []):
        if "sync" in step:
            if args.dry_run:
                sync = step["sync"]
                print(f"sync {sync['env']} <- {sync['example']}")
            else:
                run_sync(step)
            continue
        print(f"apply {step['file']}:")
        for line in apply_target(step, dry_run=args.dry_run):
            print(line)
        print()

    if args.dry_run:
        print("Dry run only. No files were changed.")
    else:
        print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
