import json
from pathlib import Path

from app.build_worker import _stage_snapshot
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

def test_rust_typescript_and_solidity_source_extensions_are_allowed():
    for path in (
        "Cargo.toml", "Cargo.lock", "src/lib.rs",
        "tsconfig.json", "src/index.ts", "src/module.mts",
        "foundry.toml", "src/Counter.sol", "test/Counter.t.sol",
    ):
        ProjectFile(path=path, content="{}")


def test_crypto_toolchain_snapshots_stage_safely(tmp_path):
    snapshot = {
        "name": "Crypto toolchains",
        "summary": "Rust, TypeScript and Solidity offline fixtures",
        "stack": "Crypto toolchains",
        "files": [
            {"path": "Cargo.toml", "content": '[package]\\nname = "crypto-core-demo"\\nversion = "0.1.0"\\nedition = "2021"\\n'},
            {"path": "Cargo.lock", "content": 'version = 4\\n\\n[[package]]\\nname = "crypto-core-demo"\\nversion = "0.1.0"\\n'},
            {"path": "src/lib.rs", "content": 'pub fn add(a: u64, b: u64) -> u64 { a + b }\\n'},
            {"path": "src/index.ts", "content": 'export const chainId: bigint = 1n;\\n'},
            {"path": "foundry.toml", "content": '[profile.default]\\nsolc_version = "0.8.39"\\n'},
            {"path": "src/Counter.sol", "content": 'pragma solidity 0.8.39; contract Counter {}\\n'},
        ],
    }
    target = tmp_path / "crypto-workspace"
    target.mkdir()
    _stage_snapshot(json.dumps(snapshot), target)
    assert (target / "Cargo.lock").is_file()
    assert (target / "src" / "lib.rs").is_file()
    assert (target / "src" / "index.ts").is_file()
    assert (target / "src" / "Counter.sol").is_file()
\n