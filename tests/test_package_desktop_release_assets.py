import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from scripts import desktop_release_manifest as release_manifest
from scripts.package_desktop_release_assets import build_platform_archives
from scripts.verify_desktop_release import verify_release_bundle


def make_platform_bundle(root: Path, platform_name: str, version: str, monkeypatch):
    directory = root / platform_name
    directory.mkdir(parents=True)
    (directory / "installer.bin").write_bytes(
        f"UNFOLD {platform_name} installer {version}".encode("utf-8")
    )
    monkeypatch.setattr(release_manifest, "_git_commit", lambda: "a" * 40)
    monkeypatch.setattr(release_manifest, "_tauri_version", lambda: version)
    monkeypatch.setenv("GITHUB_REF_NAME", f"desktop-v{version}")
    manifest, checksums = release_manifest.build_release_metadata(directory)
    (directory / release_manifest.MANIFEST_NAME).write_bytes(manifest)
    (directory / release_manifest.CHECKSUMS_NAME).write_bytes(checksums)
    return json.loads(manifest)


def make_all_platform_bundles(root: Path, monkeypatch):
    for platform_name in ("linux", "windows", "macos"):
        make_platform_bundle(root, platform_name, "0.8.0", monkeypatch)
    monkeypatch.setenv("GITHUB_REF_NAME", "desktop-v0.8.0")


def test_release_asset_packager_creates_three_unique_verified_platform_zips(tmp_path, monkeypatch):
    make_all_platform_bundles(tmp_path, monkeypatch)

    archives = build_platform_archives(tmp_path, "desktop-v0.8.0")

    assert [path.name for path in archives] == [
        "UNFOLD-linux-desktop-v0.8.0.zip",
        "UNFOLD-windows-desktop-v0.8.0.zip",
        "UNFOLD-macos-desktop-v0.8.0.zip",
    ]
    for archive_path, platform_name in zip(
        archives, ("linux", "windows", "macos"), strict=True
    ):
        with ZipFile(archive_path) as archive:
            names = set(archive.namelist())
            assert f"{platform_name}/UNFOLD_DESKTOP_RELEASE.json" in names
            assert f"{platform_name}/SHA256SUMS.txt" in names
            assert f"{platform_name}/installer.bin" in names
            destination = tmp_path / f"extracted-{platform_name}"
            archive.extractall(destination)
        validated = verify_release_bundle(destination / platform_name)
        assert validated["version"] == "0.8.0"
        assert validated["source"]["git_commit"] == "a" * 40


def test_release_asset_packager_validates_every_bundle_before_writing_archives(
    tmp_path, monkeypatch
):
    make_platform_bundle(tmp_path, "linux", "0.8.0", monkeypatch)
    make_platform_bundle(tmp_path, "windows", "0.8.1", monkeypatch)
    make_platform_bundle(tmp_path, "macos", "0.8.0", monkeypatch)
    monkeypatch.setenv("GITHUB_REF_NAME", "desktop-v0.8.0")

    with pytest.raises(ValueError, match="does not match release tag"):
        build_platform_archives(tmp_path, "desktop-v0.8.0")

    assert not list(tmp_path.glob("UNFOLD-*.zip"))


@pytest.mark.parametrize(
    "tag",
    [
        "",
        "desktop-v0.8",
        "desktop-v0.8.0/../../main",
        "desktop-vnot-a-version",
    ],
)
def test_release_asset_packager_rejects_invalid_tags(tmp_path, tag):
    with pytest.raises(ValueError, match="Release tag"):
        build_platform_archives(tmp_path, tag)


def test_release_asset_packager_rejects_unexpected_platform_directories(
    tmp_path, monkeypatch
):
    (tmp_path / "linux").mkdir()
    (tmp_path / "windows").mkdir()
    with pytest.raises(ValueError, match="exactly linux, windows and macos"):
        build_platform_archives(tmp_path, "desktop-v0.8.0")
