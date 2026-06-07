#!/usr/bin/env python3
"""Restore tracked mobile generated files from HEAD git blobs."""

from __future__ import annotations

import subprocess
import sys
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

# Blob SHAs from `git diff` index lines for HEAD (--- side).
RESTORES: dict[str, str] = {
    "mobile/.dart_tool/extension_discovery/README.md": "9dc6757b009f1ac7d665c455c9351127247e75ce",
    "mobile/.dart_tool/extension_discovery/devtools.json": "38be610cd862edcc294344f036daa2a9c9bee4e7",
    "mobile/.dart_tool/extension_discovery/vs_code.json": "e8cbef7ac7252afd4176bf87fd1974b252564b70",
    "mobile/.dart_tool/package_config.json": "37336d8dde2ba8193bd7a658a4eaa3dafc25a20d",
    "mobile/.dart_tool/package_graph.json": "def4a6b0b72f940eaa42b444751e9e4f242b6a2b",
    "mobile/.dart_tool/version": "b259f477303018ac4906fd4a2292929354b8f7cd",
    "mobile/.flutter-plugins-dependencies": "cabf8e06cefa50689d86401fa9b15cc31776dc7f",
}


def read_blob(sha: str) -> bytes:
    obj_path = REPO / ".git" / "objects" / sha[:2] / sha[2:]
    raw = zlib.decompress(obj_path.read_bytes())
    _kind, _nul, body = raw.partition(b"\x00")
    return body


def restore_from_blobs() -> None:
    for rel_path, sha in RESTORES.items():
        target = REPO / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(read_blob(sha))


def main() -> int:
    checkout = subprocess.call(
        ["git", "checkout", "HEAD", "--", *RESTORES.keys()],
        cwd=REPO,
    )
    if checkout != 0:
        restore_from_blobs()
    verify = subprocess.call(
        ["git", "diff", "--exit-code", "--", *RESTORES.keys()],
        cwd=REPO,
    )
    if verify != 0:
        print("git diff --exit-code failed after restore", file=sys.stderr)
    return verify


if __name__ == "__main__":
    raise SystemExit(main())
