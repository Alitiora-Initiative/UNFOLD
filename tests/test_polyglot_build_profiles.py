import json

import pytest
from pathlib import Path

from app.build_worker import _stage_snapshot
from scripts.build_runner import _reject_unverified_sources, _verify_rust, _verify_solidity, verify
from app.project_schema import ProjectFile


def test_native_source_extensions_are_allowed():
    for path in ("main.c", "math.cpp", "include/math.hpp", "CMakeLists.txt"):
        ProjectFile(path=path, content="/* source fixture */")


def test_dotnet_project_extensions_are_allowed():
    for path in ("Program.cs", "Demo.csproj", "Demo.sln", "Directory.Build.props"):
        ProjectFile(path=path, content="<Project />")


def test_native_and_dotnet_snapshots_stage_safely(tmp_path):
    snapshot = {
        "name": "Polyglot",
        "summary": "C and .NET snapshot",
        "stack": "Polyglot",
        "files": [
            {"path": "main.c", "content": "int main(void) { return 0; }"},
            {"path": "Demo.csproj", "content": "<Project Sdk=\"Microsoft.NET.Sdk\" />"},
            {"path": "Program.cs", "content": "System.Console.WriteLine(\"ok\");"},
        ],
    }
    target = tmp_path / "workspace"
    target.mkdir()
    _stage_snapshot(json.dumps(snapshot), target)
    assert (target / "main.c").is_file()
    assert (target / "Demo.csproj").is_file()


def test_go_source_and_module_files_are_allowed():
    for path in ("main.go", "go.mod", "go.sum"):
        ProjectFile(path=path, content="module example.com/fixture")


def test_go_snapshot_stages_safely(tmp_path):
    snapshot = {
        "name": "Go fixture",
        "summary": "Go source staging",
        "stack": "Go",
        "files": [
            {"path": "go.mod", "content": "module example.com/fixture\ngo 1.27\n"},
            {"path": "main.go", "content": "package main\nfunc main() {}\n"},
            {"path": "main_test.go", "content": 'package main\nimport "testing"\nfunc TestOK(t *testing.T) {}\n'},
        ],
    }
    target = tmp_path / "go-workspace"
    target.mkdir()
    _stage_snapshot(json.dumps(snapshot), target)
    assert (target / "go.mod").is_file()
    assert (target / "main.go").is_file()
    assert (target / "go.mod").read_text(encoding="utf-8") == "module example.com/fixture\ngo 1.27\n"
    assert "package main" in (target / "main.go").read_text(encoding="utf-8")
    assert (target / "main_test.go").is_file()

def test_rust_typescript_and_solidity_file_types_are_allowed():
    for path in (
        "src/lib.rs",
        "Cargo.toml",
        "Cargo.lock",
        "foundry.toml",
        "src/CryptoHarness.sol",
        "src/crypto.ts",
        "tests/crypto.test.ts",
    ):
        ProjectFile(path=path, content="# fixture")


def test_crypto_runner_profiles_are_selected_from_manifests():
    from app.capabilities import detect_runner_profile

    assert detect_runner_profile(["Cargo.toml", "src/lib.rs"]) == "rust"
    assert detect_runner_profile(["tsconfig.json", "src/crypto.ts"]) == "typescript"
    assert detect_runner_profile(["foundry.toml", "src/Counter.sol"]) == "solidity"
    with pytest.raises(ValueError, match="multiple language toolchain families"):
        detect_runner_profile(["foundry.toml", "src/Counter.sol", "Cargo.toml"])


def test_crypto_snapshot_files_stage_safely(tmp_path):
    snapshot = {
        "name": "Crypto workspace",
        "summary": "Rust, TypeScript and Solidity sample files",
        "stack": "Crypto",
        "files": [
            {"path": "Cargo.toml", "content": '[package]\nname = "crypto-fixture"\nversion = "0.1.0"\nedition = "2024"\n'},
            {"path": "Cargo.lock", "content": 'version = 4\n'},
            {"path": "src/lib.rs", "content": "pub fn ready() -> bool { true }\n"},
            {"path": "foundry.toml", "content": '[profile.default]\nsolc_version = "0.8.39"\n'},
            {"path": "src/CryptoHarness.sol", "content": "pragma solidity 0.8.39;\n"},
            {"path": "src/crypto.ts", "content": 'export const ready: boolean = true;\n'},
        ],
    }
    target = tmp_path / "crypto-workspace"
    target.mkdir()
    _stage_snapshot(json.dumps(snapshot), target)
    assert (target / "Cargo.lock").read_text(encoding="utf-8") == "version = 4\n"
    assert "pub fn ready" in (target / "src/lib.rs").read_text(encoding="utf-8")
    assert "pragma solidity" in (target / "src/CryptoHarness.sol").read_text(encoding="utf-8")
    assert "export const ready" in (target / "src/crypto.ts").read_text(encoding="utf-8")

def test_solidity_profile_rejects_foundry_paths_outside_workspace(tmp_path):
    (tmp_path / "foundry.toml").write_text(
        '[profile.default]\nsrc = "/tmp/unfold-outside"\nsolc_version = "0.8.39"\n',
        encoding="utf-8",
    )
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "Vault.sol").write_text(
        "pragma solidity 0.8.39;\ncontract Vault {}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="inside the project workspace"):
        _verify_solidity(tmp_path)


def test_solidity_profile_rejects_rpc_and_extra_foundry_sections(tmp_path):
    (tmp_path / "foundry.toml").write_text(
        '[profile.default]\nsolc_version = "0.8.39"\n[rpc_endpoints]\nmainnet = "https://invalid.example"\n',
        encoding="utf-8",
    )
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "Vault.sol").write_text(
        "pragma solidity 0.8.39;\ncontract Vault {}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="configuration section"):
        _verify_solidity(tmp_path)



def test_project_schema_rejects_pem_private_keys_inside_text_files():
    with pytest.raises(ValueError, match="credential"):
        ProjectFile(
            path="notes.txt",
            content="-----BEGIN PRIVATE KEY-----\\nnot-a-real-key\\n-----END PRIVATE KEY-----",
        )


def test_rust_crypto_profile_rejects_unsafe_optional_feature_flags(tmp_path):
    (tmp_path / "Cargo.toml").write_text(
        '[package]\nname = "crypto-fixture"\nversion = "0.1.0"\nedition = "2024"\n'
        '[dependencies]\ned25519-dalek = { version = "=3.0.0", features = ["hazmat"] }\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="plain exact-version string"):
        _verify_rust(tmp_path)


def test_rust_crypto_profile_rejects_unpinned_or_unknown_crates(tmp_path):
    (tmp_path / "Cargo.toml").write_text(
        '[package]\nname = "crypto-fixture"\nversion = "0.1.0"\nedition = "2024"\n'
        '[dependencies]\nsha2 = "0.11"\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="exactly 0.11.3"):
        _verify_rust(tmp_path)


@pytest.mark.parametrize("filename", ["schema.sql", "pipeline.yaml", "pipeline.yml"])
def test_default_profile_fails_closed_for_unverified_source_formats(tmp_path, filename):
    (tmp_path / filename).write_text("not validated by a registered analyzer", encoding="utf-8")
    with pytest.raises(ValueError, match="No reviewed Build & Verify analyzer"):
        _reject_unverified_sources(tmp_path)


def test_unverified_source_is_rejected_before_language_profile_selection(tmp_path, monkeypatch):
    (tmp_path / "Cargo.toml").write_text(
        '[package]\\nname = "mixed"\\nversion = "0.1.0"\\nedition = "2024"\\n',
        encoding="utf-8",
    )
    (tmp_path / "schema.sql").write_text("CREATE TABLE unsafe_input(id int);", encoding="utf-8")
    monkeypatch.setenv("UNFOLD_RUNNER_PROFILE", "rust")
    with pytest.raises(ValueError, match="No reviewed Build & Verify analyzer"):
        verify(tmp_path)


def test_build_runner_rejects_mixed_language_profiles(tmp_path, monkeypatch):
    (tmp_path / "Cargo.toml").write_text(
        '[package]\\nname = "mixed"\\nversion = "0.1.0"\\nedition = "2024"\\n',
        encoding="utf-8",
    )
    (tmp_path / "foundry.toml").write_text("[profile.default]\\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.rs").write_text("fn main() {}", encoding="utf-8")
    (tmp_path / "src" / "Vault.sol").write_text("contract Vault {}", encoding="utf-8")
    monkeypatch.setenv("UNFOLD_RUNNER_PROFILE", "auto")
    from scripts.build_runner import _detect_profile
    with pytest.raises(ValueError, match="multiple language toolchain families"):
        _detect_profile(tmp_path)


def test_forced_runner_profile_cannot_hide_a_foreign_language(tmp_path, monkeypatch):
    (tmp_path / "Cargo.toml").write_text(
        '[package]\\nname = "mixed"\\nversion = "0.1.0"\\nedition = "2024"\\n',
        encoding="utf-8",
    )
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.rs").write_text("fn main() {}", encoding="utf-8")
    (tmp_path / "Program.cs").write_text("class Program {}", encoding="utf-8")
    monkeypatch.setenv("UNFOLD_RUNNER_PROFILE", "rust")
    from scripts.build_runner import _detect_profile
    with pytest.raises(ValueError, match="multiple language toolchain families"):
        _detect_profile(tmp_path)

@pytest.mark.parametrize("filename", ["Main.java", "main.zig", "Service.swift", "pipeline.rb"])
def test_default_profile_rejects_unregistered_languages(tmp_path, filename):
    from scripts.build_runner import _verify_default

    (tmp_path / filename).write_text("source must have a reviewed analyzer", encoding="utf-8")
    with pytest.raises(ValueError, match="No reviewed Build & Verify analyzer"):
        _verify_default(tmp_path)


def test_api_and_worker_agree_on_manifest_only_toolchain_detection(tmp_path, monkeypatch):
    from app.capabilities import detect_runner_profile
    from scripts.build_runner import _detect_profile

    cases = [
        ("Cargo.lock", "rust"),
        ("go.sum", "go"),
        ("Directory.Build.props", "dotnet"),
        ("Directory.Build.targets", "dotnet"),
    ]
    for filename, expected in cases:
        assert detect_runner_profile([filename]) == expected
        (tmp_path / filename).write_text("", encoding="utf-8")
        monkeypatch.setenv("UNFOLD_RUNNER_PROFILE", "auto")
        assert _detect_profile(tmp_path) == expected
        (tmp_path / filename).unlink()



def test_runner_ignores_only_generated_python_and_pytest_caches(tmp_path):
    from scripts.build_runner import _is_generated_cache_artifact, _safe_source

    (tmp_path / "main.py").write_text("print('safe')", encoding="utf-8")
    cache = tmp_path / "__pycache__"
    cache.mkdir()
    (cache / "main.cpython-311.pyc").write_bytes(b"generated bytecode")
    pytest_cache = tmp_path / ".pytest_cache"
    pytest_cache.mkdir()
    (pytest_cache / "README.md").write_text("generated cache", encoding="utf-8")

    files = _safe_source(tmp_path)
    assert [path.relative_to(tmp_path).as_posix() for path in files] == ["main.py"]
    assert _is_generated_cache_artifact(cache / "main.cpython-311.pyc") is True
    assert _is_generated_cache_artifact(pytest_cache / "README.md") is True
    assert _is_generated_cache_artifact(tmp_path / "arbitrary.py") is False


def test_project_snapshots_accept_source_extensions_for_all_requested_language_families():
    from app.project_schema import ProjectFile

    suffixes = {
        ".rs", ".cpp", ".c", ".zig", ".asm", ".adb", ".d", ".nim",
        ".odin", ".v", ".carbon", ".mojo", ".c3", ".ha", ".fth",
        ".f90", ".pas", ".dpr", ".mod", ".obn", ".go", ".erl",
        ".ex", ".gleam", ".pony", ".cr", ".scala", ".java", ".kt",
        ".clj", ".bal", ".occ", ".chpl", ".x10", ".b", ".cs",
        ".fs", ".vb", ".groovy", ".rb", ".ceylon", ".fan", ".gs",
        ".swift", ".m", ".mm", ".vala", ".hx", ".dart", ".hs",
        ".ml", ".sml", ".re", ".res", ".elm", ".purs", ".idr",
        ".agda", ".v", ".lean", ".rkt", ".scm", ".lisp", ".el",
        ".pl", ".int", ".dl", ".py", ".jl", ".r", ".mlx", ".wl",
        ".sas", ".sps", ".stan", ".ijs", ".apl", ".q", ".sh",
        ".zsh", ".ps1", ".pm", ".raku", ".php", ".lua", ".luau",
        ".tcl", ".awk", ".sed", ".sql", ".tsql", ".pls", ".pkb",
        ".cypher", ".rq", ".sol", ".vy", ".sv",
    }
    for suffix in suffixes:
        ProjectFile(path="src/backend" + suffix, content="source fixture")

def test_batch_one_language_profiles_are_selected_by_both_api_and_worker(tmp_path, monkeypatch):
    from app.capabilities import detect_runner_profile
    from scripts.build_runner import _detect_profile

    cases = [
        ("path_secret_scanner.zig", "zig"),
        ("avx2_cosine_sim.S", "native"),
    ]
    for filename, expected in cases:
        (tmp_path / filename).write_text("source", encoding="utf-8")
        assert detect_runner_profile([filename]) == expected
        monkeypatch.setenv("UNFOLD_RUNNER_PROFILE", "auto")
        assert _detect_profile(tmp_path) == expected
        (tmp_path / filename).unlink()


def test_zig_runner_rejects_user_build_scripts(tmp_path):
    from scripts.build_runner import _verify_zig

    (tmp_path / "path_secret_scanner.zig").write_text("pub fn main() void {}", encoding="utf-8")
    (tmp_path / "build.zig").write_text("pub fn build(b: *std.Build) void {}", encoding="utf-8")
    with pytest.raises(ValueError, match="build scripts and package manifests are disabled"):
        _verify_zig(tmp_path)
