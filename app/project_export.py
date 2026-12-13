"""Deterministic source exports with a manifest and per-file SHA-256 checksums."""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from typing import Any

from app.project_schema import CodeProjectDocument


MANIFEST_NAME = "UNFOLD_EXPORT_MANIFEST.json"
CHECKSUMS_NAME = "UNFOLD_EXPORT_SHA256SUMS.txt"
EXPORT_FORMAT = "unfold.source-project"
EXPORT_FORMAT_VERSION = 1


def _available_name(existing: set[str], preferred: str) -> str:
    """Choose a metadata filename without overwriting a user-owned project file."""
    if preferred not in existing:
        return preferred
    stem, suffix = preferred.rsplit(".", 1)
    counter = 1
    while f"{stem}_{counter}.{suffix}" in existing:
        counter += 1
    return f"{stem}_{counter}.{suffix}"


def _zip_info(path: str) -> zipfile.ZipInfo:
    """Use stable ZIP metadata so the same snapshot produces the same archive."""
    info = zipfile.ZipInfo(path, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    return info


def build_project_archive(record: dict[str, Any]) -> bytes:
    """Validate a saved project and return a portable ZIP with integrity metadata.

    The checksum file covers every original source file and the export manifest.
    It intentionally does not sign the archive or establish publisher identity.
    """
    document = CodeProjectDocument.model_validate(
        {
            "name": record.get("name"),
            "summary": record.get("summary"),
            "stack": record.get("stack") or "Web application",
            "files": record.get("files", []),
        }
    )
    sources = sorted(
        ((item.path, item.content.encode("utf-8")) for item in document.files),
        key=lambda item: item[0],
    )
    source_paths = {path for path, _ in sources}
    manifest_path = _available_name(source_paths, MANIFEST_NAME)
    checksum_path = _available_name(source_paths | {manifest_path}, CHECKSUMS_NAME)

    source_entries = [
        {
            "path": path,
            "size_bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        }
        for path, content in sources
    ]
    version = record.get("version_number")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        version = None
    manifest = {
        "format": EXPORT_FORMAT,
        "format_version": EXPORT_FORMAT_VERSION,
        "project": {
            "name": document.name,
            "summary": document.summary,
            "stack": document.stack,
            "version_number": version,
        },
        "files": source_entries,
        "integrity": {
            "algorithm": "SHA-256",
            "manifest_path": manifest_path,
            "checksum_file": checksum_path,
            "checksum_scope": "all source files and the export manifest",
            "signature": None,
        },
    }
    manifest_bytes = (
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    checksum_entries = [
        (path, hashlib.sha256(content).hexdigest()) for path, content in sources
    ]
    checksum_entries.append(
        (manifest_path, hashlib.sha256(manifest_bytes).hexdigest())
    )
    checksum_bytes = "".join(
        f"{digest}  {path}\n" for path, digest in checksum_entries
    ).encode("utf-8")

    output = io.BytesIO()
    with zipfile.ZipFile(
        output, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
    ) as archive:
        for path, content in sources:
            archive.writestr(_zip_info(path), content)
        archive.writestr(_zip_info(manifest_path), manifest_bytes)
        archive.writestr(_zip_info(checksum_path), checksum_bytes)
    return output.getvalue()
