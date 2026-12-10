#!/usr/bin/env python3
"""Verify an UNFOLD desktop release manifest and all SHA-256 checksums."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path, PurePosixPath
import sys
from typing import Any

MANIFEST_NAME = "UNFOLD_DESKTOP_RELEASE.json"
CHECKSUMS_NAME = "SHA256SUMS.txt"
FORMAT = "unfold.desktop-release"
FORMAT_VERSION = 1
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
COMMIT_PATTERN = re.compile(r"^[0-9a-f]{40}$")
CHUNK_SIZE = 1024 * 1024
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_CHECKSUMS_BYTES = 4 * 1024 * 1024


class ReleaseVerificationError(ValueError):
    """Raised when an unsigned release bundle is incomplete or tampered with."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for key, item in pairs:
        if key in value:
            raise ReleaseVerificationError("Desktop release JSON contains a duplicate object key.")
        value[key] = item
    return value


def _reject_json_constant(value: str) -> None:
    raise ReleaseVerificationError(f"Desktop release JSON contains unsupported numeric constant {value}.")


def _read_bounded_text(path: Path, maximum_bytes: int, label: str) -> str:
    try:
        with path.open("rb") as stream:
            content = stream.read(maximum_bytes + 1)
    except OSError as exc:
        raise ReleaseVerificationError(f"{label} is not readable.") from exc
    if len(content) > maximum_bytes:
        raise ReleaseVerificationError(f"{label} exceeds its {maximum_bytes}-byte size limit.")
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ReleaseVerificationError(f"{label} is not valid UTF-8.") from exc


def _read_json(path: Path) -> dict[str, Any]:
    content = _read_bounded_text(
        path,
        MAX_MANIFEST_BYTES,
        "Desktop release manifest",
    )
    try:
        value = json.loads(
            content,
            object_pairs_hook=_unique_json_object,
            parse_constant=_reject_json_constant,
        )
    except ReleaseVerificationError:
        raise
    except json.JSONDecodeError as exc:
        raise ReleaseVerificationError(
            "Desktop release manifest is not valid JSON."
        ) from exc
    if not isinstance(value, dict):
        raise ReleaseVerificationError("Desktop release manifest must be a JSON object.")
    return value


def _relative_artifact_path(value: Any) -> str:
    if not isinstance(value, str) or not value or len(value) > 512:
        raise ReleaseVerificationError("Release manifest contains an invalid artifact path.")
    if (
        value.startswith("/")
        or "\\" in value
        or "\x00" in value
        or any(ord(character) < 32 for character in value)
    ):
        raise ReleaseVerificationError("Release artifact path must be a safe relative POSIX path.")
    parts = value.split("/")
    parsed = PurePosixPath(value)
    if parsed.is_absolute() or any(part in {"", ".", ".."} for part in parts):
        raise ReleaseVerificationError("Release artifact path traversal is not permitted.")
    windows_reserved = {
        "CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$", "CLOCK$",
        *(f"COM{number}" for number in range(1, 10)),
        *(f"LPT{number}" for number in range(1, 10)),
    }
    if any(
        any(character in '<>:"|?*' for character in part)
        or part.endswith((" ", "."))
        or part.split(".", 1)[0].upper() in windows_reserved
        for part in parts
    ):
        raise ReleaseVerificationError("Release artifact path is not portable to Windows filesystems.")
    if value in {MANIFEST_NAME, CHECKSUMS_NAME}:
        raise ReleaseVerificationError("Release metadata files cannot be listed as installer artifacts.")
    return value


def _checksum_entries(path: Path) -> dict[str, str]:
    content = _read_bounded_text(
        path,
        MAX_CHECKSUMS_BYTES,
        "Desktop release checksum file",
    )
    values: dict[str, str] = {}
    for line in content.splitlines():
        if not line or "  " not in line:
            raise ReleaseVerificationError("Desktop release checksum file contains a malformed line.")
        digest, raw_path = line.split("  ", 1)
        name = _relative_artifact_path(raw_path) if raw_path not in {MANIFEST_NAME, CHECKSUMS_NAME} else raw_path
        if not SHA256_PATTERN.fullmatch(digest):
            raise ReleaseVerificationError("Desktop release checksum file contains an invalid SHA-256 digest.")
        if name in values:
            raise ReleaseVerificationError("Desktop release checksum file contains duplicate paths.")
        values[name] = digest
    if not values:
        raise ReleaseVerificationError("Desktop release checksum file is empty.")
    return values


def verify_release_bundle(directory: Path) -> dict[str, Any]:
    """Validate release schema, artifact inventory, sizes, hashes and checksum coverage."""
    root = directory.expanduser().absolute()
    if root.is_symlink() or not root.is_dir():
        raise ReleaseVerificationError("Desktop release directory must be an existing real directory.")

    manifest_path = root / MANIFEST_NAME
    checksum_path = root / CHECKSUMS_NAME
    for path in (manifest_path, checksum_path):
        if path.is_symlink() or not path.is_file():
            raise ReleaseVerificationError(f"Required release metadata file is missing or unsafe: {path.name}")

    manifest = _read_json(manifest_path)
    if set(manifest) != {"format", "format_version", "product", "version", "source", "build", "artifacts", "integrity"}:
        raise ReleaseVerificationError("Desktop release manifest contains missing or unsupported top-level fields.")
    if manifest.get("format") != FORMAT:
        raise ReleaseVerificationError("Desktop release manifest format is not recognized.")
    version = manifest.get("format_version")
    if (
        isinstance(version, bool)
        or not isinstance(version, int)
        or version != FORMAT_VERSION
    ):
        raise ReleaseVerificationError("Desktop release manifest version is not supported.")
    if manifest.get("product") != "UNFOLD":
        raise ReleaseVerificationError("Desktop release manifest product identity is invalid.")
    product_version = manifest.get("version")
    if not isinstance(product_version, str) or not product_version.strip():
        raise ReleaseVerificationError("Desktop release product version is missing.")

    source = manifest.get("source")
    build = manifest.get("build")
    integrity = manifest.get("integrity")
    artifacts = manifest.get("artifacts")
    if not isinstance(source, dict) or set(source) != {"git_commit", "git_ref"}:
        raise ReleaseVerificationError("Desktop release source metadata is invalid.")
    if not isinstance(source.get("git_commit"), str) or not COMMIT_PATTERN.fullmatch(source["git_commit"]):
        raise ReleaseVerificationError("Desktop release source commit must be a 40-character Git SHA.")
    if source.get("git_ref") is not None and not isinstance(source.get("git_ref"), str):
        raise ReleaseVerificationError("Desktop release Git ref must be text or null.")
    if not isinstance(build, dict) or set(build) != {"operating_system", "architecture", "python_version"}:
        raise ReleaseVerificationError("Desktop release build metadata is invalid.")
    if any(not isinstance(build.get(key), str) or not build[key] for key in build):
        raise ReleaseVerificationError("Desktop release build metadata values must be non-empty text.")
    if not isinstance(integrity, dict) or set(integrity) != {
        "algorithm", "checksums_file", "checksums_cover", "signature", "signed"
    }:
        raise ReleaseVerificationError("Desktop release integrity metadata is invalid.")
    if (
        integrity.get("algorithm") != "SHA-256"
        or integrity.get("checksums_file") != CHECKSUMS_NAME
        or integrity.get("checksums_cover") != "installer artifacts and this release manifest"
        or integrity.get("signature") is not None
        or integrity.get("signed") is not False
    ):
        raise ReleaseVerificationError("Only the current unsigned SHA-256 release format is supported.")
    if not isinstance(artifacts, list) or not artifacts:
        raise ReleaseVerificationError("Desktop release manifest contains no installer artifacts.")

    expected_paths: set[str] = set()
    casefolded_paths: set[str] = set()
    manifest_hashes: dict[str, str] = {}
    for item in artifacts:
        if not isinstance(item, dict) or set(item) != {"path", "size_bytes", "sha256"}:
            raise ReleaseVerificationError("Desktop release artifact entry has an invalid schema.")
        name = _relative_artifact_path(item["path"])
        folded_name = name.casefold()
        if name in expected_paths or folded_name in casefolded_paths:
            raise ReleaseVerificationError("Desktop release manifest lists duplicate or case-colliding artifact paths.")
        expected_paths.add(name)
        casefolded_paths.add(folded_name)
        size = item["size_bytes"]
        digest = item["sha256"]
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise ReleaseVerificationError(f"Release artifact has an invalid size: {name}")
        if not isinstance(digest, str) or not SHA256_PATTERN.fullmatch(digest):
            raise ReleaseVerificationError(f"Release artifact has an invalid SHA-256 digest: {name}")
        artifact = root.joinpath(*PurePosixPath(name).parts)
        try:
            resolved = artifact.resolve(strict=True)
        except OSError as exc:
            raise ReleaseVerificationError(f"Release artifact is missing: {name}") from exc
        if root.resolve() not in resolved.parents or artifact.is_symlink() or not artifact.is_file():
            raise ReleaseVerificationError(f"Release artifact path is unsafe: {name}")
        if artifact.stat().st_size != size:
            raise ReleaseVerificationError(f"Release artifact size does not match the manifest: {name}")
        actual_digest = sha256_file(artifact)
        if actual_digest != digest:
            raise ReleaseVerificationError(f"Release artifact SHA-256 does not match the manifest: {name}")
        manifest_hashes[name] = digest

    actual_artifacts: set[str] = set()
    for path in sorted(root.rglob("*"), key=lambda item: item.as_posix()):
        if path in {manifest_path, checksum_path}:
            continue
        if path.is_symlink():
            raise ReleaseVerificationError(f"Release bundle contains a symbolic link: {path.relative_to(root)}")
        if path.is_file():
            actual_artifacts.add(path.relative_to(root).as_posix())
    if actual_artifacts != expected_paths:
        raise ReleaseVerificationError("Release manifest artifact inventory does not match the directory contents.")

    manifest_hashes[MANIFEST_NAME] = sha256_file(manifest_path)
    observed_checksums = _checksum_entries(checksum_path)
    if observed_checksums != manifest_hashes:
        raise ReleaseVerificationError("SHA256SUMS.txt does not cover exactly the release artifacts and manifest.")

    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify UNFOLD desktop release artifact SHA-256 metadata (unsigned)."
    )
    parser.add_argument("--directory", required=True, type=Path)
    args = parser.parse_args()
    try:
        manifest = verify_release_bundle(args.directory)
    except (OSError, ReleaseVerificationError) as exc:
        print(f"Desktop release verification failed: {exc}", file=sys.stderr)
        return 1
    print(
        f"Verified unsigned UNFOLD {manifest['version']} release bundle "
        f"({len(manifest['artifacts'])} installer artifact(s))."
    )
    print("Checksums establish file integrity, not publisher identity or code signing.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
