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
