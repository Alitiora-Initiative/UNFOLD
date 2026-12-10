#!/usr/bin/env python3
"""Package verified per-platform desktop bundles as uniquely named release ZIPs."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import shutil
import stat
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

if __package__:
    from .verify_desktop_release import verify_release_bundle
else:
    from verify_desktop_release import verify_release_bundle

PLATFORMS = ("linux", "windows", "macos")
TAG_PATTERN = re.compile(
    r"^desktop-v[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)


def _archive_platform_bundle(root: Path, platform_name: str, tag: str) -> Path:
    source = root / platform_name
    if source.is_symlink() or not source.is_dir():
        raise ValueError(f"Verified {platform_name} bundle directory is missing or unsafe.")

    manifest = verify_release_bundle(source)
    expected_version = tag.removeprefix("desktop-v")
    if manifest.get("version") != expected_version:
        raise ValueError(
            f"{platform_name} bundle version {manifest.get('version')!r} does not match release tag {tag!r}."
        )

    archive_path = root / f"UNFOLD-{platform_name}-{tag}.zip"
    if archive_path.is_symlink() or (archive_path.exists() and not archive_path.is_file()):
        raise ValueError(f"Release archive destination is not a regular file: {archive_path.name}")

    temporary_path = root / f".{archive_path.name}.tmp"
    if temporary_path.is_symlink():
        raise ValueError("Temporary release archive path must not be a symlink.")

    try:
        with ZipFile(
            temporary_path,
            mode="w",
            compression=ZIP_DEFLATED,
            compresslevel=6,
        ) as archive:
            for path in sorted(source.rglob("*"), key=lambda item: item.as_posix()):
                if path.is_symlink():
                    raise ValueError(
                        f"Verified platform bundle changed and now contains a symlink: {path.relative_to(source)}"
                    )
                if not path.is_file():
                    continue
                relative = path.relative_to(root).as_posix()
                metadata = path.stat()
                mode = stat.S_IMODE(metadata.st_mode) or 0o644
                info = ZipInfo(relative, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = ZIP_DEFLATED
                info.create_system = 3
                info.external_attr = (stat.S_IFREG | mode) << 16
                with path.open("rb") as source_stream, archive.open(
                    info,
                    mode="w",
                    force_zip64=True,
                ) as archive_stream:
                    shutil.copyfileobj(source_stream, archive_stream, length=1024 * 1024)
        os.replace(temporary_path, archive_path)
    except Exception:
        try:
            temporary_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return archive_path


def build_platform_archives(directory: Path, tag: str) -> list[Path]:
    """Validate all three platform bundles and create three uniquely named ZIPs."""
    root = directory.expanduser().absolute()
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Release asset root must be an existing real directory.")
    if not isinstance(tag, str) or not TAG_PATTERN.fullmatch(tag):
        raise ValueError("Release tag must use desktop-vMAJOR.MINOR.PATCH (optionally with prerelease/build metadata).")

    expected_archive_names = {
        f"UNFOLD-{platform_name}-{tag}.zip" for platform_name in PLATFORMS
    }
    actual_directories: set[str] = set()
    for item in root.iterdir():
        if item.is_symlink():
            raise ValueError(f"Release staging root contains a symbolic link: {item.name}")
        if item.is_dir():
            actual_directories.add(item.name)
        elif item.is_file() and item.name not in expected_archive_names:
            raise ValueError(f"Release staging root contains an unexpected file: {item.name}")

    if actual_directories != set(PLATFORMS):
        raise ValueError("Release staging directory must contain exactly linux, windows and macos bundles.")

    # Validate every source bundle and version before writing any output ZIP.
    expected_version = tag.removeprefix("desktop-v")
    for platform_name in PLATFORMS:
        source = root / platform_name
        if source.is_symlink() or not source.is_dir():
            raise ValueError(f"Verified {platform_name} bundle directory is missing or unsafe.")
        manifest = verify_release_bundle(source)
        if manifest.get("version") != expected_version:
            raise ValueError(
                f"{platform_name} bundle version {manifest.get('version')!r} does not match release tag {tag!r}."
            )

    return [
        _archive_platform_bundle(root, platform_name, tag)
        for platform_name in PLATFORMS
    ]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Package verified UNFOLD Linux, Windows and macOS bundles as unique release ZIPs."
    )
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--tag", default=os.getenv("GITHUB_REF_NAME", ""))
    args = parser.parse_args()
    try:
        archives = build_platform_archives(args.directory, args.tag)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Desktop release packaging failed: {exc}", file=sys.stderr)
        return 1
    for archive in archives:
        print(f"Created {archive.name}")
    print("Each platform ZIP contains the original unsigned manifest, checksums and installer inventory.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
