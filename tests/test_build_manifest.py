import hashlib
import json

import pytest
from pydantic import ValidationError

from app.build_manifest import (
    BUILD_MANIFEST_FORMAT,
    BUILD_MANIFEST_VERSION,
    canonical_json,
    create_build_manifest,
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
