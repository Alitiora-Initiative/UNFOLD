import hashlib
import json
from pathlib import Path

import pytest

from scripts import desktop_release_manifest as release_manifest


def test_desktop_release_manifest_and_checksums_are_deterministic(tmp_path, monkeypatch):
    bundle = tmp_path / "bundle"
    (bundle / "deb").mkdir(parents=True)
    (bundle / "appimage").mkdir()
    (bundle / "deb" / "unfold_0.8.0_amd64.deb").write_bytes(b"deb-package-fixture")
    (bundle / "appimage" / "UNFOLD.AppImage").write_bytes(b"appimage-package-fixture")
    monkeypatch.setattr(release_manifest, "_git_commit", lambda: "a" * 40)
    monkeypatch.setattr(release_manifest, "_tauri_version", lambda: "0.8.0")

    manifest_bytes, checksum_bytes = release_manifest.build_release_metadata(bundle)
    repeat_manifest, repeat_checksums = release_manifest.build_release_metadata(bundle)

    assert manifest_bytes == repeat_manifest
    assert checksum_bytes == repeat_checksums
    manifest = json.loads(manifest_bytes)
    assert manifest["format"] == "unfold.desktop-release"
    assert manifest["version"] == "0.8.0"
    assert manifest["source"]["git_commit"] == "a" * 40
    assert manifest["integrity"]["signed"] is False
    observed = {}
    for line in checksum_bytes.decode("utf-8").splitlines():
        digest, name = line.split("  ", 1)
        observed[name] = digest
    expected = {
        "deb/unfold_0.8.0_amd64.deb": hashlib.sha256(b"deb-package-fixture").hexdigest(),
        "appimage/UNFOLD.AppImage": hashlib.sha256(b"appimage-package-fixture").hexdigest(),
        release_manifest.MANIFEST_NAME: hashlib.sha256(manifest_bytes).hexdigest(),
    }
    assert observed == expected


def test_desktop_release_tag_must_match_installer_version(tmp_path, monkeypatch):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "installer.msi").write_bytes(b"installer")
    monkeypatch.setattr(release_manifest, "_git_commit", lambda: "a" * 40)
    monkeypatch.setattr(release_manifest, "_tauri_version", lambda: "0.8.0")
    monkeypatch.setenv("GITHUB_REF_NAME", "desktop-v0.8.1")

    with pytest.raises(RuntimeError, match="does not match Tauri version"):
        release_manifest.build_release_metadata(bundle)


def test_desktop_release_manifest_records_matching_tag(tmp_path, monkeypatch):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "installer.msi").write_bytes(b"installer")
    monkeypatch.setattr(release_manifest, "_git_commit", lambda: "a" * 40)
    monkeypatch.setattr(release_manifest, "_tauri_version", lambda: "0.8.0")
    monkeypatch.setenv("GITHUB_REF_NAME", "desktop-v0.8.0")

    manifest_bytes, _ = release_manifest.build_release_metadata(bundle)

    assert json.loads(manifest_bytes)["source"]["git_ref"] == "desktop-v0.8.0"


def test_desktop_release_manifest_rejects_empty_bundle_directory(tmp_path):
    with pytest.raises(ValueError, match="no installer artifacts"):
        release_manifest.build_release_metadata(tmp_path)


def test_desktop_release_manifest_rejects_symlinked_artifact(tmp_path, monkeypatch):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    external = tmp_path / "external-installer"
    external.write_bytes(b"outside")
    try:
        (bundle / "installer-link").symlink_to(external)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable on this host.")
    monkeypatch.setattr(release_manifest, "_git_commit", lambda: "a" * 40)
    monkeypatch.setattr(release_manifest, "_tauri_version", lambda: "0.8.0")

    with pytest.raises(ValueError, match="Symbolic links"):
        release_manifest.build_release_metadata(bundle)


def test_desktop_release_manifest_rejects_metadata_symlink(tmp_path, monkeypatch):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "installer.msi").write_bytes(b"installer")
    external = tmp_path / "outside.json"
    external.write_text("do not overwrite", encoding="utf-8")
    try:
        (bundle / release_manifest.MANIFEST_NAME).symlink_to(external)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable on this host.")
    monkeypatch.setattr(release_manifest, "_git_commit", lambda: "a" * 40)
    monkeypatch.setattr(release_manifest, "_tauri_version", lambda: "0.8.0")

    with pytest.raises(ValueError, match="metadata path must not be a symlink"):
        release_manifest.build_release_metadata(bundle)
    assert external.read_text(encoding="utf-8") == "do not overwrite"


def test_desktop_release_manifest_rejects_control_characters_in_paths(tmp_path, monkeypatch):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "bad\ninstaller.msi").write_bytes(b"installer")
    monkeypatch.setattr(release_manifest, "_git_commit", lambda: "a" * 40)
    monkeypatch.setattr(release_manifest, "_tauri_version", lambda: "0.8.0")

    with pytest.raises(ValueError, match="control character"):
        release_manifest.build_release_metadata(bundle)


def test_desktop_release_manifest_validates_explicit_commit(monkeypatch):
    monkeypatch.setenv("GITHUB_SHA", "not-a-commit")
    with pytest.raises(RuntimeError, match="valid 40-character"):
        release_manifest._git_commit()
