"""Minimal isolated project verifier; copied into Dockerfile.build-runner.

The source mount is read-only. Files are copied into a bounded container tmpfs
before tests run. No package manager, dependency installation, network or
application server is invoked.
"""
import ast
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib


MAX_FILES = 24
MAX_BYTES = 220_000
MAX_OUTPUT = 16_000
MAX_SECONDS_PER_CHECK = 25


def emit(message: str) -> None:
    print(message, flush=True)


def _safe_source(root: Path) -> list[Path]:
    root = root.resolve(strict=True)
    files = []
    total = 0
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError("Symlinks are not allowed in a build snapshot.")
        if not path.is_file():
            continue
        resolved = path.resolve(strict=True)
        if root not in resolved.parents:
            raise ValueError("A source path escaped the workspace.")
        files.append(path)
        total += path.stat().st_size
        if len(files) > MAX_FILES or total > MAX_BYTES:
            raise ValueError("The project exceeds the configured file or source-size limit.")
    return files


def _check_manifest(files: list[Path], root: Path) -> None:
    package = root / "package.json"
    if package.exists():
        data = json.loads(package.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("package.json must contain a JSON object.")
        dependencies = data.get("dependencies", {})
        dev_dependencies = data.get("devDependencies", {})
        if not isinstance(dependencies, dict) or not isinstance(dev_dependencies, dict):
            raise ValueError("package.json dependencies must be JSON objects.")
        if dependencies or dev_dependencies:
            raise ValueError(
                "External JavaScript packages are not installed by the offline runner. "
                "Use a dependency-free JavaScript project for this build profile."
            )
    requirements = root / "requirements.txt"
    if requirements.exists():
        active = [
            line.strip() for line in requirements.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        if active:
            raise ValueError(
                "Python dependencies are not installed by the offline runner. "
                "A reviewed dependency profile is required before package installation can be enabled."
            )
    pyproject = root / "pyproject.toml"
    if pyproject.exists():
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        project = data.get("project", {})
        if project.get("dependencies") or data.get("tool", {}).get("poetry", {}).get("dependencies"):
            raise ValueError("Python project dependencies require a reviewed, prebuilt runner image.")


def _run(args: list[str], cwd: Path) -> None:
    result = subprocess.run(
        args,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        timeout=MAX_SECONDS_PER_CHECK,
        check=False,
        env={
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": "/tmp",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUNBUFFERED": "1",
            "NODE_OPTIONS": "--max-old-space-size=128",
        },
    )
    output = (result.stdout or "")[-MAX_OUTPUT:]
    if output:
        emit(output.rstrip())
    if result.returncode != 0:
        raise RuntimeError("Check failed: " + " ".join(args))


def verify(source: Path) -> int:
    root = source.resolve(strict=True)
    source_files = _safe_source(root)
    work = Path(tempfile.gettempdir()) / "unfold-project"
    if work.exists():
        shutil.rmtree(work)
    shutil.copytree(root, work)
    _check_manifest(source_files, work)
    checked = 0

    unsupported = sorted(path for path in work.rglob("*") if path.is_file() and path.suffix.lower() in {".jsx", ".ts", ".tsx"})
    if unsupported:
        raise ValueError("TypeScript/JSX projects need a reviewed, prebuilt frontend toolchain; this worker currently verifies Python and dependency-free JavaScript only.")

    for path in sorted(work.rglob("*.py")):
        relative = path.relative_to(work)
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=str(relative))
        except (SyntaxError, UnicodeDecodeError) as exc:
            raise RuntimeError(f"Python syntax error in {relative}: {exc}") from exc
        checked += 1
    for path in sorted(work.rglob("*.json")):
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise RuntimeError(f"Invalid JSON in {path.relative_to(work)}: {exc}") from exc
        checked += 1
    for path in sorted(work.rglob("*.toml")):
        try:
            tomllib.loads(path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise RuntimeError(f"Invalid TOML in {path.relative_to(work)}: {exc}") from exc
        checked += 1
    for path in sorted(work.rglob("*.js")):
        _run(["node", "--check", str(path)], work)
        checked += 1

    for html in sorted(work.rglob("*.html")):
        from html.parser import HTMLParser

        class Parser(HTMLParser):
            pass

        try:
            Parser(convert_charrefs=True).feed(html.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise RuntimeError(f"HTML parse error in {html.relative_to(work)}: {exc}") from exc
        checked += 1

    css_files = sorted(work.rglob("*.css"))
    for path in css_files:
        text = path.read_text(encoding="utf-8")
        if text.count("{") != text.count("}"):
            raise RuntimeError(f"Unbalanced CSS braces in {path.relative_to(work)}.")
        checked += 1

    tests = work / "tests"
    if tests.is_dir():
        emit("Running Python unittest suite (standard library only)...")
        _run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-v"], work)
        checked += 1

    emit(f"PASS: verified {checked} source and test checks. No dependencies were installed.")
    return 0


if __name__ == "__main__":
    try:
        source_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/workspace")
        raise SystemExit(verify(source_path))
    except subprocess.TimeoutExpired:
        emit("FAIL: a check exceeded its per-command time limit.")
        raise SystemExit(124)
    except Exception as exc:
        emit("FAIL: " + str(exc))
        raise SystemExit(1)
