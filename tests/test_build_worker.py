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


def test_docker_command_has_a_fixed_offline_unprivileged_boundary(tmp_path):
    from app.build_worker import _docker_run_command

    command = _docker_run_command(
        "/usr/bin/docker", "unfold-build-test", tmp_path, "approved-runner:1", "rust"
    )
    assert "--pull=never" in command
    assert "--network=none" in command
    assert "--read-only" in command
    assert "--cap-drop=ALL" in command
    assert "--security-opt=no-new-privileges" in command
    assert "--user" in command
    assert command[command.index("--user") + 1] == "65534:65534"
    mount = command[command.index("--mount") + 1]
    assert mount.startswith("type=bind,source=")
    assert mount.endswith("target=/workspace,readonly")
    assert "--privileged" not in command
    assert not any("docker.sock" in value for value in command)
    assert not any("DATABASE_URL" in value or "HF_TOKEN" in value for value in command)
    assert not any("seccomp=unconfined" in value for value in command)


def test_docker_command_refuses_unregistered_runner_profiles(tmp_path):
    from app.build_worker import _docker_run_command

    with pytest.raises(ValueError, match="unregistered runner profile"):
        _docker_run_command(
            "/usr/bin/docker", "unfold-build-test", tmp_path, "approved-runner:1", "untrusted"
        )


def _valid_build_job_for_contract(source_paths=("main.py",)):
    import hashlib
    import json
    snapshot = {
        "name": "Queue contract",
        "summary": "Source snapshot for contract validation.",
        "stack": "Python",
        "files": [{"path": path, "content": "pass"} for path in source_paths],
    }
    serialized = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
    from app import capabilities
    profile = capabilities.detect_runner_profile(source_paths)
    return {
        "id": "job-1",
        "contract_version": 1,
        "source_json": serialized,
        "snapshot_digest": hashlib.sha256(serialized.encode("utf-8")).hexdigest(),
        "runner_profile": profile,
    }


def test_worker_rejects_tampered_snapshot_digest_before_docker(tmp_path):
    from app.build_worker import _verify_build_snapshot

    job = _valid_build_job_for_contract()
    job["snapshot_digest"] = "0" * 64
    with pytest.raises(ValueError, match="snapshot digest"):
        _verify_build_snapshot(job)


def test_worker_rejects_queue_runner_profile_drift(tmp_path):
    from app.build_worker import _verify_build_snapshot

    job = _valid_build_job_for_contract(("Cargo.toml", "src/lib.rs"))
    job["runner_profile"] = "solidity"
    with pytest.raises(ValueError, match="runner profile"):
        _verify_build_snapshot(job)


def test_worker_rejects_unsupported_build_contract_version():
    from app.build_worker import _verify_build_snapshot

    job = _valid_build_job_for_contract()
    job["contract_version"] = 2
    with pytest.raises(ValueError, match="contract version"):
        _verify_build_snapshot(job)
