"""Validated portable project environment declarations for UNFOLD.

The descriptor is intentionally declarative. It cannot select executables,
shell commands, arbitrary runner images, mounts, credentials or network access.
The environment lock generated here binds that declaration to UNFOLD's trusted
runner registry; it does not claim a resolved OCI digest until the worker inspects
the actual local image.
"""
from __future__ import annotations

import hashlib
import json
import tomllib
from typing import Any

from app import capabilities

PROJECT_DESCRIPTOR_PATH = "unfold.project.toml"
ENVIRONMENT_LOCK_PATH = "unfold.environment.lock.json"
PROJECT_FORMAT = "unfold.project"
PROJECT_FORMAT_VERSION = 1
LOCK_FORMAT = "unfold.environment-lock"
LOCK_FORMAT_VERSION = 1
SUPPORTED_TARGET = "linux-x86_64"
SUPPORTED_DEPENDENCY_POLICY = "registered-profile"


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject duplicate JSON object keys instead of silently keeping the last."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON constant is not permitted: {value}")


def _exact_keys(value: Any, expected: set[str], label: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a TOML table.")
    actual = set(value)
    missing = expected - actual
    unknown = actual - expected
    if missing or unknown:
        details = []
        if missing:
            details.append("missing " + ", ".join(sorted(missing)))
        if unknown:
            details.append("unsupported " + ", ".join(sorted(unknown)))
        raise ValueError(f"{label} has invalid fields ({'; '.join(details)}).")
    return value


def parse_project_descriptor(
    content: str,
    *,
    project_name: str,
    project_stack: str,
    runner_profile: str,
) -> dict:
    """Parse the deliberately small unfold.project.toml v1 schema."""
    if not isinstance(content, str) or len(content.encode("utf-8")) > 16_384:
        raise ValueError("unfold.project.toml must be UTF-8 text no larger than 16 KiB.")
    try:
        raw = tomllib.loads(content)
    except (tomllib.TOMLDecodeError, TypeError) as exc:
        raise ValueError(f"unfold.project.toml is invalid TOML: {exc}") from exc

    root = _exact_keys(raw, {"format", "format_version", "project", "environment"}, "Project descriptor")
    if (
        root["format"] != PROJECT_FORMAT
        or isinstance(root["format_version"], bool)
        or not isinstance(root["format_version"], int)
        or root["format_version"] != PROJECT_FORMAT_VERSION
    ):
        raise ValueError("unfold.project.toml format or version is not supported.")

    project = _exact_keys(root["project"], {"name", "stack"}, "Project descriptor [project]")
    if project["name"] != project_name or project["stack"] != project_stack:
        raise ValueError("Project descriptor identity must match the saved Code Studio project.")

    environment = _exact_keys(
        root["environment"],
        {"runner_profile", "target", "dependency_policy"},
        "Project descriptor [environment]",
    )
    declared_profile = environment["runner_profile"]
    if not isinstance(declared_profile, str) or declared_profile not in capabilities.RUNNER_PROFILES:
        raise ValueError("Project descriptor runner_profile is not registered by UNFOLD.")
    if declared_profile != runner_profile:
        raise ValueError("Project descriptor runner_profile does not match the source-selected trusted profile.")
    if environment["target"] != SUPPORTED_TARGET:
        raise ValueError("The current offline runner profiles support only linux-x86_64 targets.")
    if environment["dependency_policy"] != SUPPORTED_DEPENDENCY_POLICY:
        raise ValueError("Project descriptor must use the registered-profile dependency policy.")

    return {
        "format": PROJECT_FORMAT,
        "format_version": PROJECT_FORMAT_VERSION,
        "project": {"name": project_name, "stack": project_stack},
        "environment": {
            "runner_profile": runner_profile,
            "target": SUPPORTED_TARGET,
            "dependency_policy": SUPPORTED_DEPENDENCY_POLICY,
        },
    }


def create_environment_lock(
    *,
    descriptor: dict,
    descriptor_sha256: str,
    runner_image_reference: str,
) -> dict:
    """Create a deterministic lock description from trusted, declared inputs."""
    profile = descriptor["environment"]["runner_profile"]
    settings = capabilities.RUNNER_PROFILES[profile]
    return {
        "format": LOCK_FORMAT,
        "format_version": LOCK_FORMAT_VERSION,
        "project_descriptor_sha256": descriptor_sha256,
        "target": {
            "operating_system": "linux",
            "architecture": "x86_64",
        },
        "toolchain": {
            "runner_profile": profile,
            "runner_image_reference": runner_image_reference,
            "label": settings["label"],
            "limitations": list(settings["limitations"]),
            "image_identity": None,
            "image_identity_status": "resolved on the dedicated worker at execution time",
        },
        "dependencies": {
            "policy": SUPPORTED_DEPENDENCY_POLICY,
            "external_package_installs": False,
            "network_access": False,
            "lockfiles": "validated only where the registered runner profile supports them",
        },
        "verification": {
            "plan": "registered-profile",
            "commands": "worker-owned fixed verifier",
            "user_commands": False,
        },
        "reproducibility": {
            "status": "profile-reference-locked",
            "bit_for_bit_verified": False,
            "note": "The worker records the resolved local image ID; this lock is not a signed or byte-reproducibility attestation.",
        },
    }


def resolve_project_environment(
    *,
    files: list,
    project_name: str,
    project_stack: str,
    runner_profile: str,
    runner_image_reference: str,
) -> dict | None:
    """Validate optional project descriptor/lock and return manifest evidence.

    No descriptor means no additional manifest field, preserving compatibility
    with earlier format-v1 build manifests. A committed environment lock must
    equal the lock reconstructed from the descriptor and trusted runner registry.
    """
    by_path = {item.path: item.content for item in files}
    descriptor_content = by_path.get(PROJECT_DESCRIPTOR_PATH)
    lock_content = by_path.get(ENVIRONMENT_LOCK_PATH)
    if descriptor_content is None:
        if lock_content is not None:
            raise ValueError("An environment lock requires unfold.project.toml.")
        return None

    descriptor = parse_project_descriptor(
        descriptor_content,
        project_name=project_name,
        project_stack=project_stack,
        runner_profile=runner_profile,
    )
    descriptor_sha256 = sha256_text(descriptor_content)
    lock = create_environment_lock(
        descriptor=descriptor,
        descriptor_sha256=descriptor_sha256,
        runner_image_reference=runner_image_reference,
    )
    lock_sha256 = sha256_text(canonical_json(lock))
    lock_status = "derived_at_queue_time"

    if lock_content is not None:
        if len(lock_content.encode("utf-8")) > 32_768:
            raise ValueError("unfold.environment.lock.json exceeds the 32 KiB size limit.")
        try:
            supplied_lock = json.loads(
                lock_content,
                object_pairs_hook=_unique_json_object,
                parse_constant=_reject_json_constant,
            )
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "unfold.environment.lock.json must be valid JSON without duplicate keys or non-finite values."
            ) from exc
        if not isinstance(supplied_lock, dict) or canonical_json(supplied_lock) != canonical_json(lock):
            raise ValueError("Committed environment lock does not match the descriptor and trusted runner registry.")
        lock_status = "committed_and_verified"

    return {
        "descriptor": {
            "path": PROJECT_DESCRIPTOR_PATH,
            "sha256": descriptor_sha256,
            "format": PROJECT_FORMAT,
            "format_version": PROJECT_FORMAT_VERSION,
        },
        "lock": {
            "path": ENVIRONMENT_LOCK_PATH,
            "sha256": lock_sha256,
            "format": LOCK_FORMAT,
            "format_version": LOCK_FORMAT_VERSION,
            "status": lock_status,
            "document": lock,
        },
    }
