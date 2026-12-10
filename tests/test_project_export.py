import hashlib
import json
import zipfile
from io import BytesIO

import pytest
from pydantic import ValidationError

from app.project_export import build_project_archive


def make_record(files):
    return {
        "name": "Export fixture",
        "summary": "Verifies portable project archives.",
        "stack": "Python",
        "version_number": 4,
        "files": files,
    }


def inspect_archive(content):
    with zipfile.ZipFile(BytesIO(content)) as archive:
        return archive.namelist(), {
            name: archive.read(name) for name in archive.namelist()
        }


def test_export_is_reproducible_and_records_source_hashes():
    record = make_record([
        {"path": "app.py", "content": "print('hello')\n"},
        {"path": "README.md", "content": "# Export fixture\n"},
    ])

    first = build_project_archive(record)
    second = build_project_archive(record)

    assert first == second
    names, files = inspect_archive(first)
    manifest = json.loads(files["UNFOLD_EXPORT_MANIFEST.json"])
    entry = next(item for item in manifest["files"] if item["path"] == "app.py")
    assert entry["sha256"] == hashlib.sha256(files["app.py"]).hexdigest()
    assert entry["size_bytes"] == len(files["app.py"])
    assert "UNFOLD_EXPORT_SHA256SUMS.txt" in names
    assert manifest["project"]["version_number"] == 4


def test_export_preserves_user_files_with_reserved_metadata_names():
    record = make_record([
        {"path": "UNFOLD_EXPORT_MANIFEST.json", "content": "{\"owned\": true}\n"},
        {"path": "UNFOLD_EXPORT_SHA256SUMS.txt", "content": "User notes\n"},
    ])

    names, files = inspect_archive(build_project_archive(record))
    assert files["UNFOLD_EXPORT_MANIFEST.json"] == b"{\"owned\": true}\n"
    assert files["UNFOLD_EXPORT_SHA256SUMS.txt"] == b"User notes\n"
    assert "UNFOLD_EXPORT_MANIFEST_1.json" in names
    assert "UNFOLD_EXPORT_SHA256SUMS_1.txt" in names


def test_export_revalidates_legacy_source_paths():
    record = make_record([{"path": "../outside.py", "content": "print('unsafe')"}])

    with pytest.raises(ValidationError):
        build_project_archive(record)
