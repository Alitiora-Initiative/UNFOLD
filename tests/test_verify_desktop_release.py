import json

import pytest

from scripts import desktop_release_manifest as release_manifest
from scripts import verify_desktop_release as verifier


def make_release(directory, monkeypatch):
    (directory / "deb").mkdir(parents=True)
    (directory / "appimage").mkdir()
    (directory / "deb" / "unfold_0.8.0_amd64.deb").write_bytes(b"sample-deb-package")
    (directory / "appimage" / "UNFOLD.AppImage").write_bytes(b"sample-appimage-package")
    monkeypatch.setattr(release_manifest, "_git_commit", lambda: "a" * 40)
    monkeypatch.setattr(release_manifest, "_tauri_version", lambda: "0.8.0")
    manifest_bytes, checksum_bytes = release_manifest.build_release_metadata(directory)
    (directory / release_manifest.MANIFEST_NAME).write_bytes(manifest_bytes)
    (directory / release_manifest.CHECKSUMS_NAME).write_bytes(checksum_bytes)
    return json.loads(manifest_bytes)


def test_release_verifier_accepts_complete_unsigned_bundle(tmp_path, monkeypatch):
    manifest = make_release(tmp_path, monkeypatch)

    validated = verifier.verify_release_bundle(tmp_path)

    assert validated == manifest
    assert validated["product"] == "UNFOLD"
    assert validated["integrity"]["signed"] is False


def test_release_verifier_rejects_float_format_version(tmp_path, monkeypatch):
    make_release(tmp_path, monkeypatch)
    manifest_path = tmp_path / verifier.MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["format_version"] = 1.0
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(verifier.ReleaseVerificationError, match="version"):
        verifier.verify_release_bundle(tmp_path)


def test_release_verifier_rejects_oversized_manifest_metadata(tmp_path, monkeypatch):
    make_release(tmp_path, monkeypatch)
    (tmp_path / verifier.MANIFEST_NAME).write_bytes(
        b" " * (verifier.MAX_MANIFEST_BYTES + 1)
    )

    with pytest.raises(verifier.ReleaseVerificationError, match="size limit"):
        verifier.verify_release_bundle(tmp_path)


def test_release_verifier_rejects_oversized_checksum_metadata(tmp_path, monkeypatch):
    make_release(tmp_path, monkeypatch)
    (tmp_path / verifier.CHECKSUMS_NAME).write_bytes(
        b"0" * (verifier.MAX_CHECKSUMS_BYTES + 1)
    )

    with pytest.raises(verifier.ReleaseVerificationError, match="size limit"):
        verifier.verify_release_bundle(tmp_path)


def test_release_verifier_rejects_modified_installer_bytes(tmp_path, monkeypatch):
    make_release(tmp_path, monkeypatch)
    artifact = tmp_path / "deb" / "unfold_0.8.0_amd64.deb"
    artifact.write_bytes(b"tampered-installer")

    with pytest.raises(verifier.ReleaseVerificationError, match="SHA-256"):
        verifier.verify_release_bundle(tmp_path)


def test_release_verifier_rejects_unlisted_extra_artifacts(tmp_path, monkeypatch):
    make_release(tmp_path, monkeypatch)
    (tmp_path / "unlisted.txt").write_text("unexpected", encoding="utf-8")

    with pytest.raises(verifier.ReleaseVerificationError, match="inventory"):
        verifier.verify_release_bundle(tmp_path)


def test_release_verifier_rejects_checksum_file_tampering(tmp_path, monkeypatch):
    make_release(tmp_path, monkeypatch)
    checksums = tmp_path / verifier.CHECKSUMS_NAME
    checksums.write_text("0" * 64 + "  deb/unfold_0.8.0_amd64.deb\n", encoding="utf-8")

    with pytest.raises(verifier.ReleaseVerificationError, match="SHA256SUMS"):
        verifier.verify_release_bundle(tmp_path)


def test_release_verifier_rejects_manifest_path_traversal(tmp_path, monkeypatch):
    make_release(tmp_path, monkeypatch)
    manifest_path = tmp_path / verifier.MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["artifacts"][0]["path"] = "../outside.deb"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(verifier.ReleaseVerificationError, match="traversal"):
        verifier.verify_release_bundle(tmp_path)


def test_release_verifier_rejects_signed_flag_without_actual_signature(tmp_path, monkeypatch):
    make_release(tmp_path, monkeypatch)
    manifest_path = tmp_path / verifier.MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["integrity"]["signed"] = True
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(verifier.ReleaseVerificationError, match="unsigned"):
        verifier.verify_release_bundle(tmp_path)


def test_release_verifier_rejects_symbolic_link_artifacts(tmp_path, monkeypatch):
    make_release(tmp_path, monkeypatch)
    outside = tmp_path.parent / "outside-installer"
    outside.write_bytes(b"outside")
    linked = tmp_path / "linked-installer"
    try:
        linked.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable on this host.")

    with pytest.raises(verifier.ReleaseVerificationError, match="inventory|symbolic link"):
        verifier.verify_release_bundle(tmp_path)


@pytest.mark.parametrize("bad_path", ["nested/bad:name.deb", "nested/trailing./app.exe", "nested/CON.txt"])
def test_release_verifier_rejects_nonportable_windows_artifact_paths(tmp_path, monkeypatch, bad_path):
    make_release(tmp_path, monkeypatch)
    manifest_path = tmp_path / verifier.MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["artifacts"][0]["path"] = bad_path
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(verifier.ReleaseVerificationError, match="portable to Windows"):
        verifier.verify_release_bundle(tmp_path)


def test_release_verifier_rejects_case_colliding_artifact_paths(tmp_path, monkeypatch):
    make_release(tmp_path, monkeypatch)
    manifest_path = tmp_path / verifier.MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    duplicate = dict(manifest["artifacts"][0])
    duplicate["path"] = duplicate["path"].upper()
    manifest["artifacts"].append(duplicate)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(verifier.ReleaseVerificationError, match="case-colliding"):
        verifier.verify_release_bundle(tmp_path)


def test_release_verifier_rejects_malformed_manifest_json(tmp_path, monkeypatch):
    make_release(tmp_path, monkeypatch)
    manifest_path = tmp_path / verifier.MANIFEST_NAME
    manifest_path.write_text('{"format":', encoding="utf-8")

    with pytest.raises(verifier.ReleaseVerificationError, match="valid JSON"):
        verifier.verify_release_bundle(tmp_path)


def test_release_verifier_rejects_duplicate_manifest_json_keys(tmp_path, monkeypatch):
    make_release(tmp_path, monkeypatch)
    manifest_path = tmp_path / verifier.MANIFEST_NAME
    manifest_path.write_text(
        '{"format":"unfold.desktop-release","format":"attacker-controlled"}',
        encoding="utf-8",
    )

    with pytest.raises(verifier.ReleaseVerificationError, match="duplicate object key"):
        verifier.verify_release_bundle(tmp_path)


def test_release_verifier_rejects_nonstandard_json_numbers(tmp_path, monkeypatch):
    make_release(tmp_path, monkeypatch)
    manifest_path = tmp_path / verifier.MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["version"] = "0.8.0"
    # Inject a non-standard JSON constant into the build object.
    manifest_text = json.dumps(manifest).replace('"python_version":', '"invalid":NaN,"python_version":', 1)
    manifest_path.write_text(manifest_text, encoding="utf-8")

    with pytest.raises(verifier.ReleaseVerificationError, match="numeric constant"):
        verifier.verify_release_bundle(tmp_path)
