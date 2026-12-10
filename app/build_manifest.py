"""Canonical, content-addressed Build & Verify input manifests.

The manifest records the saved source snapshot and the trusted runner selection
at queue time. It is an integrity descriptor, not a signed attestation and not
a claim that a mutable image reference identifies immutable image bytes. Docker
workers separately record the local immutable image ID used for execution.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from pydantic import ValidationError

from app import capabilities
from app.project_environment import resolve_project_environment
from app.project_schema import CodeProjectDocument

BUILD_MANIFEST_FORMAT = "unfold.build-manifest"
BUILD_MANIFEST_VERSION = 1


def canonical_json(value: Any) -> str:
    """Serialize JSON deterministically for hashing and storage."""
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def create_build_manifest(
    *,
    project_id: str,
    project_version: int,
    source_json: str,
    runner_image_reference: str | None = None,
) -> tuple[dict[str, Any], str]:
    """Create the deterministic build-input manifest and its SHA-256 digest."""
    if not isinstance(source_json, str):
        raise ValueError("Build source snapshot must be text.")
    try:
        snapshot = json.loads(source_json)
    except (TypeError, ValueError) as exc:
        raise ValueError("Build source snapshot is not valid JSON.") from exc

    document = CodeProjectDocument.model_validate(snapshot)
    if not isinstance(project_id, str) or not project_id.strip() or len(project_id) > 256:
        raise ValueError("Build project identifier is invalid.")
    if isinstance(project_version, bool) or not isinstance(project_version, int) or project_version < 1:
        raise ValueError("Build project version must be a positive integer.")

    files = []
    for item in sorted(document.files, key=lambda file: file.path):
        payload = item.content.encode("utf-8")
        files.append({
            "path": item.path,
            "size_bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        })

    profile = capabilities.detect_runner_profile([item["path"] for item in files])
    settings = capabilities.RUNNER_PROFILES.get(profile)
    if settings is None:
        raise ValueError("Source snapshot selected an unregistered runner profile.")
    if runner_image_reference is None:
        image_reference = capabilities.runner_image(profile)
    else:
        image_reference = runner_image_reference.strip()
        if (
            not image_reference
            or len(image_reference) > 256
            or any(character.isspace() for character in image_reference)
            or image_reference.startswith("-")
        ):
            raise ValueError("Build manifest runner image reference is invalid.")

    environment = resolve_project_environment(
        files=document.files,
        project_name=document.name,
        project_stack=document.stack,
        runner_profile=profile,
        runner_image_reference=image_reference,
    )

    manifest = {
        "format": BUILD_MANIFEST_FORMAT,
        "format_version": BUILD_MANIFEST_VERSION,
        "project": {
            "id": project_id,
            "version": project_version,
            "name": document.name,
            "summary": document.summary,
            "stack": document.stack,
        },
        "source": {
            "algorithm": "SHA-256",
            "snapshot_sha256": sha256_text(source_json),
            "file_count": len(files),
            "total_bytes": sum(item["size_bytes"] for item in files),
            "files": files,
        },
        "runner": {
            "profile": profile,
            "image_reference": image_reference,
            "label": settings["label"],
            "limitations": list(settings["limitations"]),
            "network_access": False,
        },
        "execution_policy": {
            "selection": "trusted-runner-registry",
            "user_supplied_images": False,
            "user_supplied_commands": False,
            "dependencies": "registered-profile-policy",
        },
    }
    if environment is not None:
        manifest["environment"] = environment
    return manifest, sha256_text(canonical_json(manifest))



def validate_build_manifest(job: dict[str, Any]) -> dict[str, Any] | None:
    """Validate a queue-time manifest against the immutable job row.

    Returns None only for a legacy row created before queue-time manifests were
    introduced. Partial, malformed, modified or internally inconsistent new
    manifests are rejected. A manifest is an integrity descriptor, not a
    signature: a database writer able to rewrite both content and digest is
    outside the protection provided by this check.
    """
    raw_manifest = job.get("build_manifest_json")
    stored_digest = job.get("build_manifest_sha256")
    stored_profile = job.get("runner_profile")
    stored_image = job.get("runner_image_reference")

    if raw_manifest in (None, "", "{}"):
        if stored_digest not in (None, "") or stored_profile not in (None, "") or stored_image not in (None, ""):
            raise ValueError("Build job has incomplete queue-time manifest metadata.")
        return None
    if not isinstance(raw_manifest, str):
        raise ValueError("Build job manifest must be stored as canonical JSON text.")
    if not isinstance(stored_digest, str) or len(stored_digest) != 64:
        raise ValueError("Build job manifest digest is missing or malformed.")
    if not isinstance(stored_profile, str) or not isinstance(stored_image, str):
        raise ValueError("Build job trusted runner selection is incomplete.")

    try:
        manifest = json.loads(raw_manifest)
    except (TypeError, ValueError) as exc:
        raise ValueError("Build job manifest is not valid JSON.") from exc
    if not isinstance(manifest, dict):
        raise ValueError("Build job manifest must be a JSON object.")
    try:
        canonical_manifest = canonical_json(manifest)
    except (TypeError, ValueError) as exc:
        raise ValueError("Build job manifest contains unsupported JSON values.") from exc
    if raw_manifest != canonical_manifest:
        raise ValueError("Build job manifest must use canonical JSON without duplicate keys.")
    version = manifest.get("format_version")
    if (
        manifest.get("format") != BUILD_MANIFEST_FORMAT
        or isinstance(version, bool)
        or not isinstance(version, int)
        or version != BUILD_MANIFEST_VERSION
    ):
        raise ValueError("Build job manifest format or version is not supported.")
    manifest_runner = manifest.get("runner")
    if not isinstance(manifest_runner, dict):
        raise ValueError("Build job manifest has no trusted runner declaration.")
    if stored_profile != manifest_runner.get("profile"):
        raise ValueError("Build job runner profile field does not match the queue-time manifest.")
    if stored_image != manifest_runner.get("image_reference"):
        raise ValueError("Build job runner image reference field does not match the queue-time manifest.")

    try:
        project_id = job["project_id"]
        project_version = job["project_version"]
        if (
            isinstance(project_version, bool)
            or not isinstance(project_version, int)
            or project_version < 1
        ):
            raise ValueError("Build job project version must be a positive integer.")
        source_json = job["source_json"]
        expected, expected_digest = create_build_manifest(
            project_id=project_id,
            project_version=project_version,
            source_json=source_json,
            runner_image_reference=manifest_runner["image_reference"],
        )
    except (KeyError, TypeError, ValueError, ValidationError) as exc:
        raise ValueError("Build job manifest cannot be reconstructed from its immutable source snapshot.") from exc

    if canonical_json(manifest) != canonical_json(expected):
        raise ValueError("Build job manifest does not match its immutable project/source snapshot.")
    if stored_digest != expected_digest:
        raise ValueError("Build job manifest SHA-256 digest does not match its contents.")
    return manifest
