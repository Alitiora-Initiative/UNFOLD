import hashlib
import io
import zipfile
from pathlib import Path

import pytest

from app.build_artifacts import (
    ARTIFACT_CHECKSUMS,
    ARTIFACT_MANIFEST,
    MAX_ARTIFACT_ARCHIVE_BYTES,
    package_artifacts,
    validate_artifact_archive,
)


def test_package_artifacts_is_deterministic_and_contains_per_file_hashes(tmp_path):
    root = tmp_path / "artifacts"
    (root / "bin").mkdir(parents=True)
    (root / "bin" / "hello").write_bytes(b"compiled-binary")
    (root / "metadata.json").write_text('{"verified":true}\n', encoding="utf-8")

    first = package_artifacts(root)
    second = package_artifacts(root)

    assert first is not None
    assert first["archive"] == second["archive"]
    assert first["sha256"] == hashlib.sha256(first["archive"]).hexdigest()
    assert first["file_count"] == 2
    verified = validate_artifact_archive(
        first["archive"],
        expected_sha256=first["sha256"],
        expected_file_count=2,
    )
    assert verified["total_bytes"] == len(b"compiled-binary") + len(b'{"verified":true}\n')
    with zipfile.ZipFile(io.BytesIO(first["archive"])) as archive:
        assert archive.read("bin/hello") == b"compiled-binary"
        assert archive.read("metadata.json") == b'{"verified":true}\n'
        assert ARTIFACT_MANIFEST in archive.namelist()
        assert ARTIFACT_CHECKSUMS in archive.namelist()


def test_empty_artifact_directory_produces_no_archive(tmp_path):
    root = tmp_path / "empty"
    root.mkdir()

    assert package_artifacts(root) is None


def test_artifact_packager_rejects_symlinks(tmp_path):
    root = tmp_path / "artifacts"
    root.mkdir()
    external = tmp_path / "secret.txt"
    external.write_text("must not be followed", encoding="utf-8")
    (root / "linked.txt").symlink_to(external)

    with pytest.raises(ValueError, match="symbolic link"):
        package_artifacts(root)


def test_artifact_packager_rejects_special_or_hard_linked_files(tmp_path):
    root = tmp_path / "artifacts"
    root.mkdir()
    source = root / "normal.bin"
    source.write_bytes(b"payload")
    alias = root / "alias.bin"
    alias.hardlink_to(source)

    with pytest.raises(ValueError, match="hard-linked"):
        package_artifacts(root)


def test_artifact_validation_rejects_modified_payload_even_if_zip_is_valid(tmp_path):
    root = tmp_path / "artifacts"
    root.mkdir()
    (root / "program").write_bytes(b"trusted")
    packaged = package_artifacts(root)
    assert packaged is not None

    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(packaged["archive"]), "r") as source:
        with zipfile.ZipFile(output, "w") as target:
            for item in source.infolist():
                payload = source.read(item.filename)
                if item.filename == "program":
                    payload = b"changed"
                target.writestr(item, payload)

    with pytest.raises(ValueError, match="manifest digest"):
        validate_artifact_archive(output.getvalue())


def test_artifact_validation_rejects_duplicate_names(tmp_path):
    root = tmp_path / "artifacts"
    root.mkdir()
    (root / "program").write_bytes(b"trusted")
    packaged = package_artifacts(root)
    assert packaged is not None

    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(packaged["archive"]), "r") as source:
        with zipfile.ZipFile(output, "w") as target:
            for item in source.infolist():
                target.writestr(item.filename, source.read(item.filename))
            target.writestr("program", b"duplicate")

    with pytest.raises(ValueError, match="duplicate paths"):
        validate_artifact_archive(output.getvalue())


def test_artifact_validation_checks_stored_digest_and_archive_size():
    with pytest.raises(ValueError, match="SHA-256"):
        validate_artifact_archive(b"not a zip", expected_sha256="0" * 64)
    with pytest.raises(ValueError, match="20 MiB"):
        validate_artifact_archive(b"x" * (MAX_ARTIFACT_ARCHIVE_BYTES + 1))



def test_artifact_validator_rejects_dot_only_and_absolute_paths():
    from app.build_artifacts import _safe_relative_path

    for unsafe in (".", "/", "../escape", "C:/escape", "a/../escape"):
        with pytest.raises(ValueError, match="safe relative|unsafe path"):
            _safe_relative_path(unsafe)



def test_artifact_validator_rejects_noncanonical_raw_path_spellings():
    from app.build_artifacts import _safe_relative_path

    for unsafe in (
        "nested//program",
        "nested/./program",
        "nested\\\\program",
        "line\\nbreak",
        "nul\\x00byte",
    ):
        with pytest.raises(ValueError, match="safe relative|unsafe path"):
            _safe_relative_path(unsafe)
