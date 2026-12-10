"""Non-executing quality checks for AI-generated source projects."""
import ast
import json
import re
import tomllib
from pathlib import PurePosixPath

from app.project_schema import CodeProjectDocument

_PLACEHOLDER_PATTERN = re.compile(
    r"\b(?:TODO|FIXME|TBD|NotImplementedError|lorem ipsum|"
    r"your[\s_-]*api[\s_-]*key|insert[\s_-]*api[\s_-]*key|replace[\s_-]*me)\b",
    re.IGNORECASE,
)


def _has_test_or_verification(paths: set[str]) -> bool:
    for path in paths:
        name = PurePosixPath(path).name.lower()
        if name.startswith("test_") or ".test." in name or ".spec." in name:
            return True
        if name in {"verify.sh", "verify.ps1", "verify.py"}:
            return True
        if path.startswith(("tests/", "test/")) and name.endswith((".py", ".js", ".jsx", ".ts", ".tsx", ".sol", ".rs", ".cs", ".c", ".cc", ".cpp", ".cxx", ".sh", ".bash", ".ps1")):
            return True
        if path.startswith("scripts/") and name.startswith(("verify.", "check.", "test.")):
            return True
    return False


def validate_project_document(document: CodeProjectDocument) -> list[str]:
    """Return static quality issues without importing or executing generated code."""
    issues: list[str] = []
    paths = {item.path for item in document.files}
    if "README.md" not in paths:
        issues.append("A root README.md is required.")
    if not _has_test_or_verification(paths):
        issues.append("Add at least one test file or repeatable verification script.")
    for item in document.files:
        suffix = PurePosixPath(item.path).suffix.lower()
        if not item.content.strip():
            issues.append(f"{item.path}: file is empty.")
            continue
        if _PLACEHOLDER_PATTERN.search(item.content):
            issues.append(f"{item.path}: unresolved placeholder marker detected.")
        try:
            if suffix == ".py":
                ast.parse(item.content, filename=item.path)
            elif suffix == ".json":
                json.loads(item.content)
            elif suffix == ".toml":
                tomllib.loads(item.content)
        except (SyntaxError, json.JSONDecodeError, tomllib.TOMLDecodeError) as exc:
            issues.append(f"{item.path}: invalid {suffix[1:].upper()} syntax ({exc.__class__.__name__}).")
    return issues
