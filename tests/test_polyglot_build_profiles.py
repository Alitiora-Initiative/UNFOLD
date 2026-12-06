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
