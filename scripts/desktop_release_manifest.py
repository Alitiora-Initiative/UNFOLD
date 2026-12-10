#!/usr/bin/env python3
"""Create deterministic integrity metadata for one UNFOLD desktop artifact set."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
from pathlib import Path
import subprocess
import sys
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TAURI_CONFIG = PROJECT_ROOT / "desktop" / "src-tauri" / "tauri.conf.json"
MANIFEST_NAME = "UNFOLD_DESKTOP_RELEASE.json"
CHECKSUMS_NAME = "SHA256SUMS.txt"
CHUNK_SIZE = 1024 * 1024


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def _git_commit() -> str:
    configured = os.getenv("GITHUB_SHA", "").strip()
    if configured:
        if len(configured) != 40 or any(ch not in "0123456789abcdef" for ch in configured.lower()):
            raise RuntimeError("GITHUB_SHA is not a valid 40-character commit SHA.")
        return configured.lower()
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("Unable to determine the desktop source commit.") from exc
    value = result.stdout.strip()
    if len(value) != 40 or any(ch not in "0123456789abcdef" for ch in value.lower()):
        raise RuntimeError("Git returned an invalid source commit SHA.")
    return value


def _tauri_version() -> str:
    try:
        config = json.loads(TAURI_CONFIG.read_text(encoding="utf-8"))
        version = config["version"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("The Tauri desktop version could not be read.") from exc
    if not isinstance(version, str) or not version.strip():
        raise RuntimeError("The Tauri desktop version is empty or invalid.")
    return version


def _git_ref(version: str) -> str | None:
    """Require desktop release tags to identify the same product version as Tauri."""
    value = os.getenv("GITHUB_REF_NAME", "").strip()
    if not value:
        return None
    if value.startswith("desktop-v") and value != f"desktop-v{version}":
        raise RuntimeError(
            f"Desktop release tag {value!r} does not match Tauri version {version!r}."
        )
    return value


def _json_bytes(value: dict[str, Any]) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")


def build_release_metadata(directory: Path) -> tuple[bytes, bytes]:
    """Return deterministic release-manifest and checksum-file bytes."""
    output = directory.expanduser().absolute()
    if output.is_symlink() or not output.is_dir():
        raise ValueError("The desktop bundle directory must be an existing real directory.")

    manifest_path = output / MANIFEST_NAME
    checksums_path = output / CHECKSUMS_NAME
    for metadata_path in (manifest_path, checksums_path):
        if metadata_path.is_symlink():
            raise ValueError(f"Release metadata path must not be a symlink: {metadata_path.name}")
        if metadata_path.exists() and not metadata_path.is_file():
            raise ValueError(f"Release metadata path must be a regular file: {metadata_path.name}")
    version = _tauri_version()
    git_ref = _git_ref(version)
    artifacts: list[dict[str, Any]] = []
    checksummed: list[tuple[str, str]] = []

    for path in sorted(output.rglob("*"), key=lambda item: item.as_posix()):
        if path in {manifest_path, checksums_path}:
            continue
        if path.is_symlink():
            raise ValueError(f"Symbolic links are not allowed in a release bundle: {path.relative_to(output)}")
        if not path.is_file():
            continue
        relative = path.relative_to(output).as_posix()
        if any(character in relative for character in ("\n", "\r", "\0")):
            raise ValueError(f"Release artifact path contains a control character: {relative!r}")
        size_bytes = path.stat().st_size
        digest = sha256_file(path)
        artifacts.append({"path": relative, "size_bytes": size_bytes, "sha256": digest})
        checksummed.append((relative, digest))

    if not artifacts:
        raise ValueError("The desktop bundle directory contains no installer artifacts.")

    manifest = {
        "format": "unfold.desktop-release",
        "format_version": 1,
        "product": "UNFOLD",
        "version": version,
        "source": {
            "git_commit": _git_commit(),
            "git_ref": git_ref,
        },
        "build": {
            "operating_system": platform.system().lower(),
            "architecture": platform.machine().lower(),
            "python_version": platform.python_version(),
        },
        "artifacts": artifacts,
        "integrity": {
            "algorithm": "SHA-256",
            "checksums_file": CHECKSUMS_NAME,
            "checksums_cover": "installer artifacts and this release manifest",
            "signature": None,
            "signed": False,
        },
    }
    manifest_bytes = _json_bytes(manifest)
    checksummed.append((MANIFEST_NAME, hashlib.sha256(manifest_bytes).hexdigest()))
    checksum_bytes = "".join(
        f"{digest}  {name}\n" for name, digest in sorted(checksummed)
    ).encode("utf-8")
    return manifest_bytes, checksum_bytes


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate an unsigned SHA-256 manifest for UNFOLD desktop installers."
    )
    parser.add_argument(
        "--directory",
        required=True,
        type=Path,
        help="Tauri bundle directory containing the built installer files.",
    )
    args = parser.parse_args()
    try:
        manifest, checksums = build_release_metadata(args.directory)
        output = args.directory.expanduser().absolute()
        (output / MANIFEST_NAME).write_bytes(manifest)
        (output / CHECKSUMS_NAME).write_bytes(checksums)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Desktop release metadata failed: {exc}", file=sys.stderr)
        return 1
    print(f"Created {MANIFEST_NAME} and {CHECKSUMS_NAME} in {args.directory}.")
    print("The package metadata is unsigned; checksums verify integrity, not publisher identity.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
