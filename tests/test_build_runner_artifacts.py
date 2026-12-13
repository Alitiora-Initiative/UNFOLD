from pathlib import Path

import pytest

from scripts import build_runner


def test_runner_publishes_only_selected_regular_artifact_files(tmp_path, monkeypatch):
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    build = tmp_path / "build"
    build.mkdir()
    executable = build / "program"
    executable.write_bytes(b"\x7fELF" + b"payload")
    executable.chmod(0o755)
    source = build / "main.c"
    source.write_text("int main(void) { return 0; }\n", encoding="utf-8")
    text = build / "README.md"
    text.write_text("documentation", encoding="utf-8")
    monkeypatch.setenv("UNFOLD_ARTIFACT_DIR", str(artifacts))

    count = build_runner._publish_compiled_files(build, "native")

    assert count == 1
    assert (artifacts / "native" / "program").read_bytes() == executable.read_bytes()
    assert not (artifacts / "native" / "main.c").exists()
    assert not (artifacts / "native" / "README.md").exists()


def test_runner_artifact_publisher_rejects_unsafe_relative_paths(tmp_path, monkeypatch):
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    source = tmp_path / "program"
    source.write_bytes(b"binary")
    monkeypatch.setenv("UNFOLD_ARTIFACT_DIR", str(artifacts))

    with pytest.raises(ValueError, match="unsafe relative"):
        build_runner._publish_artifact(source, "../outside")


def test_runner_artifact_publisher_requires_real_mount_and_regular_source(tmp_path, monkeypatch):
    source = tmp_path / "program"
    source.write_bytes(b"binary")
    artifacts = tmp_path / "artifacts"
    artifacts.write_text("not a directory", encoding="utf-8")
    monkeypatch.setenv("UNFOLD_ARTIFACT_DIR", str(artifacts))

    with pytest.raises(ValueError, match="real directory"):
        build_runner._publish_artifact(source, "program")

    real_root = tmp_path / "real-artifacts"
    real_root.mkdir()
    monkeypatch.setenv("UNFOLD_ARTIFACT_DIR", str(real_root))
    linked = tmp_path / "linked-program"
    linked.symlink_to(source)
    with pytest.raises(ValueError, match="non-regular"):
        build_runner._publish_artifact(linked, "program")


def test_runner_artifact_publisher_does_not_overwrite_existing_outputs(tmp_path, monkeypatch):
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    source = tmp_path / "program"
    source.write_bytes(b"binary")
    existing = artifacts / "native"
    existing.mkdir()
    (existing / "program").write_bytes(b"existing")
    monkeypatch.setenv("UNFOLD_ARTIFACT_DIR", str(artifacts))

    with pytest.raises(FileExistsError):
        build_runner._publish_artifact(source, "native/program")


def test_rust_artifact_export_is_limited_to_root_level_targets(tmp_path, monkeypatch):
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    target = tmp_path / "target"
    (target / "deps").mkdir(parents=True)
    root_binary = target / "sample"
    root_binary.write_bytes(b"\x7fELF" + b"binary")
    root_binary.chmod(0o755)
    dependency = target / "deps" / "dependency"
    dependency.write_bytes(b"\x7fELF" + b"dependency")
    dependency.chmod(0o755)
    monkeypatch.setenv("UNFOLD_ARTIFACT_DIR", str(artifacts))

    count = build_runner._publish_compiled_files(target, "rust", recursive=False)

    assert count == 1
    assert (artifacts / "rust" / "sample").is_file()
    assert not (artifacts / "rust" / "deps" / "dependency").exists()



def test_runner_does_not_export_executable_shell_scripts_as_binaries(tmp_path, monkeypatch):
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    build = tmp_path / "build"
    build.mkdir()
    script = build / "post-build.sh"
    script.write_text("#!/bin/sh\necho done\n", encoding="utf-8")
    script.chmod(0o755)
    binary = build / "program"
    binary.write_bytes(b"\x7fELF" + b"compiled")
    binary.chmod(0o755)
    monkeypatch.setenv("UNFOLD_ARTIFACT_DIR", str(artifacts))

    count = build_runner._publish_compiled_files(build, "native")

    assert count == 1
    assert (artifacts / "native" / "program").read_bytes() == binary.read_bytes()
    assert not (artifacts / "native" / "post-build.sh").exists()



def test_runner_excludes_cmake_compiler_probe_binaries(tmp_path, monkeypatch):
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    build = tmp_path / "build"
    probe = build / "CMakeFiles" / "3.28.0" / "CompilerIdC"
    probe.mkdir(parents=True)
    (probe / "a.out").write_bytes(bytes((0x7F,)) + b"ELFcompiler-probe")
    (probe / "a.out").chmod(0o755)
    target = build / "app"
    target.mkdir()
    (target / "real-program").write_bytes(bytes((0x7F,)) + b"ELFapp")
    (target / "real-program").chmod(0o755)
    monkeypatch.setenv("UNFOLD_ARTIFACT_DIR", str(artifacts))

    count = build_runner._publish_compiled_files(build, "native")

    assert count == 1
    assert (artifacts / "native" / "app" / "real-program").is_file()
    assert not (artifacts / "native" / "CMakeFiles" / "3.28.0" / "CompilerIdC" / "a.out").exists()
