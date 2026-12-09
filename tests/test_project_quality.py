from app.project_quality import validate_project_document
from app.project_schema import CodeProjectDocument, ProjectFile


def make_project(*extra_files):
    return CodeProjectDocument(
        name="Quality fixture",
        summary="A labelled fixture for static validation tests.",
        stack="Python",
        files=[
            ProjectFile(path="README.md", content="# Real project\n\nHow to run and verify it.\n"),
            ProjectFile(path="tests/test_app.py", content="def test_real_assertion():\n    assert 2 + 2 == 4\n"),
            *extra_files,
        ],
    )


def test_accepts_readme_tests_and_valid_python():
    project = make_project(ProjectFile(path="app.py", content="def answer():\n    return 42\n"))
    assert validate_project_document(project) == []


def test_requires_readme_and_test_or_verification_file():
    project = CodeProjectDocument(
        name="Missing docs", summary="Test fixture.", stack="Python",
        files=[ProjectFile(path="app.py", content="print('hello')\n")],
    )
    issues = validate_project_document(project)
    assert any("README.md" in issue for issue in issues)
    assert any("test file" in issue for issue in issues)


def test_rejects_invalid_python_json_and_toml():
    project = make_project(
        ProjectFile(path="broken.py", content="def broken(:\n    pass\n"),
        ProjectFile(path="settings.json", content="{not-json}"),
        ProjectFile(path="settings.toml", content="name = ["),
    )
    issues = validate_project_document(project)
    assert any("broken.py" in issue for issue in issues)
    assert any("settings.json" in issue for issue in issues)
    assert any("settings.toml" in issue for issue in issues)


def test_rejects_placeholders_and_empty_files():
    project = make_project(
        ProjectFile(path="unfinished.py", content="# TODO: replace_me\n"),
        ProjectFile(path="empty.css", content="   \n"),
    )
    issues = validate_project_document(project)
    assert any("placeholder" in issue for issue in issues)
    assert any("empty.css" in issue for issue in issues)


def test_foundry_solidity_test_contract_counts_as_project_verification():
    project = CodeProjectDocument(
        name="Solidity verification",
        summary="Foundry .t.sol tests are real project verification.",
        stack="Solidity",
        files=[
            ProjectFile(path="README.md", content="# Solidity verification\\n"),
            ProjectFile(
                path="src/Token.sol",
                content="pragma solidity 0.8.39; contract Token {}\\n",
            ),
            ProjectFile(
                path="test/Token.t.sol",
                content="pragma solidity 0.8.39; contract TokenTest {}\\n",
            ),
        ],
    )

    assert validate_project_document(project) == []


def test_native_and_managed_language_tests_count_as_verification():
    for path in (
        "tests/test_core.rs",
        "tests/test_runtime.cs",
        "tests/test_parser.cpp",
        "tests/test_driver.c",
        "tests/test_shell.sh",
        "test/Token.t.sol",
    ):
        project = CodeProjectDocument(
            name="Polyglot verification",
            summary="One supported source-language verification fixture.",
            stack="Systems",
            files=[
                ProjectFile(path="README.md", content="# Verification fixture\n"),
                ProjectFile(path=path, content="// labelled test fixture\n"),
            ],
        )
        issues = validate_project_document(project)
        assert not any("test file or repeatable verification script" in issue for issue in issues), path
