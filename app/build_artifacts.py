"""Bounded, deterministic artifact archives emitted by isolated build runners.

Only ordinary files from the dedicated /artifacts bind mount are collected.
Symlinks, special files, unsafe paths, excessive output and ambiguous ZIP
metadata are rejected before bytes are persisted or offered for download.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import zipfile
from typing import Any

ARTIFACT_FORMAT = "unfold.build-artifacts"
ARTIFACT_VERSION = 1
ARTIFACT_MANIFEST = "UNFOLD_BUILD_ARTIFACTS.json"
ARTIFACT_CHECKSUMS = "SHA256SUMS.txt"
MAX_ARTIFACT_FILES = 100
MAX_ARTIFACT_FILE_BYTES = 16 * 1024 * 1024
MAX_ARTIFACT_TOTAL_BYTES = 32 * 1024 * 1024
MAX_ARTIFACT_ARCHIVE_BYTES = 20 * 1024 * 1024
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _canonical_json(value: Any) -> bytes:
    return (
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
            allow_nan=False,
        ) + "\n"
    ).encode("utf-8")


def _safe_relative_path(value: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or chr(0) in value
        or chr(92) in value
        or value.startswith("/")
        or ":" in value
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
    ):
        raise ValueError("Build artifact path is not a safe relative POSIX path.")
    # Inspect the original spelling before PurePosixPath can silently collapse
    # repeated separators or dot components.
    raw_parts = value.split("/")
    if any(part in {"", ".", ".."} for part in raw_parts):
        raise ValueError("Build artifact path contains an unsafe path component.")
    path = PurePosixPath(value)
    if path.is_absolute() or not path.parts:
        raise ValueError("Build artifact path contains an unsafe path component.")
    normalized = path.as_posix()
    if normalized in {ARTIFACT_MANIFEST, ARTIFACT_CHECKSUMS}:
        raise ValueError("Build artifact path collides with reserved integrity metadata.")
    return normalized


def _zip_info(path: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(path, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    return info


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Build artifact metadata contains duplicate JSON keys.")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"Build artifact metadata contains non-finite JSON value {value}.")


def validate_artifact_archive(
    archive_bytes: bytes,
    *,
    expected_sha256: str | None = None,
    expected_file_count: int | None = None,
) -> dict[str, Any]:
    """Validate archive structure, paths, bounds, manifest, and every checksum."""
    if not isinstance(archive_bytes, bytes) or not archive_bytes:
        raise ValueError("Build artifact archive must be non-empty bytes.")
    if len(archive_bytes) > MAX_ARTIFACT_ARCHIVE_BYTES:
        raise ValueError("Build artifact archive exceeds the 20 MiB storage limit.")
    archive_sha256 = hashlib.sha256(archive_bytes).hexdigest()
    if expected_sha256 is not None and (
        not isinstance(expected_sha256, str)
        or not _SHA256_RE.fullmatch(expected_sha256)
        or archive_sha256 != expected_sha256
    ):
        raise ValueError("Build artifact archive SHA-256 does not match its stored digest.")

    try:
        zip_file = zipfile.ZipFile(io.BytesIO(archive_bytes), mode="r")
    except (OSError, zipfile.BadZipFile) as exc:
        raise ValueError("Build artifact archive is not a valid ZIP file.") from exc

    with zip_file:
        infos = zip_file.infolist()
        if not infos or len(infos) > MAX_ARTIFACT_FILES + 2:
            raise ValueError("Build artifact archive has an invalid number of entries.")
        names = [info.filename for info in infos]
        if len(set(names)) != len(names):
            raise ValueError("Build artifact archive contains duplicate paths.")
        if ARTIFACT_MANIFEST not in names or ARTIFACT_CHECKSUMS not in names:
            raise ValueError("Build artifact archive is missing its integrity metadata.")

        payloads: dict[str, bytes] = {}
        total_bytes = 0
        for info in infos:
            name = info.filename
            if info.is_dir():
                raise ValueError("Build artifact archive must not contain directory entries.")
            if info.flag_bits & 0x1:
                raise ValueError("Encrypted build artifact ZIP entries are not permitted.")
            if info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}:
                raise ValueError("Build artifact archive uses an unsupported compression method.")
            mode = info.external_attr >> 16
            file_type = stat.S_IFMT(mode)
            if file_type not in {0, stat.S_IFREG}:
                raise ValueError("Build artifact archive contains a symbolic link or special file.")
            if name not in {ARTIFACT_MANIFEST, ARTIFACT_CHECKSUMS}:
                _safe_relative_path(name)
                if info.file_size > MAX_ARTIFACT_FILE_BYTES:
                    raise ValueError("A build artifact exceeds the 16 MiB per-file limit.")
                total_bytes += info.file_size
                if total_bytes > MAX_ARTIFACT_TOTAL_BYTES:
                    raise ValueError("Build artifacts exceed the 32 MiB expanded-size limit.")
            try:
                with zip_file.open(info, "r") as stream:
                    data = stream.read(MAX_ARTIFACT_TOTAL_BYTES + 1)
            except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
                raise ValueError("A build artifact ZIP entry could not be read.") from exc
            if len(data) != info.file_size:
                raise ValueError("Build artifact ZIP entry size does not match its header.")
            if name not in {ARTIFACT_MANIFEST, ARTIFACT_CHECKSUMS}:
                payloads[name] = data

        if not payloads or len(payloads) > MAX_ARTIFACT_FILES:
            raise ValueError("Build artifact archive must contain between 1 and 100 ordinary files.")
        if expected_file_count is not None and (
            isinstance(expected_file_count, bool)
            or not isinstance(expected_file_count, int)
            or expected_file_count != len(payloads)
        ):
            raise ValueError("Build artifact file count does not match its stored metadata.")

        try:
            manifest_bytes = zip_file.read(ARTIFACT_MANIFEST)
            checksum_file_bytes = zip_file.read(ARTIFACT_CHECKSUMS)
            if len(manifest_bytes) > 64 * 1024 or len(checksum_file_bytes) > 16 * 1024:
                raise ValueError("Build artifact metadata exceeds its size limit.")
            manifest = json.loads(
                manifest_bytes,
                object_pairs_hook=_reject_duplicate_json_keys,
                parse_constant=_reject_json_constant,
            )
        except (TypeError, ValueError, UnicodeDecodeError, zipfile.BadZipFile) as exc:
            raise ValueError("Build artifact manifest is not unambiguous UTF-8 JSON.") from exc
        if (
            not isinstance(manifest, dict)
            or manifest.get("format") != ARTIFACT_FORMAT
            or isinstance(manifest.get("format_version"), bool)
            or manifest.get("format_version") != ARTIFACT_VERSION
        ):
            raise ValueError("Build artifact manifest format or version is unsupported.")

        entries = manifest.get("files")
        if (
            not isinstance(entries, list)
            or len(entries) != len(payloads)
            or isinstance(manifest.get("file_count"), bool)
            or manifest.get("file_count") != len(payloads)
        ):
            raise ValueError("Build artifact manifest file inventory is incomplete.")
        observed: dict[str, dict[str, Any]] = {}
        for item in entries:
            if not isinstance(item, dict):
                raise ValueError("Build artifact manifest contains a malformed file entry.")
            path = _safe_relative_path(item.get("path"))
            size = item.get("size_bytes")
            digest = item.get("sha256")
            if (
                isinstance(size, bool)
                or not isinstance(size, int)
                or not isinstance(digest, str)
                or not _SHA256_RE.fullmatch(digest)
                or path in observed
            ):
                raise ValueError("Build artifact manifest contains invalid file metadata.")
            payload = payloads.get(path)
            if payload is None or len(payload) != size or hashlib.sha256(payload).hexdigest() != digest:
                raise ValueError("Build artifact content does not match its manifest digest.")
            observed[path] = {"size_bytes": size, "sha256": digest}

        declared_total = manifest.get("total_bytes")
        if (
            isinstance(declared_total, bool)
            or not isinstance(declared_total, int)
            or set(observed) != set(payloads)
            or declared_total != total_bytes
        ):
            raise ValueError("Build artifact manifest does not match its archive inventory.")

        try:
            checksum_text = checksum_file_bytes.decode("utf-8")
        except (UnicodeDecodeError, zipfile.BadZipFile) as exc:
            raise ValueError("Build artifact checksum file is not valid UTF-8.") from exc
        expected_checksums = {
            path: hashlib.sha256(payload).hexdigest()
            for path, payload in payloads.items()
        }
        expected_checksums[ARTIFACT_MANIFEST] = hashlib.sha256(
            manifest_bytes
        ).hexdigest()
        actual_checksums: dict[str, str] = {}
        for line in checksum_text.splitlines():
            digest, separator, path = line.partition("  ")
            if (
                not separator
                or not _SHA256_RE.fullmatch(digest)
                or path in actual_checksums
            ):
                raise ValueError("Build artifact checksum file is malformed.")
            actual_checksums[path] = digest
        if actual_checksums != expected_checksums:
            raise ValueError("Build artifact checksum coverage or digest does not match.")

        return {
            "sha256": archive_sha256,
            "size_bytes": len(archive_bytes),
            "file_count": len(payloads),
            "total_bytes": total_bytes,
            "manifest": manifest,
        }


def package_artifacts(directory: Path) -> dict[str, Any] | None:
    """Package only bounded ordinary files from a stopped runner's artifact mount.

    Returns None for an empty output directory. The runner process must have
    exited before this function is called; the host never reads the directory
    while untrusted code is still running.
    """
    root = Path(directory)
    try:
        root_stat = root.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISDIR(root_stat.st_mode) or stat.S_ISLNK(root_stat.st_mode):
        raise ValueError("Build artifact output root must be a real directory.")

    collected: list[tuple[str, bytes]] = []
    total_bytes = 0
    for path in sorted(root.rglob("*"), key=lambda value: value.as_posix()):
        metadata = path.lstat()
        if stat.S_ISLNK(metadata.st_mode):
            raise ValueError("Build artifact output contains a symbolic link.")
        if stat.S_ISDIR(metadata.st_mode):
            continue
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise ValueError("Build artifact output contains a special or hard-linked file.")
        relative = _safe_relative_path(path.relative_to(root).as_posix())
        if metadata.st_size > MAX_ARTIFACT_FILE_BYTES:
            raise ValueError("A build artifact exceeds the 16 MiB per-file limit.")
        total_bytes += metadata.st_size
        if total_bytes > MAX_ARTIFACT_TOTAL_BYTES:
            raise ValueError("Build artifacts exceed the 32 MiB expanded-size limit.")
        with path.open("rb") as stream:
            payload = stream.read(MAX_ARTIFACT_FILE_BYTES + 1)
        if len(payload) != metadata.st_size:
            raise ValueError("Build artifact changed while the host was packaging it.")
        collected.append((relative, payload))
        if len(collected) > MAX_ARTIFACT_FILES:
            raise ValueError("Build artifact output contains more than 100 files.")

    if not collected:
        return None

    file_entries = [
        {
            "path": path,
            "size_bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        }
        for path, payload in collected
    ]
    manifest_bytes = _canonical_json({
        "format": ARTIFACT_FORMAT,
        "format_version": ARTIFACT_VERSION,
        "files": file_entries,
        "file_count": len(collected),
        "total_bytes": total_bytes,
    })
    checksum_entries = [
        (path, hashlib.sha256(payload).hexdigest())
        for path, payload in collected
    ]
    checksum_entries.append((ARTIFACT_MANIFEST, hashlib.sha256(manifest_bytes).hexdigest()))
    checksum_bytes = "".join(
        f"{digest}  {path}\n"
        for path, digest in sorted(checksum_entries)
    ).encode("utf-8")

    output = io.BytesIO()
    with zipfile.ZipFile(
        output, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
    ) as archive:
        for path, payload in sorted(collected):
            archive.writestr(_zip_info(path), payload)
        archive.writestr(_zip_info(ARTIFACT_MANIFEST), manifest_bytes)
        archive.writestr(_zip_info(ARTIFACT_CHECKSUMS), checksum_bytes)
    archive_bytes = output.getvalue()
    if len(archive_bytes) > MAX_ARTIFACT_ARCHIVE_BYTES:
        raise ValueError("Compressed build artifacts exceed the 20 MiB storage limit.")
    metadata = validate_artifact_archive(
        archive_bytes,
        expected_file_count=len(collected),
    )
    return {
        "archive": archive_bytes,
        "sha256": metadata["sha256"],
        "size_bytes": metadata["size_bytes"],
        "file_count": metadata["file_count"],
        "total_bytes": metadata["total_bytes"],
    }
