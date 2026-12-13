"""Deterministic owner-scoped Build & Verify result bundles.

A result bundle contains the exact validated source snapshot plus its queue-time
manifest, bounded execution evidence, bounded logs, optional validated compiled
outputs and SHA-256 checksums. It does not claim to contain a signed build
attestation.
"""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from typing import Any

from app import build_artifacts
from app.build_manifest import validate_build_manifest
from app.project_environment import canonical_json as canonical_environment_json
from app.project_schema import CodeProjectDocument

BUNDLE_FORMAT = "unfold.build-result"
BUNDLE_VERSION = 1
MANIFEST_NAME = "UNFOLD_BUILD_RESULT.json"
EVIDENCE_NAME = "build-evidence.json"
BUILD_MANIFEST_NAME = "build-manifest.json"
LOG_NAME = "build.log"
CHECKSUMS_NAME = "SHA256SUMS.txt"
MAX_SOURCE_BYTES = 220_000
MAX_LOG_BYTES = 24_000
MAX_EVIDENCE_BYTES = 64 * 1024


def _tail_utf8_bytes(value: str, limit: int) -> bytes:
    """Return the last limit UTF-8 bytes without starting inside a code point."""
    payload = value.encode("utf-8", errors="replace")
    if len(payload) <= limit:
        return payload
    start = len(payload) - limit
    while start < len(payload) and payload[start] & 0b1100_0000 == 0b1000_0000:
        start += 1
    return payload[start:]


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


def _zip_info(path: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(path, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    return info


def build_build_result_bundle(job: dict[str, Any]) -> bytes:
    """Validate a finished owner-scoped job and return a reproducible ZIP."""
    terminal_statuses = {"succeeded", "failed", "timed_out", "cancelled"}
    if job.get("status") not in terminal_statuses:
        raise ValueError("Build result bundles are available only after a job finishes.")

    source_json = job.get("source_json")
    if not isinstance(source_json, str):
        raise ValueError("Build job source snapshot is unavailable.")
    try:
        snapshot = json.loads(source_json)
        document = CodeProjectDocument.model_validate(snapshot)
    except (TypeError, ValueError) as exc:
        raise ValueError("Build job source snapshot no longer passes validation.") from exc

    source_payloads: list[tuple[str, bytes]] = []
    total_bytes = 0
    for item in sorted(document.files, key=lambda value: value.path):
        payload = item.content.encode("utf-8")
        total_bytes += len(payload)
        if total_bytes > MAX_SOURCE_BYTES:
            raise ValueError("Build job source snapshot exceeds the export size limit.")
        source_payloads.append(("source/" + item.path, payload))

    source_digest = hashlib.sha256(source_json.encode("utf-8")).hexdigest()
    if job.get("source_sha256") != source_digest:
        raise ValueError("Build job source digest does not match its stored snapshot.")

    try:
        validated_manifest = validate_build_manifest(job)
    except ValueError as exc:
        raise ValueError("Build result manifest failed integrity validation.") from exc
    build_manifest = validated_manifest or {}
    build_evidence = job.get("build_evidence")
    if not isinstance(build_evidence, dict):
        build_evidence = {}

    evidence_payload = _canonical_json(build_evidence)
    if len(evidence_payload) > MAX_EVIDENCE_BYTES:
        raise ValueError("Build evidence exceeds the result bundle size limit.")

    logs = job.get("logs") or ""
    if not isinstance(logs, str):
        logs = str(logs)
    log_payload = _tail_utf8_bytes(logs, MAX_LOG_BYTES)

    artifact_archive = job.get("artifact_archive")
    artifact_sha256 = job.get("artifact_sha256")
    artifact_file_count = job.get("artifact_file_count", 0)
    artifact_size_bytes = job.get("artifact_size_bytes", 0)
    artifact_expanded_size_bytes = job.get("artifact_expanded_size_bytes", 0)
    artifact_payload: bytes | None = None
    artifact_result = {
        "compiled_outputs_included": False,
        "file_count": 0,
        "note": "No validated compiled artifact archive was persisted; see build-evidence.json for the runner collection status.",
    }
    if artifact_archive is None:
        if artifact_sha256 is not None or artifact_file_count not in (None, 0) or artifact_size_bytes not in (None, 0) or artifact_expanded_size_bytes not in (None, 0):
            raise ValueError("Build result artifact metadata exists without an artifact archive.")
    else:
        if not isinstance(artifact_sha256, str):
            raise ValueError("Build result artifact archive digest is missing.")
        if (
            isinstance(artifact_file_count, bool)
            or not isinstance(artifact_file_count, int)
            or artifact_file_count < 1
        ):
            raise ValueError("Build result artifact file count is invalid.")
        try:
            checked_artifact = build_artifacts.validate_artifact_archive(
                artifact_archive,
                expected_sha256=artifact_sha256,
                expected_file_count=artifact_file_count,
            )
        except ValueError as exc:
            raise ValueError("Build result artifact archive failed integrity validation.") from exc
        if (
            isinstance(artifact_size_bytes, bool)
            or not isinstance(artifact_size_bytes, int)
            or artifact_size_bytes != checked_artifact["size_bytes"]
            or isinstance(artifact_expanded_size_bytes, bool)
            or not isinstance(artifact_expanded_size_bytes, int)
            or artifact_expanded_size_bytes != checked_artifact["total_bytes"]
        ):
            raise ValueError("Build result artifact size metadata does not match its validated archive.")
        artifact_payload = bytes(artifact_archive)
        artifact_result = {
            "compiled_outputs_included": True,
            "archive_path": "artifacts/build-artifacts.zip",
            "archive_sha256": checked_artifact["sha256"],
            "archive_size_bytes": checked_artifact["size_bytes"],
            "file_count": checked_artifact["file_count"],
            "expanded_bytes": checked_artifact["total_bytes"],
            "format": build_artifacts.ARTIFACT_FORMAT,
            "format_version": build_artifacts.ARTIFACT_VERSION,
            "signature": None,
        }

    environment = build_manifest.get("environment")
    environment_lock_payload: bytes | None = None
    environment_result = None
    if environment is not None:
        if not isinstance(environment, dict) or not isinstance(environment.get("lock"), dict):
            raise ValueError("Build result environment lock metadata is malformed.")
        lock_record = environment["lock"]
        lock_document = lock_record.get("document")
        if not isinstance(lock_document, dict):
            raise ValueError("Build result environment lock document is missing.")
        lock_digest = hashlib.sha256(
            canonical_environment_json(lock_document).encode("utf-8")
        ).hexdigest()
        if lock_record.get("sha256") != lock_digest:
            raise ValueError("Build result environment lock digest does not match its document.")
        environment_lock_payload = _canonical_json(lock_document)
        environment_result = {
            "descriptor": environment.get("descriptor"),
            "lock": {
                "path": "unfold.environment.lock.json",
                "sha256": lock_digest,
                "status": lock_record.get("status"),
            },
        }

    result_manifest = {
        "format": BUNDLE_FORMAT,
        "format_version": BUNDLE_VERSION,
        "job": {
            "id": str(job.get("id", "")),
            "status": job["status"],
            "project_id": str(job.get("project_id", "")),
            "project_version": job.get("project_version"),
            "project_name": document.name,
            "stack": document.stack,
            "queued_at": job.get("queued_at"),
            "started_at": job.get("started_at"),
            "finished_at": job.get("finished_at"),
            "attempts": job.get("attempts"),
            "exit_code": job.get("exit_code"),
            "duration_ms": job.get("duration_ms"),
            "error_code": job.get("error_code"),
        },
        "source": {
            "path_prefix": "source/",
            "algorithm": "SHA-256",
            "snapshot_sha256": source_digest,
            "file_count": len(source_payloads),
            "total_bytes": total_bytes,
        },
        "build_manifest": {
            "format": build_manifest.get("format"),
            "format_version": build_manifest.get("format_version"),
            "sha256": job.get("build_manifest_sha256"),
            "runner_profile": job.get("runner_profile"),
            "runner_image_reference": job.get("runner_image_reference"),
            "status": "present" if build_manifest else "legacy_unmanifested",
            "signature": None,
        },
        "execution_evidence": {
            "path": EVIDENCE_NAME,
            "schema_version": build_evidence.get("schema_version"),
            "signature": None,
        },
        "logs": {
            "path": LOG_NAME,
            "size_bytes": len(log_payload),
            "truncated_to_last_bytes": MAX_LOG_BYTES,
        },
        "artifacts": artifact_result,
        "integrity": {
            "algorithm": "SHA-256",
            "checksums_path": CHECKSUMS_NAME,
            "checksum_scope": "all bundle entries except the checksum file itself",
            "signature": None,
        },
    }

    if environment_result is not None:
        result_manifest["environment"] = environment_result

    entries: list[tuple[str, bytes]] = [
        *source_payloads,
        (MANIFEST_NAME, _canonical_json(result_manifest)),
        (BUILD_MANIFEST_NAME, _canonical_json(build_manifest)),
        (EVIDENCE_NAME, evidence_payload),
        (LOG_NAME, log_payload),
    ]
    if environment_lock_payload is not None:
        entries.append(("unfold.environment.lock.json", environment_lock_payload))
    if artifact_payload is not None:
        entries.append(("artifacts/build-artifacts.zip", artifact_payload))
    checksums = "".join(
        f"{hashlib.sha256(payload).hexdigest()}  {path}\n"
        for path, payload in sorted(entries, key=lambda item: item[0])
    ).encode("utf-8")
    entries.append((CHECKSUMS_NAME, checksums))

    output = io.BytesIO()
    with zipfile.ZipFile(
        output,
        mode="w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=6,
    ) as archive:
        for path, payload in sorted(entries, key=lambda item: item[0]):
            archive.writestr(_zip_info(path), payload)
    return output.getvalue()
