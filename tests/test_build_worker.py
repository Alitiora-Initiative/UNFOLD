import json

import pytest

from app.build_worker import _stage_snapshot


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
            stdout="sha256:" + ("a" * 64) + "\\n",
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
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="latest\\n", stderr=""),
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
