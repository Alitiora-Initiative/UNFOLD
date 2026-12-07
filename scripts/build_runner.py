"""Bounded, offline verifier for UNFOLD's isolated language profiles.

The worker copies validated project snapshots into container tmpfs. This program
never downloads packages. C/C++ and C# programs may be compiled and executed
only inside their disposable, resource-limited Docker container.
"""
import ast
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib
import xml.etree.ElementTree as ET

MAX_FILES = 24
MAX_BYTES = 220_000
MAX_OUTPUT = 16_000
MAX_SECONDS_PER_CHECK = 25
MAX_PROGRAM_SECONDS = 8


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


def _run(args: list[str], cwd: Path, *, timeout: int = MAX_SECONDS_PER_CHECK) -> str:
    result = subprocess.run(
        args,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        timeout=timeout,
        check=False,
        env={
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": os.environ.get("HOME", "/sandbox-tmp"),
            "TMPDIR": os.environ.get("TMPDIR", "/build-tmp"),
            "DOTNET_CLI_HOME": os.environ.get("DOTNET_CLI_HOME", "/sandbox-tmp/dotnet"),
            "DOTNET_NOLOGO": "1",
            "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
            "DOTNET_SKIP_FIRST_TIME_EXPERIENCE": "1",
            "NUGET_PACKAGES": "/build-tmp/nuget-packages",
            "NUGET_XMLDOC_MODE": "skip",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUNBUFFERED": "1",
            "NODE_OPTIONS": "--max-old-space-size=128",
            "GOPROXY": "off",
            "GOSUMDB": "off",
            "GOTOOLCHAIN": "local",
            "GOWORK": "off",
            "GOFLAGS": "-mod=readonly",
            "GOCACHE": "/build-tmp/go-cache",
            "GOMODCACHE": "/build-tmp/go-mod",
            "CARGO_NET_OFFLINE": "true",
            "CARGO_HOME": os.environ.get("CARGO_HOME", "/build-tmp/cargo"),
            "CARGO_TARGET_DIR": os.environ.get("CARGO_TARGET_DIR", "/build-tmp/cargo-target"),
            "CARGO_TERM_COLOR": "never",
            "FOUNDRY_OFFLINE": "true",
            "FOUNDRY_DISABLE_NIGHTLY_WARNING": "1",
            "XDG_CACHE_HOME": os.environ.get("XDG_CACHE_HOME", "/build-tmp/cache"),
        },
    )
    output = (result.stdout or "")[-MAX_OUTPUT:]
    if output:
        emit(output.rstrip())
    if result.returncode != 0:
        raise RuntimeError("Check failed: " + " ".join(args))
    return output


def _check_manifest(root: Path) -> None:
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


def _detect_profile(root: Path) -> str:
    forced = os.getenv("UNFOLD_RUNNER_PROFILE", "auto").strip().lower()
    if forced in {"default", "native", "dotnet", "go", "rust", "typescript", "solidity"}:
        return forced
    if forced != "auto":
        raise ValueError("Unsupported runner profile configuration.")
    files = [path for path in root.rglob("*") if path.is_file()]
    names = {path.name.lower() for path in files}
    suffixes = {path.suffix.lower() for path in files}
    if ".sol" in suffixes:
        return "solidity"
    if "cargo.toml" in names or "cargo.lock" in names or ".rs" in suffixes:
        return "rust"
    if suffixes.intersection({".ts", ".mts", ".cts"}):
        return "typescript"
    if suffixes.intersection({".cs", ".csproj", ".sln", ".slnx"}):
        return "dotnet"
    if "go.mod" in names or ".go" in suffixes:
        return "go"
    if names.intersection({"cmakelists.txt", "makefile", "gnumakefile"}) or suffixes.intersection(
        {".c", ".h", ".hpp", ".hh", ".hxx", ".cpp", ".cc", ".cxx"}
    ):
        return "native"
    return "default"

def _verify_default(work: Path) -> int:
    _check_manifest(work)
    checked = 0

    unsupported = sorted(
        path for path in work.rglob("*")
        if path.is_file() and path.suffix.lower() in {".jsx", ".ts", ".tsx"}
    )
    if unsupported:
        raise ValueError(
            "TypeScript/JSX projects need a reviewed frontend toolchain; "
            "this profile verifies Python and dependency-free JavaScript only."
        )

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
    for path in sorted(work.rglob("*.sh")):
        _run(["bash", "-n", str(path)], work)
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

    for path in sorted(work.rglob("*.css")):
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


def _verify_native(work: Path) -> int:
    c_sources = sorted(work.rglob("*.c"))
    cpp_sources = sorted(
        path for pattern in ("*.cc", "*.cpp", "*.cxx") for path in work.rglob(pattern)
    )
    makefile = next((work / name for name in ("Makefile", "makefile", "GNUmakefile") if (work / name).is_file()), None)
    if not c_sources and not cpp_sources and not (work / "CMakeLists.txt").is_file() and makefile is None:
        raise ValueError("The native profile needs C/C++ source files or a CMakeLists.txt file.")

    cmake = work / "CMakeLists.txt"
    if cmake.is_file():
        build_dir = Path(os.environ.get("TMPDIR", "/build-tmp")) / "native-build"
        emit("Configuring the C/C++ project with CMake and Ninja (offline mode)...")
        _run([
            "cmake", "-S", str(work), "-B", str(build_dir), "-G", "Ninja",
            "-DCMAKE_BUILD_TYPE=Release",
            "-DFETCHCONTENT_FULLY_DISCONNECTED=ON",
            "-DCMAKE_FIND_USE_PACKAGE_REGISTRY=OFF",
            "-DCMAKE_FIND_USE_SYSTEM_PACKAGE_REGISTRY=OFF",
        ], work)
        _run(["cmake", "--build", str(build_dir), "--parallel", "2"], work)
        test_file = build_dir / "CTestTestfile.cmake"
        if test_file.is_file():
            _run(["ctest", "--test-dir", str(build_dir), "--output-on-failure", "--timeout", "8"], work)
            emit("PASS: CMake build and configured CTest suite completed.")
        else:
            emit("PASS: CMake build completed; project did not define CTest tests.")
        return 0

    if makefile is not None:
        emit("Building the native project with its Makefile (offline mode)...")
        _run(["make", "--no-print-directory", "--jobs=2"], work)
        make_text = makefile.read_text(encoding="utf-8", errors="replace")
        test_target = re.search(r"(?m)^(test|check)\s*:", make_text)
        if test_target:
            _run(["make", "--no-print-directory", test_target.group(1)], work)
            emit("PASS: Makefile build and test target completed.")
        else:
            emit("PASS: Makefile build completed; no test/check target was declared.")
        return 0

    if c_sources and cpp_sources:
        raise ValueError("Mixed C and C++ sources need a CMakeLists.txt build definition.")
    sources = c_sources or cpp_sources
    if len(sources) != 1:
        raise ValueError(
            "A multi-file native project needs a CMakeLists.txt or Makefile. "
            "Single-file C and C++ programs are supported directly."
        )

    binary = Path(os.environ.get("TMPDIR", "/build-tmp")) / "unfold-native-program"
    compiler = "gcc" if c_sources else "g++"
    standard = "-std=c17" if c_sources else "-std=c++20"
    emit(f"Compiling {sources[0].relative_to(work)} with {compiler}...")
    _run([
        compiler, standard, "-O2", "-Wall", "-Wextra", "-Werror",
        "-fstack-protector-strong", str(sources[0]), "-o", str(binary),
    ], work)
    emit("Running the compiled program inside the isolated container...")
    _run([str(binary)], work, timeout=MAX_PROGRAM_SECONDS)
    emit("PASS: native source compiled and the program exited successfully.")
    return 0



def _verify_go(work: Path) -> int:
    """Build and test Go projects without network/module downloads."""
    module_file = work / "go.mod"
    if not module_file.is_file():
        raise ValueError("The Go profile requires a root go.mod file.")
    module_lines = []
    for raw_line in module_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.split("//", 1)[0].strip()
        if not line:
            continue
        if line.startswith(("module ", "go ", "toolchain ")):
            module_lines.append(line)
            continue
        raise ValueError("Go dependencies and advanced module directives are disabled in this offline profile.")
    if not any(line.startswith("module ") for line in module_lines):
        raise ValueError("go.mod must declare one module path.")
    if not any(line.startswith("go ") for line in module_lines):
        raise ValueError("go.mod must declare a Go language version.")
    go_sum = work / "go.sum"
    if go_sum.exists() and go_sum.read_text(encoding="utf-8").strip():
        raise ValueError("go.sum entries indicate external modules; dependency restore is disabled.")
    if (work / "vendor").exists():
        raise ValueError("Vendored dependencies are not accepted by the offline Go profile.")
    emit("Running Go tests with module downloads disabled...")
    _run(["go", "test", "-mod=readonly", "./..."], work, timeout=MAX_SECONDS_PER_CHECK)
    emit("Building Go packages with module downloads disabled...")
    _run(["go", "build", "-mod=readonly", "./..."], work, timeout=MAX_SECONDS_PER_CHECK)
    main_file = work / "main.go"
    if main_file.is_file() and re.search(r"(?m)^\s*package\s+main\s*(?://.*)?$", main_file.read_text(encoding="utf-8")):
        binary = Path(os.environ.get("TMPDIR", "/build-tmp")) / "unfold-go-program"
        _run(["go", "build", "-mod=readonly", "-o", str(binary), "."], work)
        _run([str(binary)], work, timeout=MAX_PROGRAM_SECONDS)
    emit("PASS: Go build and test checks completed offline. No packages were downloaded.")
    return 0


def _verify_dotnet(work: Path) -> int:
    projects = sorted(work.rglob("*.csproj"))
    solutions = sorted([*work.rglob("*.sln"), *work.rglob("*.slnx")])
    if not projects:
        raise ValueError("The .NET profile requires at least one .csproj project file.")
    if len(projects) > 1 and not solutions:
        raise ValueError("Multiple .NET projects need a .sln or .slnx solution file.")

    for project in projects:
        try:
            root = ET.parse(project).getroot()
        except ET.ParseError as exc:
            raise ValueError(f"Invalid XML in {project.relative_to(work)}: {exc}") from exc
        forbidden = {"PackageReference", "PackageVersion", "PackageDownload", "RestoreSources"}
        found = [element.tag.rsplit("}", 1)[-1] for element in root.iter()]
        if forbidden.intersection(found):
            raise ValueError(
                "External NuGet package references are disabled in the offline .NET profile. "
                "A reviewed package-lock and prebuilt dependency image is required."
            )

    for props in list(work.rglob("*.props")) + list(work.rglob("*.targets")):
        try:
            root = ET.parse(props).getroot()
        except ET.ParseError as exc:
            raise ValueError(f"Invalid XML in {props.relative_to(work)}: {exc}") from exc
        if any(
            element.tag.rsplit("}", 1)[-1] in {
                "PackageReference", "PackageVersion", "PackageDownload", "RestoreSources"
            }
            for element in root.iter()
        ):
            raise ValueError("NuGet package declarations in imported build files are not supported.")
    if (work / "packages.config").exists():
        raise ValueError("packages.config dependency restore is disabled in the offline .NET profile.")

    target = solutions[0] if solutions else projects[0]
    feed = Path(os.environ.get("TMPDIR", "/build-tmp")) / "empty-nuget-feed"
    feed.mkdir(parents=True, exist_ok=True)
    emit("Restoring .NET framework references from the local SDK only...")
    _run([
        "dotnet", "restore", str(target), "--source", str(feed),
        "--ignore-failed-sources", "-p:NuGetAudit=false",
    ], work, timeout=MAX_SECONDS_PER_CHECK)
    emit("Building the .NET project with the .NET 10 SDK...")
    _run([
        "dotnet", "build", str(target), "--no-restore",
        "--configuration", "Release", "-p:NuGetAudit=false",
    ], work, timeout=MAX_SECONDS_PER_CHECK)

    executable_projects = []
    for project in projects:
        try:
            root = ET.parse(project).getroot()
        except ET.ParseError:
            continue
        output_types = [
            (element.text or "").strip().lower()
            for element in root.iter()
            if element.tag.rsplit("}", 1)[-1] == "OutputType"
        ]
        if output_types and output_types[-1] == "exe":
            executable_projects.append(project)

    if len(executable_projects) == 1:
        emit("Running the compiled .NET console application inside the isolated container...")
        _run([
            "dotnet", "run", "--no-build", "--no-restore",
            "--configuration", "Release", "--project", str(executable_projects[0]),
        ], work, timeout=MAX_PROGRAM_SECONDS)
        emit("PASS: .NET project built and its console application exited successfully.")
    else:
        emit("PASS: .NET project build completed; no single console entry project was selected for execution.")
    return 0


def _verify_typescript(work: Path) -> int:
    """Strictly type-check TypeScript projects using the pinned local compiler."""
    _check_manifest(work)
    unsupported = sorted(
        path.relative_to(work).as_posix()
        for path in work.rglob("*")
        if path.is_file() and path.suffix.lower() in {".tsx", ".jsx", ".js"}
    )
    if unsupported:
        raise ValueError(
            "The TypeScript profile checks .ts/.mts/.cts files only. "
            "JSX and mixed JavaScript builds need a separately reviewed frontend profile."
        )
    sources = sorted(
        path for suffix in ("*.ts", "*.mts", "*.cts")
        for path in work.rglob(suffix)
    )
    if not sources:
        raise ValueError("The TypeScript profile requires at least one .ts, .mts or .cts source file.")
    if any(path.name in {"tsconfig.json"} for path in work.rglob("*.json")):
        config = json.loads((work / "tsconfig.json").read_text(encoding="utf-8")) if (work / "tsconfig.json").is_file() else {}
        compiler_options = config.get("compilerOptions", {}) if isinstance(config, dict) else {}
        if compiler_options.get("plugins") or compiler_options.get("paths"):
            raise ValueError("TypeScript plugins and custom path aliases are disabled in the offline profile.")
    arguments = [
        "tsc", "--noEmit", "--strict", "--target", "ES2022",
        "--module", "NodeNext", "--moduleResolution", "NodeNext",
        "--lib", "ES2022,DOM", "--skipLibCheck",
    ]
    if (work / "tsconfig.json").is_file():
        arguments += ["--project", str(work / "tsconfig.json")]
    else:
        arguments += [str(path) for path in sources]
    _run(arguments, work, timeout=MAX_SECONDS_PER_CHECK)
    emit(f"PASS: TypeScript 7 offline type-check completed for {len(sources)} source files.")
    return 0


def _verify_rust(work: Path) -> int:
    """Test and build a Rust crate using only std and a committed lockfile."""
    manifest = work / "Cargo.toml"
    lockfile = work / "Cargo.lock"
    if not manifest.is_file() or not lockfile.is_file():
        raise ValueError("Rust projects require both Cargo.toml and a committed Cargo.lock.")
    data = tomllib.loads(manifest.read_text(encoding="utf-8"))
    package = data.get("package")
    if not isinstance(package, dict) or not package.get("name") or not package.get("version"):
        raise ValueError("Cargo.toml must define one root package with a name and version.")
    for key in ("dependencies", "dev-dependencies", "build-dependencies"):
        if data.get(key):
            raise ValueError("Third-party Rust crates are disabled in this offline profile.")
    for target_settings in data.get("target", {}).values():
        if any(target_settings.get(key) for key in ("dependencies", "dev-dependencies", "build-dependencies")):
            raise ValueError("Target-specific external Rust crates are disabled.")
    if data.get("workspace"):
        raise ValueError("Multi-package Cargo workspaces are not enabled in this first offline profile.")
    lock = tomllib.loads(lockfile.read_text(encoding="utf-8"))
    packages = lock.get("package", [])
    if len(packages) != 1 or packages[0].get("name") != package["name"] or packages[0].get("version") != package["version"]:
        raise ValueError("Cargo.lock must contain only the matching root package; external crates are not allowed.")
    cargo_args = ["--offline", "--locked", "--manifest-path", str(manifest)]
    _run(["cargo", "test", *cargo_args], work, timeout=MAX_SECONDS_PER_CHECK)
    _run(["cargo", "build", *cargo_args, "--release"], work, timeout=MAX_SECONDS_PER_CHECK)
    if (work / "src" / "main.rs").is_file():
        executable = Path(os.environ.get("TMPDIR", "/build-tmp")) / package["name"]
        built = Path(os.environ.get("CARGO_TARGET_DIR", "/build-tmp/cargo-target")) / "release" / package["name"]
        if built.is_file():
            _run([str(built)], work, timeout=MAX_PROGRAM_SECONDS)
    emit("PASS: Rust Cargo tests and offline release build completed without downloading crates.")
    return 0


def _verify_solidity(work: Path) -> int:
    """Compile and run local EVM contract tests without RPC, FFI or package fetches."""
    config_path = work / "foundry.toml"
    if not config_path.is_file():
        raise ValueError("Solidity projects require a foundry.toml file.")
    config = tomllib.loads(config_path.read_text(encoding="utf-8"))
    settings = config.get("profile", {}).get("default", {})
    if settings.get("solc_version") != "0.8.39":
        raise ValueError("Solidity projects must pin solc_version = 0.8.39.")
    if settings.get("ffi", False):
        raise ValueError("Foundry FFI is disabled in the isolated Solidity profile.")
    if settings.get("fs_permissions", []):
        raise ValueError("Foundry filesystem permissions are disabled in the isolated Solidity profile.")
    if config.get("dependencies"):
        raise ValueError("External Foundry dependencies are disabled in the offline Solidity profile.")
    if config.get("rpc_endpoints"):
        raise ValueError("RPC endpoints are disabled in the isolated Solidity profile.")
    solc_output = _run(["solc", "--version"], work)
    if "0.8.39" not in solc_output:
        raise ValueError("The trusted Solidity compiler is not version 0.8.39.")
    output_dir = str(Path(os.environ.get("TMPDIR", "/build-tmp")) / "foundry-out")
    cache_dir = str(Path(os.environ.get("TMPDIR", "/build-tmp")) / "foundry-cache")
    _run([
        "forge", "test", "--offline", "--use", "/usr/local/bin/solc",
        "--force", "--out", output_dir, "--cache-path", cache_dir,
    ], work, timeout=MAX_SECONDS_PER_CHECK)
    emit("PASS: Solidity contracts compiled and local Forge tests completed offline. No wallet or RPC was used.")
    return 0

def verify(source: Path) -> int:
    root = source.resolve(strict=True)
    source_files = _safe_source(root)
    work = Path(tempfile.gettempdir()) / "unfold-project"
    if work.exists():
        shutil.rmtree(work)
    shutil.copytree(root, work)
    profile = _detect_profile(work)
    emit("UNFOLD runner profile: " + profile)
    if profile == "solidity":
        return _verify_solidity(work)
    if profile == "rust":
        return _verify_rust(work)
    if profile == "typescript":
        return _verify_typescript(work)
    if profile == "native":
        return _verify_native(work)
    if profile == "dotnet":
        return _verify_dotnet(work)
    if profile == "go":
        return _verify_go(work)
    return _verify_default(work)


if __name__ == "__main__":
    try:
        source_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/workspace")
        raise SystemExit(verify(source_path))
    except subprocess.TimeoutExpired:
        emit("FAIL: a check exceeded its time limit.")
        raise SystemExit(124)
    except Exception as exc:
        emit("FAIL: " + str(exc))
        raise SystemExit(1)

