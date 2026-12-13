from scripts.production_preflight import (
    EXPECTED_BUILD_JOB_COLUMNS,
    _valid_docker_image_id,
)


def test_docker_image_id_validator_accepts_sha256_config_id():
    assert _valid_docker_image_id("sha256:" + ("a" * 64))


def test_docker_image_id_validator_rejects_mutable_tags_and_malformed_values():
    assert not _valid_docker_image_id("unfold-build-runner:latest")
    assert not _valid_docker_image_id("sha256:" + ("A" * 64))
    assert not _valid_docker_image_id("sha256:" + ("a" * 63))
    assert not _valid_docker_image_id("")


def test_preflight_requires_queue_time_manifest_and_execution_evidence_columns():
    assert {
        "source_json",
        "evidence_json",
        "build_manifest_json",
        "build_manifest_sha256",
        "runner_profile",
        "runner_image_reference",
    } <= set(EXPECTED_BUILD_JOB_COLUMNS)



def test_core_cgroup_root_defaults_and_rejects_relative_paths():
    import pytest
    from pathlib import Path
    from scripts.production_preflight import _core_cgroup_root

    assert _core_cgroup_root({}) == Path("/sys/fs/cgroup/unfold-core")
    with pytest.raises(ValueError, match="absolute"):
        _core_cgroup_root({"UNFOLD_CGROUP_ROOT": "relative/cgroup"})


def test_core_runner_rootfs_prefers_profile_specific_path(tmp_path):
    from scripts.production_preflight import _core_rootfs_path

    specific = tmp_path / "rust"
    fallback = tmp_path / "default"
    assert _core_rootfs_path(
        "rust",
        {
            "UNFOLD_SANDBOX_ROOTFS": str(fallback),
            "UNFOLD_SANDBOX_ROOTFS_RUST": str(specific),
        },
    ) == specific
    assert _core_rootfs_path(
        "go",
        {"UNFOLD_SANDBOX_ROOTFS": str(fallback)},
    ) == fallback


def test_core_runner_rootfs_requires_absolute_profile_path():
    import pytest
    from scripts.production_preflight import _core_rootfs_path

    with pytest.raises(ValueError, match="absolute"):
        _core_rootfs_path("default", {"UNFOLD_SANDBOX_ROOTFS_DEFAULT": "relative/rootfs"})


def test_core_daemon_preflight_checks_rootfs_cgroups_and_daemon_without_docker(tmp_path, monkeypatch):
    from scripts import production_preflight as preflight

    cgroup = tmp_path / "cgroup"
    cgroup.mkdir()
    (cgroup / "cgroup.controllers").write_text("cpu memory pids\n")
    (cgroup / "cgroup.subtree_control").write_text("cpu memory pids\n")
    (cgroup / "cgroup.kill").write_text("")
    monkeypatch.setattr(preflight.sys, "platform", "linux")
    monkeypatch.setenv("UNFOLD_CGROUP_ROOT", str(cgroup))
    rootfs = tmp_path / "runner-rootfs"
    for profile in ("default", "native", "go", "dotnet", "rust", "typescript", "solidity"):
        monkeypatch.setenv(f"UNFOLD_SANDBOX_ROOTFS_{profile.upper()}", str(rootfs))
    validated = []
    monkeypatch.setattr(
        preflight,
        "_validate_core_rootfs",
        lambda profile, path: validated.append((profile, path)),
    )
    daemon_pings = []
    monkeypatch.setattr(
        "app.build_worker._core_daemon_ping",
        lambda: daemon_pings.append(True),
    )
    monkeypatch.setattr(preflight.shutil, "which", lambda name: None)

    preflight._validate_core_daemon_host()

    assert [profile for profile, _ in validated] == [
        "default", "native", "go", "dotnet", "rust", "typescript", "solidity"
    ]
    assert len(daemon_pings) == 1


def test_core_daemon_preflight_fails_when_cgroup_controller_is_missing(tmp_path, monkeypatch):
    import pytest
    from scripts import production_preflight as preflight

    cgroup = tmp_path / "cgroup"
    cgroup.mkdir()
    (cgroup / "cgroup.controllers").write_text("cpu pids\n")
    (cgroup / "cgroup.subtree_control").write_text("cpu pids\n")
    (cgroup / "cgroup.kill").write_text("")
    monkeypatch.setattr(preflight.sys, "platform", "linux")
    monkeypatch.setenv("UNFOLD_CGROUP_ROOT", str(cgroup))

    with pytest.raises(RuntimeError, match="memory"):
        preflight._validate_core_daemon_host()


def test_core_daemon_worker_backend_does_not_require_docker(monkeypatch):
    from scripts import production_preflight as preflight

    checks = []
    monkeypatch.setenv("UNFOLD_BUILD_EXECUTION_BACKEND", "core-daemon")
    monkeypatch.setattr(preflight.shutil, "which", lambda name: None)
    monkeypatch.setattr(
        preflight,
        "_validate_core_daemon_host",
        lambda: checks.append("native"),
    )
    instance = preflight.Preflight("worker", apply_migrations=False, strict_warnings=False)
    instance.check_worker()

    assert checks == ["native"]
    assert instance.results[0][0] == "PASS"
    assert instance.results[0][1] == "Native Build & Verify worker"



def test_rootfs_executable_absolute_symlink_resolves_inside_chroot(tmp_path):
    import os
    from scripts.production_preflight import _resolve_rootfs_executable

    rootfs = tmp_path / "rootfs"
    interpreter = rootfs / "usr" / "bin" / "python3.12"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text("#!/bin/sh\\nexit 0\\n")
    interpreter.chmod(0o755)
    link = rootfs / "usr" / "local" / "bin" / "python"
    link.parent.mkdir(parents=True)
    link.symlink_to("/usr/bin/python3.12")

    resolved = _resolve_rootfs_executable(rootfs, "/usr/local/bin/python")

    assert resolved == interpreter
    assert os.path.commonpath((str(rootfs.resolve()), str(resolved))) == str(rootfs.resolve())


def test_rootfs_executable_rejects_symlink_escape(tmp_path):
    import pytest
    from scripts.production_preflight import _resolve_rootfs_executable

    rootfs = tmp_path / "rootfs"
    link = rootfs / "usr" / "local" / "bin" / "python"
    link.parent.mkdir(parents=True)
    link.symlink_to("../../../../outside/python")

    with pytest.raises(RuntimeError, match="outside its rootfs"):
        _resolve_rootfs_executable(rootfs, "/usr/local/bin/python")


def test_rootfs_executable_rejects_symlink_loop(tmp_path):
    import pytest
    from scripts.production_preflight import _resolve_rootfs_executable

    rootfs = tmp_path / "rootfs"
    first = rootfs / "usr" / "bin" / "python"
    second = rootfs / "usr" / "bin" / "python3"
    first.parent.mkdir(parents=True)
    first.symlink_to("python3")
    second.symlink_to("python")

    with pytest.raises(RuntimeError, match="symlink loop"):
        _resolve_rootfs_executable(rootfs, "/usr/bin/python")



def test_core_rootfs_validation_rejects_incomplete_rootfs(tmp_path):
    import pytest
    from scripts.production_preflight import _validate_core_rootfs

    rootfs = tmp_path / "incomplete"
    rootfs.mkdir()
    with pytest.raises(RuntimeError, match="workspace"):
        _validate_core_rootfs("default", rootfs)


def test_docker_preflight_reports_invalid_runner_image_configuration(monkeypatch):
    from types import SimpleNamespace
    from scripts import production_preflight as preflight

    monkeypatch.setenv("UNFOLD_BUILD_EXECUTION_BACKEND", "docker")
    monkeypatch.setenv("UNFOLD_BUILD_RUNNER_IMAGE", "invalid image tag")
    monkeypatch.setattr(preflight.shutil, "which", lambda name: "docker")
    monkeypatch.setattr(
        preflight.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(stdout="", returncode=0),
    )
    instance = preflight.Preflight("worker", apply_migrations=False, strict_warnings=False)

    instance.check_worker()

    assert instance.results[0][0] == "FAIL"
    assert instance.results[0][1] == "Worker Docker"
    assert "configured runner image name is invalid" in instance.results[0][2].lower()
