import hashlib
import json
import zipfile
from io import BytesIO

import pytest

from app import build_jobs, storage
from app.build_bundle import MAX_EVIDENCE_BYTES, MAX_LOG_BYTES, build_build_result_bundle


def project_fixture():
    return {
        "name": "Bundle fixture",
        "summary": "A small source project for build result export tests.",
        "stack": "Python CLI tool",
        "version_number": 3,
        "files": [
            {"path": "app.py", "content": "def answer():\n    return 42\n"},
            {"path": "tests/test_app.py", "content": "def test_answer():\n    assert 42 == 42\n"},
            {"path": "README.md", "content": "# Bundle fixture\n"},
        ],
    }


def create_finished_job(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "build-result.sqlite3")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    job = build_jobs.create_job(
        owner_id="alice",
        project_id="project-bundle",
        project=project_fixture(),
    )
    with build_jobs._connect() as connection:
        connection.execute(
            """
            UPDATE build_jobs
            SET status = 'succeeded', exit_code = 0, duration_ms = 1250,
                logs = ?, error_code = NULL, finished_at = ?,
                evidence_json = ?
            WHERE id = ? AND owner_id = ?
            """,
            (
                "Runner profile: default\nPASS: 2 checks completed.\n",
                "2026-12-09T12:00:00+00:00",
                json.dumps({
                    "schema_version": 1,
                    "source_snapshot_sha256": job["source_sha256"],
                    "execution_backend": "docker",
                    "runner_profile": "default",
                }),
                job["id"],
                "alice",
            ),
        )
    return build_jobs.get_job_bundle_record(job["id"], "alice")


def read_bundle(content):
    with zipfile.ZipFile(BytesIO(content)) as archive:
        return archive.namelist(), {
            name: archive.read(name) for name in archive.namelist()
        }


def test_build_result_bundle_is_deterministic_and_contains_exact_source(tmp_path, monkeypatch):
    job = create_finished_job(tmp_path, monkeypatch)

    first = build_build_result_bundle(job)
    second = build_build_result_bundle(job)

    assert first == second
    names, files = read_bundle(first)
    result = json.loads(files["UNFOLD_BUILD_RESULT.json"])
    evidence = json.loads(files["build-evidence.json"])
    build_manifest = json.loads(files["build-manifest.json"])

    assert result["format"] == "unfold.build-result"
    assert result["format_version"] == 1
    assert result["job"]["status"] == "succeeded"
    assert result["source"]["snapshot_sha256"] == job["source_sha256"]
    assert result["artifacts"]["compiled_outputs_included"] is False
    assert build_manifest["format"] == "unfold.build-manifest"
    assert evidence["schema_version"] == 1
    assert files["source/app.py"] == b"def answer():\n    return 42\n"
    assert files["build.log"] == b"Runner profile: default\nPASS: 2 checks completed.\n"
    assert "SHA256SUMS.txt" in names



def test_build_result_bundle_bounds_logs_by_utf8_bytes_and_preserves_valid_text(tmp_path, monkeypatch):
    job = create_finished_job(tmp_path, monkeypatch)
    job["logs"] = "start-" + ("é" * (MAX_LOG_BYTES + 100))

    _, files = read_bundle(build_build_result_bundle(job))
    log_bytes = files["build.log"]

    assert len(log_bytes) <= MAX_LOG_BYTES
    decoded = log_bytes.decode("utf-8")
    assert decoded.endswith("é" * 50)
    assert "start-" not in decoded


def test_build_result_bundle_rejects_oversized_execution_evidence(tmp_path, monkeypatch):
    job = create_finished_job(tmp_path, monkeypatch)
    job["build_evidence"] = {"oversized": "x" * MAX_EVIDENCE_BYTES}

    with pytest.raises(ValueError, match="evidence exceeds the result bundle size limit"):
        build_build_result_bundle(job)

def test_build_result_bundle_checksums_cover_every_entry_except_checksum_file(tmp_path, monkeypatch):
    job = create_finished_job(tmp_path, monkeypatch)

    names, files = read_bundle(build_build_result_bundle(job))
    checksum_lines = files["SHA256SUMS.txt"].decode("utf-8").splitlines()
    expected = {
        name: hashlib.sha256(payload).hexdigest()
        for name, payload in files.items()
        if name != "SHA256SUMS.txt"
    }
    observed = {}
    for line in checksum_lines:
        digest, filename = line.split("  ", 1)
        observed[filename] = digest

    assert observed == expected
    assert set(names) == set(expected) | {"SHA256SUMS.txt"}


def test_build_result_bundle_is_owner_scoped_and_rejects_active_jobs(tmp_path, monkeypatch):
    job = create_finished_job(tmp_path, monkeypatch)

    assert build_jobs.get_job_bundle_record(job["id"], "bob") is None

    running = dict(job, status="running")
    with pytest.raises(ValueError, match="only after a job finishes"):
        build_build_result_bundle(running)


def test_build_result_bundle_supports_legacy_unmanifested_jobs(tmp_path, monkeypatch):
    job = create_finished_job(tmp_path, monkeypatch)
    legacy = dict(
        job,
        build_manifest={},
        build_manifest_json="{}",
        build_manifest_sha256=None,
        runner_profile=None,
        runner_image_reference=None,
    )

    _, files = read_bundle(build_build_result_bundle(legacy))
    result = json.loads(files["UNFOLD_BUILD_RESULT.json"])
    assert result["build_manifest"]["status"] == "legacy_unmanifested"
    assert json.loads(files["build-manifest.json"]) == {}


def test_build_result_bundle_download_api_returns_only_finished_owner_job(
    tmp_path, monkeypatch
):
    from fastapi.testclient import TestClient

    from app import auth, build_jobs, database
    from app.main import app

    job = create_finished_job(tmp_path, monkeypatch)
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.setattr(database, "is_postgres_configured", lambda: True)
    monkeypatch.setattr(
        build_jobs,
        "get_job_bundle_record",
        lambda job_id, owner_id: job if job_id == job["id"] and owner_id == "alice" else None,
    )

    previous_override = app.dependency_overrides.get(auth.current_owner_id)
    app.dependency_overrides[auth.current_owner_id] = lambda: "alice"
    try:
        client = TestClient(app)
        response = client.get(f"/api/build-jobs/{job['id']}/download")
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(BytesIO(response.content)) as archive:
            assert "UNFOLD_BUILD_RESULT.json" in archive.namelist()
            assert "source/app.py" in archive.namelist()

        missing = client.get("/api/build-jobs/not-owned/download")
        assert missing.status_code == 404
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(auth.current_owner_id, None)
        else:
            app.dependency_overrides[auth.current_owner_id] = previous_override



def test_build_result_bundle_rejects_tampered_queue_manifest(tmp_path, monkeypatch):
    job = create_finished_job(tmp_path, monkeypatch)
    job["build_manifest_json"] = '{"format":"tampered"}'

    with pytest.raises(ValueError, match="manifest failed integrity validation"):
        build_build_result_bundle(job)


def test_build_result_bundle_rejects_tampered_manifest_digest(tmp_path, monkeypatch):
    job = create_finished_job(tmp_path, monkeypatch)
    job["build_manifest_sha256"] = "0" * 64

    with pytest.raises(ValueError, match="manifest failed integrity validation"):
        build_build_result_bundle(job)


def test_build_result_bundle_contains_verified_environment_lock(tmp_path, monkeypatch):
    from app.project_environment import canonical_json

    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "build-environment-result.sqlite3")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("UNFOLD_BUILD_RUNNER_RUST_IMAGE", raising=False)
    project = {
        "name": "Locked Rust project",
        "summary": "Portable environment bundle fixture.",
        "stack": "Rust",
        "version_number": 6,
        "files": [
            {
                "path": "Cargo.toml",
                "content": '[package]\nname = "locked-fixture"\nversion = "0.1.0"\nedition = "2021"\n',
            },
            {"path": "src/lib.rs", "content": "pub fn ready() -> bool { true }\n"},
            {
                "path": "unfold.project.toml",
                "content": (
                    'format = "unfold.project"\n'
                    'format_version = 1\n'
                    '[project]\n'
                    'name = "Locked Rust project"\n'
                    'stack = "Rust"\n'
                    '[environment]\n'
                    'runner_profile = "rust"\n'
                    'target = "linux-x86_64"\n'
                    'dependency_policy = "registered-profile"\n'
                ),
            },
        ],
    }
    queued = build_jobs.create_job(
        owner_id="alice",
        project_id="project-locked-environment",
        project=project,
    )
    with build_jobs._connect() as connection:
        connection.execute(
            """
            UPDATE build_jobs
            SET status = 'succeeded', exit_code = 0, duration_ms = 800,
                logs = 'PASS: Rust checks completed offline.', finished_at = ?
            WHERE id = ? AND owner_id = ?
            """,
            ("2026-12-10T00:00:00+00:00", queued["id"], "alice"),
        )
    record = build_jobs.get_job_bundle_record(queued["id"], "alice")
    names, files = read_bundle(build_build_result_bundle(record))
    result = json.loads(files["UNFOLD_BUILD_RESULT.json"])
    lock = json.loads(files["unfold.environment.lock.json"])

    assert "unfold.environment.lock.json" in names
    assert result["environment"]["lock"]["path"] == "unfold.environment.lock.json"
    assert result["environment"]["lock"]["sha256"] == hashlib.sha256(
        canonical_json(lock).encode("utf-8")
    ).hexdigest()
    checksum_entries = files["SHA256SUMS.txt"].decode("utf-8")
    assert "unfold.environment.lock.json" in checksum_entries


def test_result_bundle_log_tail_never_splits_utf8_codepoints(tmp_path, monkeypatch):
    job = create_finished_job(tmp_path, monkeypatch)
    from app.build_bundle import MAX_LOG_BYTES

    # Make the exact byte-tail boundary land on the second byte of a
    # three-byte UTF-8 character.
    job["logs"] = "x€" + ("y" * (MAX_LOG_BYTES - 2))

    _, files = read_bundle(build_build_result_bundle(job))
    tail = files["build.log"]

    assert len(tail) <= MAX_LOG_BYTES
    assert tail.decode("utf-8") == "y" * (MAX_LOG_BYTES - 2)



def test_build_result_bundle_includes_nested_verified_compiled_artifacts(tmp_path, monkeypatch):
    from app.build_artifacts import package_artifacts

    job = create_finished_job(tmp_path, monkeypatch)
    output = tmp_path / "compiled-output"
    (output / "bin").mkdir(parents=True)
    (output / "bin" / "fixture").write_bytes(b"compiled fixture")
    packed = package_artifacts(output)
    assert packed is not None

    job.update({
        "artifact_archive": packed["archive"],
        "artifact_sha256": packed["sha256"],
        "artifact_file_count": packed["file_count"],
        "artifact_size_bytes": packed["size_bytes"],
        "artifact_expanded_size_bytes": packed["total_bytes"],
    })

    names, files = read_bundle(build_build_result_bundle(job))
    result = json.loads(files["UNFOLD_BUILD_RESULT.json"])
    nested = files["artifacts/build-artifacts.zip"]
    assert result["artifacts"]["compiled_outputs_included"] is True
    assert result["artifacts"]["archive_path"] == "artifacts/build-artifacts.zip"
    assert result["artifacts"]["archive_sha256"] == packed["sha256"]
    assert "artifacts/build-artifacts.zip" in names
    assert hashlib.sha256(nested).hexdigest() == packed["sha256"]
    observed = {
        filename: digest
        for digest, filename in (
            line.split("  ", 1)
            for line in files["SHA256SUMS.txt"].decode("utf-8").splitlines()
        )
    }
    assert observed["artifacts/build-artifacts.zip"] == packed["sha256"]


def test_build_result_bundle_rejects_artifact_size_metadata_mismatch(tmp_path, monkeypatch):
    from app.build_artifacts import package_artifacts

    job = create_finished_job(tmp_path, monkeypatch)
    output = tmp_path / "compiled-output"
    output.mkdir()
    (output / "program").write_bytes(b"binary")
    packed = package_artifacts(output)
    assert packed is not None
    job["artifact_archive"] = packed["archive"]
    job["artifact_sha256"] = packed["sha256"]
    job["artifact_file_count"] = packed["file_count"]
    job["artifact_size_bytes"] = packed["size_bytes"]
    job["artifact_expanded_size_bytes"] = packed["total_bytes"] + 1

    with pytest.raises(ValueError, match="size metadata"):
        build_build_result_bundle(job)


def test_build_result_bundle_rejects_artifact_metadata_without_archive(tmp_path, monkeypatch):
    job = create_finished_job(tmp_path, monkeypatch)
    job["artifact_sha256"] = "a" * 64
    job["artifact_file_count"] = 1

    with pytest.raises(ValueError, match="metadata exists without"):
        build_build_result_bundle(job)



def test_build_result_bundle_requires_persisted_artifact_digest(tmp_path, monkeypatch):
    from app.build_artifacts import package_artifacts

    job = create_finished_job(tmp_path, monkeypatch)
    output = tmp_path / "compiled-output"
    output.mkdir()
    (output / "program").write_bytes(b"binary")
    packed = package_artifacts(output)
    assert packed is not None
    job.update({
        "artifact_archive": packed["archive"],
        "artifact_sha256": None,
        "artifact_file_count": packed["file_count"],
        "artifact_size_bytes": packed["size_bytes"],
        "artifact_expanded_size_bytes": packed["total_bytes"],
    })

    with pytest.raises(ValueError, match="digest is missing"):
        build_build_result_bundle(job)
