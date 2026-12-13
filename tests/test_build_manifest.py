import hashlib
import json

import pytest
from pydantic import ValidationError

from app.build_manifest import (
    BUILD_MANIFEST_FORMAT,
    BUILD_MANIFEST_VERSION,
    canonical_json,
    create_build_manifest,
    validate_build_manifest,
)
from app.build_jobs import create_job
from app import storage


def rust_snapshot(content="pub fn answer() -> u8 { 42 }\n"):
    return {
        "name": "Rust fixture",
        "summary": "A tiny deterministic build fixture.",
        "stack": "Rust",
        "files": [
            {"path": "src/lib.rs", "content": content},
            {"path": "Cargo.toml", "content": "[package]\nname = \"fixture\"\nversion = \"0.1.0\"\nedition = \"2021\"\n"},
        ],
    }


def source_json(snapshot):
    return json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))


def test_build_manifest_is_deterministic_and_content_addressed(monkeypatch):
    monkeypatch.delenv("UNFOLD_BUILD_RUNNER_RUST_IMAGE", raising=False)
    source = source_json(rust_snapshot())

    first, first_digest = create_build_manifest(
        project_id="project-1",
        project_version=4,
        source_json=source,
    )
    second, second_digest = create_build_manifest(
        project_id="project-1",
        project_version=4,
        source_json=source,
    )

    assert first == second
    assert first_digest == second_digest
    assert first_digest == hashlib.sha256(canonical_json(first).encode("utf-8")).hexdigest()
    assert first["format"] == BUILD_MANIFEST_FORMAT
    assert first["format_version"] == BUILD_MANIFEST_VERSION
    assert first["project"]["version"] == 4
    assert first["runner"]["profile"] == "rust"
    assert first["runner"]["network_access"] is False
    assert first["source"]["snapshot_sha256"] == hashlib.sha256(source.encode("utf-8")).hexdigest()
    assert [item["path"] for item in first["source"]["files"]] == [
        "Cargo.toml",
        "src/lib.rs",
    ]


def test_source_or_runner_reference_changes_manifest_digest(monkeypatch):
    source = source_json(rust_snapshot())
    baseline, baseline_digest = create_build_manifest(
        project_id="project-1",
        project_version=1,
        source_json=source,
    )
    changed_source, changed_source_digest = create_build_manifest(
        project_id="project-1",
        project_version=1,
        source_json=source_json(rust_snapshot("pub fn answer() -> u8 { 43 }\n")),
    )
    monkeypatch.setenv("UNFOLD_BUILD_RUNNER_RUST_IMAGE", "unfold-rust-runner:test-v2")
    changed_runner, changed_runner_digest = create_build_manifest(
        project_id="project-1",
        project_version=1,
        source_json=source,
    )

    assert changed_source["source"]["snapshot_sha256"] != baseline["source"]["snapshot_sha256"]
    assert changed_source_digest != baseline_digest
    assert changed_runner["runner"]["image_reference"] == "unfold-rust-runner:test-v2"
    assert changed_runner_digest != baseline_digest


def test_build_manifest_rejects_invalid_snapshots_and_identifiers():
    with pytest.raises(ValueError, match="valid JSON"):
        create_build_manifest(project_id="project-1", project_version=1, source_json="{")
    with pytest.raises((ValueError, ValidationError)):
        create_build_manifest(
            project_id="project-1",
            project_version=1,
            source_json=source_json({
                **rust_snapshot(),
                "files": [{"path": "../escape.rs", "content": "unsafe"}],
            }),
        )
    with pytest.raises(ValueError, match="positive integer"):
        create_build_manifest(
            project_id="project-1",
            project_version=0,
            source_json=source_json(rust_snapshot()),
        )


def test_build_job_persists_owner_scoped_manifest_and_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "build-manifest.sqlite3")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("UNFOLD_BUILD_RUNNER_RUST_IMAGE", raising=False)

    created = create_job(
        owner_id="alice",
        project_id="project-manifest",
        project={
            **rust_snapshot(),
            "version_number": 5,
        },
    )

    loaded = __import__("app.build_jobs", fromlist=["get_job"]).get_job(created["id"], "alice")
    assert loaded is not None
    assert loaded["build_manifest"]["format"] == BUILD_MANIFEST_FORMAT
    assert loaded["build_manifest"]["runner"]["profile"] == "rust"
    assert loaded["runner_profile"] == "rust"
    assert loaded["runner_image_reference"] == "unfold-build-runner-rust:1"
    assert len(loaded["build_manifest_sha256"]) == 64
    assert loaded["build_manifest_sha256"] == hashlib.sha256(
        canonical_json(loaded["build_manifest"]).encode("utf-8")
    ).hexdigest()
    assert __import__("app.build_jobs", fromlist=["get_job"]).get_job(created["id"], "bob") is None



def manifest_job():
    source = source_json(rust_snapshot())
    manifest, digest = create_build_manifest(
        project_id="project-locked",
        project_version=8,
        source_json=source,
    )
    return {
        "id": "job-locked",
        "project_id": "project-locked",
        "project_version": 8,
        "source_json": source,
        "build_manifest_json": canonical_json(manifest),
        "build_manifest_sha256": digest,
        "runner_profile": manifest["runner"]["profile"],
        "runner_image_reference": manifest["runner"]["image_reference"],
    }


def test_worker_manifest_validation_reconstructs_source_and_runner_contract(monkeypatch):
    monkeypatch.delenv("UNFOLD_BUILD_RUNNER_RUST_IMAGE", raising=False)
    job = manifest_job()

    validated = validate_build_manifest(job)

    assert validated is not None
    assert validated["project"]["id"] == "project-locked"
    assert validated["runner"]["profile"] == "rust"
    assert validated["source"]["snapshot_sha256"] == hashlib.sha256(
        job["source_json"].encode("utf-8")
    ).hexdigest()


@pytest.mark.parametrize("version", [True, 1.0, "1", 2])
def test_worker_manifest_validation_rejects_invalid_format_versions(version):
    job = manifest_job()
    manifest = json.loads(job["build_manifest_json"])
    manifest["format_version"] = version
    job["build_manifest_json"] = canonical_json(manifest)

    with pytest.raises(ValueError, match="format or version"):
        validate_build_manifest(job)


def test_worker_manifest_validation_rejects_duplicate_or_noncanonical_json_keys():
    job = manifest_job()
    manifest = json.loads(job["build_manifest_json"])
    duplicate = canonical_json(manifest).replace(
        '"format":"unfold.build-manifest",',
        '"format":"unfold.build-manifest","format":"unfold.build-manifest",',
        1,
    )
    job["build_manifest_json"] = duplicate

    with pytest.raises(ValueError, match="canonical JSON"):
        validate_build_manifest(job)


@pytest.mark.parametrize("version", [True, 8.0, "8", 0])
def test_worker_manifest_validation_rejects_coerced_project_versions(version):
    job = dict(manifest_job(), project_version=version)

    with pytest.raises(ValueError, match="cannot be reconstructed"):
        validate_build_manifest(job)


def test_worker_manifest_validation_rejects_source_changes_after_queue():
    job = manifest_job()
    changed = dict(job)
    changed["source_json"] = source_json(rust_snapshot("pub fn answer() -> u8 { 99 }\\n"))

    with pytest.raises(ValueError, match="does not match"):
        validate_build_manifest(changed)


def test_worker_manifest_validation_rejects_digest_or_runner_field_tampering():
    job = manifest_job()
    changed_digest = dict(job, build_manifest_sha256="0" * 64)
    with pytest.raises(ValueError, match="digest"):
        validate_build_manifest(changed_digest)

    changed_profile = dict(job, runner_profile="default")
    with pytest.raises(ValueError, match="profile"):
        validate_build_manifest(changed_profile)

    changed_image = dict(job, runner_image_reference="different-runner:1")
    with pytest.raises(ValueError, match="runner image reference"):
        validate_build_manifest(changed_image)


def test_worker_manifest_validation_accepts_only_fully_legacy_empty_metadata():
    job = manifest_job()
    legacy = dict(
        job,
        build_manifest_json="{}",
        build_manifest_sha256=None,
        runner_profile=None,
        runner_image_reference=None,
    )
    assert validate_build_manifest(legacy) is None

    partial_legacy = dict(legacy, runner_profile="rust")
    with pytest.raises(ValueError, match="incomplete"):
        validate_build_manifest(partial_legacy)


def test_worker_manifest_validation_rejects_schema_invalid_source_without_escaping_worker_path():
    job = manifest_job()
    corrupted = dict(job, source_json="{}")

    with pytest.raises(ValueError, match="cannot be reconstructed"):
        validate_build_manifest(corrupted)
