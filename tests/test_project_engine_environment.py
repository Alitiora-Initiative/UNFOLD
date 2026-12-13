import asyncio
import json

import pytest

from app import capabilities, llm_client
from app.project_engine import (
    ProjectGenerationError,
    _attach_environment_descriptor,
    _model_visible_project,
    _validate_runner_layout,
    generate_project,
    refine_project,
)
from app.project_environment import (
    ENVIRONMENT_LOCK_PATH,
    PROJECT_DESCRIPTOR_PATH,
    create_environment_lock,
    parse_project_descriptor,
    sha256_text,
)
from app.project_quality import validate_project_document
from app.project_schema import CodeProjectDocument, ProjectFile


def rust_project():
    return CodeProjectDocument(
        name="Portable Rust project",
        summary="A real Rust library starter with tests.",
        stack="Rust crypto project",
        files=[
            ProjectFile(path="README.md", content="# Portable Rust project\n\nBuild with UNFOLD.\n"),
            ProjectFile(path="Cargo.toml", content='[package]\nname = "portable"\nversion = "0.1.0"\nedition = "2021"\n'),
            ProjectFile(path="src/lib.rs", content="pub fn answer() -> u8 { 42 }\n"),
            ProjectFile(path="tests/answer.rs", content="#[test]\nfn answer_is_42() { assert_eq!(portable::answer(), 42); }\n"),
        ],
    )


def without_environment_files(project):
    return CodeProjectDocument(
        name=project.name,
        summary=project.summary,
        stack=project.stack,
        files=[
            item for item in project.files
            if item.path not in {PROJECT_DESCRIPTOR_PATH, ENVIRONMENT_LOCK_PATH}
        ],
    )


def as_json(project):
    return project.model_dump_json()


def test_build_ready_generation_attaches_server_owned_descriptor(monkeypatch):
    payload = as_json(rust_project())

    async def fake_chat_completion(**kwargs):
        assert kwargs["role"] == "code"
        return payload

    monkeypatch.setattr(llm_client, "is_configured", lambda: True)
    monkeypatch.setattr(llm_client, "chat_completion", fake_chat_completion)

    result = asyncio.run(generate_project("Create a Rust library with tests", "Rust crypto project"))

    descriptor = next(item for item in result.files if item.path == PROJECT_DESCRIPTOR_PATH)
    parsed = parse_project_descriptor(
        descriptor.content,
        project_name=result.name,
        project_stack=result.stack,
        runner_profile="rust",
    )
    assert parsed["environment"]["target"] == "linux-x86_64"
    assert validate_project_document(result) == []


def test_generation_only_track_does_not_claim_a_build_environment(monkeypatch):
    project = CodeProjectDocument(
        name="React starter",
        summary="Static React source starter, not a build-ready runner.",
        stack="React and Vite",
        files=[
            ProjectFile(path="README.md", content="# React starter\n"),
            ProjectFile(path="src/App.tsx", content="export default function App() { return null; }\n"),
            ProjectFile(path="tests/App.test.tsx", content="export {};\n"),
        ],
    )

    async def fake_chat_completion(**kwargs):
        return as_json(project)

    monkeypatch.setattr(llm_client, "is_configured", lambda: True)
    monkeypatch.setattr(llm_client, "chat_completion", fake_chat_completion)

    result = asyncio.run(generate_project("Create a React starter", "React and Vite"))

    assert all(item.path != PROJECT_DESCRIPTOR_PATH for item in result.files)
    assert all(item.path != ENVIRONMENT_LOCK_PATH for item in result.files)


def test_generation_rejects_model_authored_reserved_environment_files(monkeypatch):
    project = rust_project()
    project = CodeProjectDocument(
        name=project.name,
        summary=project.summary,
        stack=project.stack,
        files=[
            *project.files,
            ProjectFile(path=PROJECT_DESCRIPTOR_PATH, content='format = "unfold.project"\n'),
        ],
    )

    async def fake_chat_completion(**kwargs):
        return as_json(project)

    monkeypatch.setattr(llm_client, "is_configured", lambda: True)
    monkeypatch.setattr(llm_client, "chat_completion", fake_chat_completion)

    with pytest.raises(ProjectGenerationError, match="reserved UNFOLD environment file"):
        asyncio.run(generate_project("Create a Rust library", "Rust crypto project"))


def test_descriptor_attachment_rejects_source_profile_mismatch():
    project = CodeProjectDocument(
        name="Wrong language",
        summary="A deliberately mismatched source project.",
        stack="Rust crypto project",
        files=[
            ProjectFile(path="README.md", content="# Mismatch\n"),
            ProjectFile(path="tests/test_app.py", content="def test_ok(): assert True\n"),
            ProjectFile(path="main.py", content="print('not rust')\n"),
        ],
    )

    with pytest.raises(ProjectGenerationError, match="do not match"):
        _attach_environment_descriptor(project, "rust")


def test_refinement_hides_server_metadata_then_restores_valid_descriptor_and_lock(monkeypatch):
    monkeypatch.delenv("UNFOLD_BUILD_RUNNER_RUST_IMAGE", raising=False)
    initial = _attach_environment_descriptor(rust_project(), "rust")
    visible = _model_visible_project(initial)
    assert all(item.path not in {PROJECT_DESCRIPTOR_PATH, ENVIRONMENT_LOCK_PATH} for item in visible.files)

    descriptor = next(item for item in initial.files if item.path == PROJECT_DESCRIPTOR_PATH)
    parsed = parse_project_descriptor(
        descriptor.content,
        project_name=initial.name,
        project_stack=initial.stack,
        runner_profile="rust",
    )
    from app.project_environment import create_environment_lock
    lock = create_environment_lock(
        descriptor=parsed,
        descriptor_sha256=sha256_text(descriptor.content),
        runner_image_reference=capabilities.runner_image("rust"),
    )
    lock_content = json.dumps(lock, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    current_with_lock = CodeProjectDocument(
        name=initial.name,
        summary=initial.summary,
        stack=initial.stack,
        files=[*initial.files, ProjectFile(path=ENVIRONMENT_LOCK_PATH, content=lock_content)],
    )

    revised_visible = CodeProjectDocument(
        name=initial.name,
        summary="The same Rust starter with a refined description.",
        stack=initial.stack,
        files=visible.files,
    )

    async def fake_chat_completion(**kwargs):
        prompt = kwargs["messages"][1]["content"]
        assert PROJECT_DESCRIPTOR_PATH not in prompt
        assert ENVIRONMENT_LOCK_PATH not in prompt
        return as_json(revised_visible)

    monkeypatch.setattr(llm_client, "is_configured", lambda: True)
    monkeypatch.setattr(llm_client, "chat_completion", fake_chat_completion)

    result = asyncio.run(refine_project(current_with_lock, "Improve the documentation without changing APIs."))

    assert any(item.path == PROJECT_DESCRIPTOR_PATH for item in result.files)
    preserved = next(item for item in result.files if item.path == ENVIRONMENT_LOCK_PATH)
    assert preserved.content == lock_content
    assert validate_project_document(result) == []


def test_refinement_drops_a_stale_committed_environment_lock(monkeypatch):
    monkeypatch.setenv("UNFOLD_BUILD_RUNNER_RUST_IMAGE", "unfold-build-runner-rust:old")
    initial = _attach_environment_descriptor(rust_project(), "rust")
    descriptor = next(item for item in initial.files if item.path == PROJECT_DESCRIPTOR_PATH)
    parsed = parse_project_descriptor(
        descriptor.content,
        project_name=initial.name,
        project_stack=initial.stack,
        runner_profile="rust",
    )
    lock = create_environment_lock(
        descriptor=parsed,
        descriptor_sha256=sha256_text(descriptor.content),
        runner_image_reference="unfold-build-runner-rust:old",
    )
    lock_content = json.dumps(lock, sort_keys=True, indent=2) + "\n"
    current = CodeProjectDocument(
        name=initial.name,
        summary=initial.summary,
        stack=initial.stack,
        files=[*initial.files, ProjectFile(path=ENVIRONMENT_LOCK_PATH, content=lock_content)],
    )
    revised = without_environment_files(current)

    async def fake_chat_completion(**kwargs):
        return as_json(revised)

    monkeypatch.setattr(llm_client, "is_configured", lambda: True)
    monkeypatch.setattr(llm_client, "chat_completion", fake_chat_completion)
    monkeypatch.setenv("UNFOLD_BUILD_RUNNER_RUST_IMAGE", "unfold-build-runner-rust:new")

    result = asyncio.run(refine_project(current, "Update the README."))

    assert any(item.path == PROJECT_DESCRIPTOR_PATH for item in result.files)
    assert all(item.path != ENVIRONMENT_LOCK_PATH for item in result.files)


@pytest.mark.parametrize(
    "profile,paths,detail",
    [
        ("rust", ["src/main.rs"], "root Cargo.toml"),
        ("go", ["main.go"], "root go.mod"),
        ("dotnet", ["Program.cs"], ".csproj"),
        ("typescript", ["src/app.ts", "src/app.tsx"], "plain .ts files only"),
        ("solidity", ["foundry.toml", "src/Token.sol"], "Foundry test contract"),
        ("native", ["main.c", "helper.c"], "Multi-file"),
    ],
)
def test_environment_descriptor_requires_real_runner_project_layout(profile, paths, detail):
    document = CodeProjectDocument(
        name="Incomplete runner fixture",
        summary="A fixture missing the registered runner's required project files.",
        stack="systems fixture",
        files=[
            ProjectFile(path="README.md", content="# Incomplete fixture\\n"),
            *[ProjectFile(path=path, content="// fixture\\n") for path in paths],
            ProjectFile(path="tests/test_fixture.py", content="def test_fixture(): assert True\\n"),
        ],
    )

    with pytest.raises(ProjectGenerationError, match=detail):
        _validate_runner_layout(document, profile)
