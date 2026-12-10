import hashlib
import io
import json
import stat
import warnings
import zipfile

import pytest

from app.project_export import build_project_archive
from app.project_import import ProjectImportError, _read_entry, parse_project_archive


def project_record():
    return {
        "name": "Portable Rust project",
        "summary": "Round-trip project import fixture.",
        "stack": "Rust",
        "version_number": 7,
        "files": [
            {"path": "README.md", "content": "# Portable Rust project\n"},
            {"path": "Cargo.toml", "content": '[package]\nname = "portable"\nversion = "0.1.0"\nedition = "2021"\n'},
            {"path": "src/lib.rs", "content": "pub fn answer() -> u8 { 42 }\n"},
            {
                "path": "unfold.project.toml",
                "content": (
                    'format = "unfold.project"\n'
                    'format_version = 1\n'
                    '[project]\n'
                    'name = "Portable Rust project"\n'
                    'stack = "Rust"\n'
                    '[environment]\n'
                    'runner_profile = "rust"\n'
                    'target = "linux-x86_64"\n'
                    'dependency_policy = "registered-profile"\n'
                ),
            },
        ],
    }


def read_entries(content):
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


def write_entries(entries):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, payload in entries.items():
            archive.writestr(name, payload)
    return output.getvalue()


def test_import_round_trips_exported_project_and_portable_descriptor():
    record = project_record()
    archive = build_project_archive(record)

    imported = parse_project_archive(archive)

    assert imported.name == record["name"]
    assert imported.summary == record["summary"]
    assert imported.stack == record["stack"]
    assert {item.path: item.content for item in imported.files} == {
        item["path"]: item["content"] for item in record["files"]
    }


def test_import_rejects_source_tampering_even_when_zip_is_valid():
    entries = read_entries(build_project_archive(project_record()))
    entries["src/lib.rs"] = b"pub fn answer() -> u8 { 99 }\n"

    with pytest.raises(ProjectImportError, match="digest"):
        parse_project_archive(write_entries(entries))


def test_import_rejects_traversal_before_reading_project_contents():
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("../outside.py", "print('unsafe')")

    with pytest.raises(ProjectImportError, match="unsafe file path"):
        parse_project_archive(output.getvalue())


def test_import_rejects_symlinks():
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        info = zipfile.ZipInfo("link.py")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(info, b"../outside.py")

    with pytest.raises(ProjectImportError, match="symbolic links"):
        parse_project_archive(output.getvalue())


def test_import_rejects_duplicate_archive_entries():
    output = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(output, "w") as archive:
            archive.writestr("README.md", b"# one")
            archive.writestr("README.md", b"# two")

    with pytest.raises(ProjectImportError, match="duplicate file paths"):
        parse_project_archive(output.getvalue())


def test_import_rejects_manifest_path_disagreement():
    entries = read_entries(build_project_archive(project_record()))
    manifest_path = "UNFOLD_EXPORT_MANIFEST.json"
    manifest = json.loads(entries[manifest_path])
    manifest["integrity"]["manifest_path"] = "different.json"
    manifest_bytes = json.dumps(
        manifest, ensure_ascii=False, indent=2, sort_keys=True
    ).encode("utf-8")
    entries[manifest_path] = manifest_bytes

    checksum_path = manifest["integrity"]["checksum_file"]
    sums = {}
    for path in manifest["files"]:
        source_path = path["path"]
        sums[source_path] = hashlib.sha256(entries[source_path]).hexdigest()
    sums[manifest_path] = hashlib.sha256(manifest_bytes).hexdigest()
    entries[checksum_path] = "".join(
        f"{digest}  {path}\n" for path, digest in sorted(sums.items())
    ).encode("utf-8")

    with pytest.raises(ProjectImportError, match="manifest path"):
        parse_project_archive(write_entries(entries))


def test_zip_reader_enforces_decompressed_size_even_when_metadata_understates_it():
    class UnderstatedZip:
        def open(self, info, mode="r"):
            assert mode == "r"
            return io.BytesIO(b"x" * 9)

    info = zipfile.ZipInfo("source.py")
    info.file_size = 1

    with pytest.raises(ProjectImportError, match="expands beyond"):
        _read_entry(
            UnderstatedZip(),
            info,
            "source.py",
            max_bytes=8,
        )


def test_import_rejects_non_integer_manifest_version():
    entries = read_entries(build_project_archive(project_record()))
    manifest_path = "UNFOLD_EXPORT_MANIFEST.json"
    manifest = json.loads(entries[manifest_path])
    manifest["format_version"] = 1.0
    entries[manifest_path] = json.dumps(
        manifest, ensure_ascii=False, indent=2, sort_keys=True
    ).encode("utf-8")

    with pytest.raises(ProjectImportError, match="version"):
        parse_project_archive(write_entries(entries))


def test_import_rejects_boolean_manifest_version():
    entries = read_entries(build_project_archive(project_record()))
    manifest_path = "UNFOLD_EXPORT_MANIFEST.json"
    manifest = json.loads(entries[manifest_path])
    manifest["format_version"] = True
    manifest_bytes = json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")
    entries[manifest_path] = manifest_bytes

    with pytest.raises(ProjectImportError, match="version"):
        parse_project_archive(write_entries(entries))


@pytest.mark.parametrize("content", [b"", b"not a zip", b"PK\x03\x04broken"])
def test_import_rejects_empty_or_corrupt_archives(content):
    with pytest.raises(ProjectImportError):
        parse_project_archive(content)


def test_import_rejects_archive_exceeding_upload_limit():
    with pytest.raises(ProjectImportError, match="1 MB"):
        parse_project_archive(b"x" * (1_000_001))


def test_import_preserves_user_files_that_use_export_metadata_names():
    record = project_record()
    record["files"].extend([
        {"path": "UNFOLD_EXPORT_MANIFEST.json", "content": '{"owned":true}\\n'},
        {"path": "UNFOLD_EXPORT_SHA256SUMS.txt", "content": "owner notes\\n"},
    ])

    imported = parse_project_archive(build_project_archive(record))

    files = {item.path: item.content for item in imported.files}
    assert files["UNFOLD_EXPORT_MANIFEST.json"] == '{"owned":true}\\n'
    assert files["UNFOLD_EXPORT_SHA256SUMS.txt"] == "owner notes\\n"


@pytest.mark.parametrize(
    "field,value,error",
    [
        ("size_bytes", True, "invalid source-file size"),
        ("sha256", 123, "invalid source-file SHA-256"),
    ],
)
def test_import_rejects_malformed_source_manifest_types(field, value, error):
    entries = read_entries(build_project_archive(project_record()))
    manifest_path = "UNFOLD_EXPORT_MANIFEST.json"
    manifest = json.loads(entries[manifest_path])
    manifest["files"][0][field] = value
    manifest_bytes = json.dumps(
        manifest, ensure_ascii=False, indent=2, sort_keys=True
    ).encode("utf-8")
    entries[manifest_path] = manifest_bytes

    checksum_path = manifest["integrity"]["checksum_file"]
    checksums = {}
    for item in manifest["files"]:
        source_path = item["path"]
        checksums[source_path] = hashlib.sha256(entries[source_path]).hexdigest()
    checksums[manifest_path] = hashlib.sha256(manifest_bytes).hexdigest()
    entries[checksum_path] = "".join(
        f"{digest}  {path}\\n" for path, digest in sorted(checksums.items())
    ).encode("utf-8")

    with pytest.raises(ProjectImportError, match=error):
        parse_project_archive(write_entries(entries))


@pytest.mark.parametrize(
    "mutate,reason",
    [
        (
            lambda raw: raw.replace(
                b'"format": "unfold.source-project",',
                b'"format": "unfold.source-project",\n  "format": "unfold.source-project",',
                1,
            ),
            "duplicate JSON object key",
        ),
        (
            lambda raw: raw.replace(b'"format_version": 1,', b'"format_version": NaN,', 1),
            "non-finite JSON constant",
        ),
    ],
)
def test_import_rejects_ambiguous_manifest_json(mutate, reason):
    entries = read_entries(build_project_archive(project_record()))
    manifest_path = "UNFOLD_EXPORT_MANIFEST.json"
    entries[manifest_path] = mutate(entries[manifest_path])

    with pytest.raises(ProjectImportError, match="unambiguous UTF-8 JSON"):
        parse_project_archive(write_entries(entries))


def test_import_rejects_special_file_modes_in_zip_entries():
    entries = read_entries(build_project_archive(project_record()))
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, payload in entries.items():
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            file_type = stat.S_IFIFO if name == "README.md" else stat.S_IFREG
            permissions = 0o600 if file_type == stat.S_IFIFO else 0o644
            info.external_attr = ((file_type | permissions) << 16)
            archive.writestr(info, payload)

    with pytest.raises(ProjectImportError, match="special files"):
        parse_project_archive(output.getvalue())
