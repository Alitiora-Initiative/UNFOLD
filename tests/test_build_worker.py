import json

import pytest

from app.build_worker import _stage_snapshot


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_worker_refuses_unsupported_hosts_before_database_access(monkeypatch, platform):
    from app import build_worker

    def unexpected_database_access():
        raise AssertionError("worker must reject the host before database startup")

    monkeypatch.setattr(build_worker.sys, "platform", platform)
    monkeypatch.setattr(
        build_worker.database,
        "validate_configuration",
        unexpected_database_access,
    )

    with pytest.raises(RuntimeError, match="dedicated Linux execution host"):
        build_worker.run_worker(once=True)


def snapshot():
    return {
        "name": "Fixture",
        "summary": "A build worker source fixture.",
        "stack": "Python",
        "files": [
            {"path": "app/main.py", "content": "def answer():\n    return 42\n"},
            {"path": "README.md", "content": "# Fixture\n"},
        ],
    }


def test_stage_snapshot_writes_only_validated_relative_files(tmp_path):
    target = tmp_path / "workspace"
    target.mkdir()

    _stage_snapshot(json.dumps(snapshot()), target)

    assert (target / "app" / "main.py").read_text() == "def answer():\n    return 42\n"
    assert (target / "README.md").read_text() == "# Fixture\n"


def test_stage_snapshot_rejects_path_traversal(tmp_path):
    target = tmp_path / "workspace"
    target.mkdir()
    invalid = snapshot()
    invalid["files"][0]["path"] = "../escape.py"

    with pytest.raises(ValueError):
        _stage_snapshot(json.dumps(invalid), target)

    assert not (tmp_path / "escape.py").exists()


def test_stage_snapshot_rejects_existing_path_collisions(tmp_path):
    target = tmp_path / "workspace"
    target.mkdir()
    (target / "README.md").write_text("pre-existing")

    with pytest.raises(ValueError):
        _stage_snapshot(json.dumps(snapshot()), target)



def test_docker_image_id_requires_a_valid_local_content_id(monkeypatch):
    from types import SimpleNamespace
    from app import build_worker

    captured = {}

    def fake_run(arguments, **kwargs):
        captured["arguments"] = arguments
        captured["kwargs"] = kwargs
        return SimpleNamespace(
            returncode=0,
            stdout="sha256:" + ("a" * 64) + "\n",
            stderr="",
        )

    monkeypatch.setattr(build_worker.subprocess, "run", fake_run)
    result = build_worker._docker_image_id("/usr/bin/docker", "unfold-build-runner:1")
    assert result == "sha256:" + ("a" * 64)
    assert captured["arguments"] == [
        "/usr/bin/docker", "image", "inspect", "--format", "{{.Id}}",
        "unfold-build-runner:1",
    ]
    assert captured["kwargs"]["timeout"] == 10
    assert captured["kwargs"]["check"] is False


def test_docker_image_id_rejects_missing_or_malformed_image_metadata(monkeypatch):
    from types import SimpleNamespace
    from app import build_worker

    monkeypatch.setattr(
        build_worker.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=1, stdout="", stderr="not found"),
    )
    assert build_worker._docker_image_id("docker", "missing:tag") is None

    monkeypatch.setattr(
        build_worker.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="latest\n", stderr=""),
    )
    assert build_worker._docker_image_id("docker", "mutable:tag") is None


def test_build_evidence_binds_profile_to_exact_source_snapshot():
    import hashlib
    from app.build_worker import _build_evidence

    source = json.dumps(snapshot(), separators=(",", ":"), sort_keys=True)
    job = {
        "id": "job-1",
        "source_json": source,
        "project_version": 7,
        "started_at": "2026-12-09T00:00:00+00:00",
        "attempts": 2,
    }
    evidence = _build_evidence(
        job,
        backend="docker",
        profile="default",
        runner_image="unfold-build-runner:1",
        runner_image_id="sha256:" + ("b" * 64),
        network_access=False,
    )
    assert evidence["schema_version"] == 1
    assert evidence["source_snapshot_sha256"] == hashlib.sha256(source.encode()).hexdigest()
    assert evidence["runner_profile"] == "default"
    assert evidence["execution_backend"] == "docker"
    assert evidence["network_access"] is False
    assert evidence["worker_attempt"] == 2



def test_native_daemon_cancellation_is_preserved_in_worker_result():
    from app.build_worker import _core_execution_outcome

    no_worker_cancellation = {
        "cancelled": False,
        "lease_lost": False,
        "database_unavailable": False,
        "timed_out": False,
    }
    assert _core_execution_outcome(
        {"exit_code": 125, "cancelled": True},
        no_worker_cancellation,
        output_limit_hit=False,
        error_code=None,
        exit_code=125,
    ) == ("cancelled", "cancelled", False, True)

    assert _core_execution_outcome(
        {"exit_code": 0},
        no_worker_cancellation,
        output_limit_hit=False,
        error_code=None,
        exit_code=0,
    ) == ("succeeded", None, False, False)

    assert _core_execution_outcome(
        {"exit_code": 125},
        {**no_worker_cancellation, "lease_lost": True},
        output_limit_hit=False,
        error_code="worker_lease_lost",
        exit_code=125,
    ) == ("cancelled", "worker_lease_lost", False, True)


def test_worker_deadline_wins_over_daemon_acknowledgement_of_cancellation():
    from app.build_worker import _core_execution_outcome

    status = _core_execution_outcome(
        {"exit_code": 125, "cancelled": True},
        {"timed_out": True},
        output_limit_hit=False,
        error_code=None,
        exit_code=125,
    )

    assert status == ("timed_out", "time_limit", True, True)


def test_worker_uses_verified_queue_time_manifest_runner_reference(monkeypatch):
    import hashlib
    from app.build_manifest import canonical_json, create_build_manifest
    from app.build_worker import _resolve_job_runner

    monkeypatch.delenv("UNFOLD_BUILD_RUNNER_IMAGE", raising=False)
    source = json.dumps(snapshot(), ensure_ascii=False, separators=(",", ":"))
    manifest, digest = create_build_manifest(
        project_id="project-worker-manifest",
        project_version=3,
        source_json=source,
    )
    job = {
        "id": "manifest-job",
        "project_id": "project-worker-manifest",
        "project_version": 3,
        "source_json": source,
        "build_manifest_json": canonical_json(manifest),
        "build_manifest_sha256": digest,
        "runner_profile": manifest["runner"]["profile"],
        "runner_image_reference": manifest["runner"]["image_reference"],
    }

    profile, image_reference, validated, status = _resolve_job_runner(job)

    assert profile == "default"
    assert image_reference == "unfold-build-runner:1"
    assert validated == manifest
    assert status == "verified"
    assert digest == hashlib.sha256(canonical_json(manifest).encode("utf-8")).hexdigest()


def test_worker_fails_closed_when_runner_configuration_changes_after_queue(monkeypatch):
    from app.build_manifest import canonical_json, create_build_manifest
    from app.build_worker import _resolve_job_runner

    monkeypatch.delenv("UNFOLD_BUILD_RUNNER_IMAGE", raising=False)
    source = json.dumps(snapshot(), ensure_ascii=False, separators=(",", ":"))
    manifest, digest = create_build_manifest(
        project_id="project-worker-mismatch",
        project_version=3,
        source_json=source,
    )
    job = {
        "project_id": "project-worker-mismatch",
        "project_version": 3,
        "source_json": source,
        "build_manifest_json": canonical_json(manifest),
        "build_manifest_sha256": digest,
        "runner_profile": "default",
        "runner_image_reference": "unfold-build-runner:1",
    }
    monkeypatch.setenv("UNFOLD_BUILD_RUNNER_IMAGE", "unfold-build-runner:changed")

    with pytest.raises(ValueError, match="differs from the queue-time"):
        _resolve_job_runner(job)


def test_worker_marks_old_jobs_as_legacy_unmanifested(monkeypatch):
    from app.build_worker import _resolve_job_runner

    monkeypatch.delenv("UNFOLD_BUILD_RUNNER_IMAGE", raising=False)
    profile, image_reference, manifest, status = _resolve_job_runner(
        {"source_json": json.dumps(snapshot())}
    )
    assert profile == "default"
    assert image_reference == "unfold-build-runner:1"
    assert manifest is None
    assert status == "legacy_unmanifested"



def test_copy_runner_artifacts_uses_docker_cp_for_stopped_container(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from app import build_worker

    captured = {}

    def fake_run(arguments, **kwargs):
        captured["arguments"] = arguments
        captured["kwargs"] = kwargs
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(build_worker.subprocess, "run", fake_run)
    destination = tmp_path / "copied-artifacts"
    destination.mkdir()

    build_worker._copy_runner_artifacts(
        "/usr/bin/docker",
        "unfold-build-fixture",
        destination,
    )

    assert captured["arguments"] == [
        "/usr/bin/docker",
        "cp",
        "unfold-build-fixture:/artifacts/.",
        str(destination),
    ]
    assert captured["kwargs"]["timeout"] == 20
    assert captured["kwargs"]["check"] is False


def test_copy_runner_artifacts_fails_closed_when_docker_copy_fails(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from app import build_worker

    monkeypatch.setattr(
        build_worker.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=1, stdout="", stderr="container not found"
        ),
    )
    destination = tmp_path / "artifacts"
    destination.mkdir()

    with pytest.raises(RuntimeError, match="container not found"):
        build_worker._copy_runner_artifacts(
            "docker",
            "unfold-build-missing",
            destination,
        )



def test_worker_artifact_tmpfs_is_capped_and_never_executable():
    from app.build_worker import ARTIFACT_TMPFS_SPEC

    assert ARTIFACT_TMPFS_SPEC.startswith("/artifacts:rw,")
    assert "noexec" in ARTIFACT_TMPFS_SPEC
    assert "nosuid" in ARTIFACT_TMPFS_SPEC
    assert "nodev" in ARTIFACT_TMPFS_SPEC
    assert "size=40m" in ARTIFACT_TMPFS_SPEC
    assert "uid=65534" in ARTIFACT_TMPFS_SPEC
    assert "mode=0733" in ARTIFACT_TMPFS_SPEC
