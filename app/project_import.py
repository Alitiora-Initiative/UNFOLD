"""Safe, integrity-checked import for UNFOLD source-project ZIP archives."""
from __future__ import annotations

import hashlib
import io
import json
import re
import stat
import zipfile
import zlib
from pathlib import PurePosixPath
from typing import Any

from app.project_schema import CodeProjectDocument, ProjectFile

EXPORT_FORMAT = "unfold.source-project"
EXPORT_FORMAT_VERSION = 1
MANIFEST_FORMAT_KEY = "format"
CHECKSUM_PATTERN = re.compile(r"^[0-9a-f]{64}$")
MAX_ARCHIVE_BYTES = 1_000_000
MAX_ENTRIES = 26
MAX_TOTAL_SOURCE_BYTES = 220_000
MAX_SOURCE_FILE_BYTES = 50_000
MAX_METADATA_BYTES = 32_768


class ProjectImportError(ValueError):
    """Raised when an uploaded archive is not a valid UNFOLD project export."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_archive_path(value: Any, *, metadata: bool = False) -> str:
    if not isinstance(value, str) or not value or len(value) > 180:
        raise ProjectImportError("Project archive contains an invalid file path.")
    if (
        "\\" in value
        or value.startswith("/")
        or "\x00" in value
        or any(ord(char) < 32 for char in value)
    ):
        raise ProjectImportError("Project archive contains an unsafe file path.")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in value.split("/")):
        raise ProjectImportError("Project archive contains an unsafe file path (path traversal is not permitted).")
    if metadata and path.name != value:
        raise ProjectImportError("UNFOLD export metadata files must be at the archive root.")
    return value


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject duplicate JSON keys rather than silently selecting the last value."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON constant is not permitted: {value}")


def _decode_json(data: bytes, label: str) -> dict:
    try:
        value = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=_unique_json_object,
            parse_constant=_reject_json_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ProjectImportError(
            f"{label} is not unambiguous UTF-8 JSON without non-finite values."
        ) from exc
    if not isinstance(value, dict):
        raise ProjectImportError(f"{label} must be a JSON object.")
    return value


def _read_entry(
    archive: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    label: str,
    *,
    max_bytes: int = MAX_SOURCE_FILE_BYTES,
) -> bytes:
    """Read one ZIP entry with a hard limit on bytes actually decompressed.

    ZIP central-directory sizes are untrusted metadata. Check the declared size
    early, but also count the bytes returned by the decompressor so an entry
    whose header understates its output cannot allocate unbounded memory.
    """
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 0:
        raise ValueError("ZIP entry read limit must be a non-negative integer.")
    if info.file_size < 0 or info.file_size > max_bytes:
        raise ProjectImportError(f"Project archive entry exceeds its size limit: {label}")

    payload = bytearray()
    try:
        with archive.open(info, mode="r") as stream:
            while True:
                remaining = max_bytes + 1 - len(payload)
                chunk = stream.read(min(64 * 1024, remaining))
                if not chunk:
                    break
                payload.extend(chunk)
                if len(payload) > max_bytes:
                    raise ProjectImportError(
                        f"Project archive entry expands beyond its size limit: {label}"
                    )
    except ProjectImportError:
        raise
    except (zipfile.BadZipFile, EOFError, OSError, RuntimeError, zipfile.LargeZipFile, zlib.error) as exc:
        raise ProjectImportError(f"Project archive entry could not be read safely: {label}") from exc

    if len(payload) != info.file_size:
        raise ProjectImportError(
            f"Project archive entry size does not match its ZIP metadata: {label}"
        )
    return bytes(payload)


def _checksum_map(data: bytes) -> dict[str, str]:
    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ProjectImportError("SHA256SUMS.txt must be UTF-8 text.") from exc
    observed: dict[str, str] = {}
    for line in content.splitlines():
        if not line:
            continue
        if "  " not in line:
            raise ProjectImportError("SHA256SUMS.txt contains a malformed checksum line.")
        digest, raw_path = line.split("  ", 1)
        path = _safe_archive_path(raw_path)
        if not CHECKSUM_PATTERN.fullmatch(digest):
            raise ProjectImportError("SHA256SUMS.txt contains an invalid SHA-256 digest.")
        if path in observed:
            raise ProjectImportError("SHA256SUMS.txt contains a duplicate path.")
        observed[path] = digest
    if not observed:
        raise ProjectImportError("SHA256SUMS.txt is empty.")
    return observed


def parse_project_archive(content: bytes) -> CodeProjectDocument:
    """Validate a deterministic UNFOLD export ZIP without extracting to disk."""
    if not isinstance(content, bytes) or not content:
        raise ProjectImportError("Upload a non-empty UNFOLD project ZIP.")
    if len(content) > MAX_ARCHIVE_BYTES:
        raise ProjectImportError("Project archive exceeds the 1 MB import limit.")

    try:
        archive = zipfile.ZipFile(io.BytesIO(content), mode="r")
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise ProjectImportError("The uploaded file is not a valid ZIP archive.") from exc

    with archive:
        infos = archive.infolist()
        if not infos or len(infos) > MAX_ENTRIES:
            raise ProjectImportError("Project archive has an invalid number of entries.")

        info_by_name: dict[str, zipfile.ZipInfo] = {}
        total_uncompressed = 0
        for info in infos:
            path = _safe_archive_path(info.filename)
            if path in info_by_name:
                raise ProjectImportError("Project archive contains duplicate file paths.")
            if info.is_dir():
                raise ProjectImportError("Project archive directory entries are not supported.")
            mode = info.external_attr >> 16
            file_type = stat.S_IFMT(mode)
            if stat.S_ISLNK(mode):
                raise ProjectImportError("Project archive symbolic links are not permitted.")
            if file_type not in {0, stat.S_IFREG}:
                raise ProjectImportError("Project archive special files are not permitted.")
            if info.flag_bits & 0x1:
                raise ProjectImportError("Encrypted project archives are not supported.")
            if info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}:
                raise ProjectImportError("Project archive uses an unsupported compression method.")
            if info.file_size < 0 or info.file_size > MAX_SOURCE_FILE_BYTES:
                raise ProjectImportError("Project archive contains an oversized entry.")
            total_uncompressed += info.file_size
            if total_uncompressed > MAX_TOTAL_SOURCE_BYTES + (2 * MAX_METADATA_BYTES):
                raise ProjectImportError("Project archive expands beyond the allowed total size.")
            info_by_name[path] = info

        # Locate the one manifest by its format marker rather than trusting a
        # fixed filename; the exporter renames metadata when user files collide.
        manifests: list[tuple[str, bytes, dict]] = []
        for path, info in info_by_name.items():
            if not path.lower().endswith(".json") or info.file_size > MAX_METADATA_BYTES:
                continue
            raw = _read_entry(archive, info, path, max_bytes=MAX_METADATA_BYTES)
            # First identify likely export manifests without treating an
            # unrelated user-owned JSON source file as archive metadata. Once
            # the format marker matches, parse strictly: duplicate keys and
            # non-finite constants must never be interpreted ambiguously.
            try:
                candidate = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if isinstance(candidate, dict) and candidate.get(MANIFEST_FORMAT_KEY) == EXPORT_FORMAT:
                value = _decode_json(raw, "UNFOLD export manifest")
                manifests.append((path, raw, value))
        if len(manifests) != 1:
            raise ProjectImportError("Project archive must contain exactly one UNFOLD export manifest.")

        manifest_path, manifest_bytes, manifest = manifests[0]
        if (
            isinstance(manifest.get("format_version"), bool)
            or not isinstance(manifest.get("format_version"), int)
            or manifest.get("format_version") != EXPORT_FORMAT_VERSION
        ):
            raise ProjectImportError("UNFOLD export manifest version is not supported.")
        if set(manifest) != {"format", "format_version", "project", "files", "integrity"}:
            raise ProjectImportError("UNFOLD export manifest contains unsupported fields.")
        project = manifest.get("project")
        integrity = manifest.get("integrity")
        entries = manifest.get("files")
        if not isinstance(project, dict) or not isinstance(integrity, dict) or not isinstance(entries, list):
            raise ProjectImportError("UNFOLD export manifest is missing required sections.")
        if set(project) != {"name", "summary", "stack", "version_number"}:
            raise ProjectImportError("UNFOLD export project metadata contains unsupported fields.")
        version_number = project.get("version_number")
        if version_number is not None and (
            isinstance(version_number, bool)
            or not isinstance(version_number, int)
            or version_number < 1
        ):
            raise ProjectImportError("UNFOLD export project version is invalid.")
        if set(integrity) != {
            "algorithm", "manifest_path", "checksum_file", "checksum_scope", "signature"
        }:
            raise ProjectImportError("UNFOLD export integrity metadata contains unsupported fields.")
        if integrity.get("algorithm") != "SHA-256" or integrity.get("signature") is not None:
            raise ProjectImportError("Only unsigned SHA-256 UNFOLD source exports are supported.")
        if integrity.get("checksum_scope") != "all source files and the export manifest":
            raise ProjectImportError("UNFOLD export checksum scope is not supported.")
        declared_manifest_path = _safe_archive_path(
            integrity.get("manifest_path"), metadata=True
        )
        if declared_manifest_path != manifest_path:
            raise ProjectImportError("UNFOLD export manifest path does not match its archive entry.")

        checksum_path = _safe_archive_path(integrity.get("checksum_file"), metadata=True)
        if checksum_path == manifest_path:
            raise ProjectImportError("Manifest and checksum file paths must be distinct.")
        if checksum_path not in info_by_name:
            raise ProjectImportError("Project archive is missing its SHA256SUMS file.")
        if checksum_path in {item.get("path") for item in entries if isinstance(item, dict)}:
            raise ProjectImportError("Export metadata paths cannot also be source files.")

        if not 1 <= len(entries) <= 24:
            raise ProjectImportError("Export manifest must list between one and 24 source files.")

        source_paths: set[str] = set()
        source_files: list[ProjectFile] = []
        expected_checksums: dict[str, str] = {}
        total_source_bytes = 0

        for item in entries:
            if not isinstance(item, dict) or set(item) != {"path", "size_bytes", "sha256"}:
                raise ProjectImportError("Export manifest contains an invalid source-file record.")
            declared_size = item["size_bytes"]
            declared_digest = item["sha256"]
            if (
                isinstance(declared_size, bool)
                or not isinstance(declared_size, int)
                or declared_size < 0
                or declared_size > MAX_SOURCE_FILE_BYTES
            ):
                raise ProjectImportError("Export manifest contains an invalid source-file size.")
            if not isinstance(declared_digest, str) or not CHECKSUM_PATTERN.fullmatch(declared_digest):
                raise ProjectImportError("Export manifest contains an invalid source-file SHA-256 digest.")
            path = _safe_archive_path(item["path"])
            if path in source_paths or path in {manifest_path, checksum_path}:
                raise ProjectImportError("Export manifest contains duplicate or reserved paths.")
            source_paths.add(path)
            info = info_by_name.get(path)
            if info is None:
                raise ProjectImportError(f"Project archive is missing source file: {path}")
            if info.file_size > MAX_SOURCE_FILE_BYTES:
                raise ProjectImportError(f"Project source file exceeds its size limit: {path}")
            payload = _read_entry(archive, info, path, max_bytes=MAX_SOURCE_FILE_BYTES)
            total_source_bytes += len(payload)
            if total_source_bytes > MAX_TOTAL_SOURCE_BYTES:
                raise ProjectImportError("Project source exceeds the 220 KB limit.")
            if declared_size != len(payload):
                raise ProjectImportError(f"Project source size does not match the export manifest: {path}")
            digest = _sha256(payload)
            if declared_digest != digest:
                raise ProjectImportError(f"Project source digest does not match the export manifest: {path}")
            expected_checksums[path] = digest
            try:
                text = payload.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ProjectImportError(f"Project source file is not UTF-8 text: {path}") from exc
            try:
                source_files.append(ProjectFile(path=path, content=text))
            except Exception as exc:
                raise ProjectImportError(f"Project source file failed path or content validation: {path}") from exc

        if len(info_by_name) != len(source_paths) + 2:
            raise ProjectImportError("Project archive contains unexpected files or directories.")
        if manifest_path not in info_by_name:
            raise ProjectImportError("Project archive manifest is missing.")
        if info_by_name[manifest_path].file_size > MAX_METADATA_BYTES:
            raise ProjectImportError("Project archive manifest is too large.")
        if info_by_name[checksum_path].file_size > MAX_METADATA_BYTES:
            raise ProjectImportError("Project archive checksum file is too large.")

        expected_checksums[manifest_path] = _sha256(manifest_bytes)
        checksum_data = _read_entry(
            archive,
            info_by_name[checksum_path],
            checksum_path,
            max_bytes=MAX_METADATA_BYTES,
        )
        observed_checksums = _checksum_map(checksum_data)
        if observed_checksums != expected_checksums:
            raise ProjectImportError("SHA256SUMS.txt does not cover exactly the source files and export manifest.")

        try:
            document = CodeProjectDocument(
                name=project["name"],
                summary=project["summary"],
                stack=project["stack"],
                files=source_files,
            )
        except Exception as exc:
            raise ProjectImportError("Imported project failed UNFOLD source validation.") from exc
        return document
