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
MAX_SECONDS_PER_HEAVY_CHECK = 60
MAX_PROGRAM_SECONDS = 8
GENERATED_CACHE_PARTS = {"__pycache__", ".pytest_cache"}


def _is_generated_cache_artifact(path: Path) -> bool:
    """Ignore interpreter/test-runner caches, never actual project source."""
    return path.suffix.lower() == ".pyc" or any(
        part in GENERATED_CACHE_PARTS for part in path.parts
    )

DEFAULT_ALLOWED_SUFFIXES = {
    ".py", ".js", ".html", ".css", ".json", ".toml", ".sh",
    ".md", ".txt", ".example",
}
DEFAULT_ALLOWED_NAMES = {"dockerfile", ".gitignore"}



def emit(message: str) -> None:
    print(message, flush=True)


def _safe_source(root: Path) -> list[Path]:
    root = root.resolve(strict=True)
    files = []
    total = 0
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError("Symlinks are not allowed in a build snapshot.")
        if not path.is_file() or _is_generated_cache_artifact(path):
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
            "CARGO_HOME": os.environ.get("CARGO_HOME", "/build-tmp/cargo-home"),
            "RUSTUP_HOME": os.environ.get("RUSTUP_HOME", "/usr/local/rustup"),
            "RUSTUP_TOOLCHAIN": os.environ.get("RUSTUP_TOOLCHAIN", "1.100.1"),
            "CARGO_NET_OFFLINE": "true",
            "CARGO_INCREMENTAL": "0",
            "CARGO_TARGET_DIR": "/build-tmp/cargo-target",
            "NPM_CONFIG_OFFLINE": "true",
            "FOUNDRY_OFFLINE": "true",
            "ZIG_CACHE_DIR": "/build-tmp/zig-cache",
            "ZIG_GLOBAL_CACHE_DIR": "/build-tmp/zig-global-cache",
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


def _reject_unverified_sources(work: Path) -> None:
    """Fail closed for source-like files that have no reviewed analyzer."""
    reviewed_default = {
        ".py", ".json", ".toml", ".js", ".sh", ".html", ".css",
        ".md", ".txt", ".csv", ".example",
    }
    reviewed_profiles = {
        ".c", ".h", ".hpp", ".hh", ".hxx", ".cpp", ".cc", ".cxx",
        ".cs", ".csproj", ".sln", ".slnx", ".props", ".targets",
        ".go", ".mod", ".sum", ".rs", ".sol", ".ts", ".zig", ".s", ".asm", ".cmake", ".mk",
    }
    reviewed_names = {
        ".gitignore", "dockerfile", "makefile", "gnumakefile",
        "cmakelists.txt", "cargo.toml", "cargo.lock", "go.mod", "go.sum",
        "foundry.toml", "tsconfig.json", "directory.build.props",
        "directory.build.targets",
    }
    unsupported = sorted(
        path.relative_to(work).as_posix()
        for path in work.rglob("*")
        if path.is_file()
        and not _is_generated_cache_artifact(path)
        and (
            path.suffix.lower() not in reviewed_default | reviewed_profiles
            and path.name.lower() not in reviewed_names
            and path.name.lower() not in {".", ".."}
        )
    )
    if unsupported:
        names = ", ".join(unsupported[:8])
        more = " (and additional files)" if len(unsupported) > 8 else ""
        raise ValueError(
            "No reviewed Build & Verify analyzer is provisioned for these source/config files: "
            + names + more + ". The job was not reported as successful."
        )


def _detect_profile(root: Path) -> str:
    """Choose one trusted toolchain; never let a forced profile hide mixed source."""
    forced = os.getenv("UNFOLD_RUNNER_PROFILE", "auto").strip().lower()
    allowed = {"auto", "default", "native", "dotnet", "go", "rust", "typescript", "solidity", "zig"}
    if forced not in allowed:
        raise ValueError("Unsupported runner profile configuration.")

    files = [path for path in root.rglob("*") if path.is_file()]
    names = {path.name.lower() for path in files}
    suffixes = {path.suffix.lower() for path in files}
    candidates = set()
    if suffixes.intersection({".cs", ".csproj", ".sln", ".slnx"}) or names.intersection(
        {"directory.build.props", "directory.build.targets"}
    ):
        candidates.add("dotnet")
    if "foundry.toml" in names or ".sol" in suffixes:
        candidates.add("solidity")
    if names.intersection({"cargo.toml", "cargo.lock"}) or ".rs" in suffixes:
        candidates.add("rust")
    if ".zig" in suffixes:
        candidates.add("zig")
    if "tsconfig.json" in names or ".ts" in suffixes:
        candidates.add("typescript")
    if names.intersection({"go.mod", "go.sum"}) or ".go" in suffixes:
        candidates.add("go")
    if names.intersection({"cmakelists.txt", "makefile", "gnumakefile"}) or suffixes.intersection(
        {".c", ".h", ".hpp", ".hh", ".hxx", ".cpp", ".cc", ".cxx", ".s", ".asm"}
    ):
        candidates.add("native")
    if len(candidates) > 1:
        raise ValueError(
            "This build snapshot contains multiple language toolchain families. "
            "Run one isolated Build & Verify job per language family."
        )
    detected = next(iter(candidates), "default")
    if forced != "auto" and forced != detected:
        raise ValueError("The requested trusted runner profile does not match the source snapshot.")
    return detected


def _verify_default(work: Path) -> int:
    _check_manifest(work)
    unsupported = sorted(
        path.relative_to(work).as_posix()
        for path in work.rglob("*")
        if path.is_file()
        and path.suffix.lower() not in DEFAULT_ALLOWED_SUFFIXES
        and path.name.lower() not in DEFAULT_ALLOWED_NAMES
    )
    if unsupported:
        names = ", ".join(unsupported[:8])
        more = " (and additional files)" if len(unsupported) > 8 else ""
        raise ValueError(
            "No reviewed Build & Verify analyzer is registered for these source files: "
            + names + more + ". The job was not reported as successful."
        )
    checked = 0

    unsupported = sorted(
        path for path in work.rglob("*")
        if path.is_file() and path.suffix.lower() in {".jsx", ".tsx"}
    )
    if unsupported:
        raise ValueError(
            "JSX/TSX frontend projects need a separate React toolchain; "
            "use the TypeScript profile for dependency-free .ts projects."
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
    asm_sources = sorted(
        path for pattern in ("*.s", "*.S", "*.asm") for path in work.rglob(pattern)
    )
    makefile = next((work / name for name in ("Makefile", "makefile", "GNUmakefile") if (work / name).is_file()), None)
    if not c_sources and not cpp_sources and not asm_sources and not (work / "CMakeLists.txt").is_file() and makefile is None:
        raise ValueError("The native profile needs C/C++/assembly source files or a CMakeLists.txt file.")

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
    if asm_sources:
        if cpp_sources or not c_sources:
            raise ValueError("x86 assembly requires a C harness and the reviewed GCC ABI profile.")
        binary = Path(os.environ.get("TMPDIR", "/build-tmp")) / "unfold-native-assembly"
        _run([
            "gcc", "-std=c17", "-O2", "-Wall", "-Wextra", "-Werror",
            "-fstack-protector-strong", *[str(path) for path in c_sources],
            *[str(path) for path in asm_sources], "-lm", "-o", str(binary),
        ], work)
        emit("Running the native C/assembly harness inside the isolated container...")
        _run([str(binary)], work, timeout=MAX_PROGRAM_SECONDS)
        emit("PASS: native assembly was linked to its C ABI harness and executed.")
        return 0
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


def _verify_zig(work: Path) -> int:
    """Compile and execute a dependency-free Zig backend utility with no build scripts."""
    sources = sorted(work.rglob("*.zig"))
    if not sources:
        raise ValueError("The Zig profile requires at least one .zig source file.")
    if any(path.name in {"build.zig", "build.zig.zon"} for path in work.rglob("*") if path.is_file()):
        raise ValueError("User-defined Zig build scripts and package manifests are disabled.")
    entry = work / "src" / "main.zig"
    required_modules = [
        work / "safe_path.zig",
        work / "path_secret_scanner.zig",
    ]
    if not entry.is_file() or not all(path.is_file() for path in required_modules):
        raise ValueError(
            "The UNFOLD Zig security component requires src/main.zig, safe_path.zig "
            "and path_secret_scanner.zig."
        )
    output = Path(os.environ.get("TMPDIR", "/build-tmp")) / "unfold-zig-utility"
    emit("Running Zig unit tests with the pinned offline toolchain...")
    zig_modules = [
        "--dep", "safe_path", "--dep", "path_secret_scanner",
        "-Mroot=" + str(entry),
        "-Msafe_path=" + str(work / "safe_path.zig"),
        "-Mpath_secret_scanner=" + str(work / "path_secret_scanner.zig"),
    ]
    _run(["zig", "test", *zig_modules, "-lc", "-O", "ReleaseSafe"], work,
         timeout=MAX_SECONDS_PER_HEAVY_CHECK)
    emit("Building the Zig release executable...")
    _run(["zig", "build-exe", *zig_modules, "-lc", "-O", "ReleaseSafe",
          "-femit-bin=" + str(output)], work, timeout=MAX_SECONDS_PER_HEAVY_CHECK)
    emit("Executing the Zig utility's deterministic self-test...")
    _run([str(output), "--self-test"], work, timeout=MAX_PROGRAM_SECONDS)
    emit(f"PASS: Zig compiled {len(sources)} source file(s), ran unit tests and executed its self-test.")
    return 0


def _verify_typescript(work: Path) -> int:
    """Strictly type-check dependency-free TypeScript and run compiled tests."""
    _check_manifest(work)
    if any(path.suffix.lower() in {".tsx", ".jsx"} for path in work.rglob("*") if path.is_file()):
        raise ValueError("The TypeScript profile currently supports .ts files; React/JSX needs a separately reviewed frontend image.")
    sources = sorted(work.rglob("*.ts"))
    if not sources:
        raise ValueError("The TypeScript profile requires at least one .ts source file.")
    for path in sorted(work.rglob("*.json")):
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise RuntimeError(f"Invalid JSON in {path.relative_to(work)}: {exc}") from exc

    output = Path(os.environ.get("TMPDIR", "/build-tmp")) / "unfold-typescript-output"
    output.mkdir(parents=True, exist_ok=True)
    emit("Type-checking TypeScript with strict mode and the ES2022/Web Crypto libraries...")
    _run([
        "tsc", "--strict", "--noEmitOnError", "--target", "ES2022",
        "--module", "commonjs", "--moduleResolution", "node",
        "--lib", "ES2022,DOM", "--skipLibCheck",
        "--rootDir", str(work), "--outDir", str(output),
        *[str(path) for path in sources],
    ], work)
    test_sources = [
        path for path in sources
        if path.name.endswith((".test.ts", ".spec.ts"))
    ]
    if len(test_sources) > 8:
        raise ValueError("The TypeScript profile supports at most eight runnable test files.")
    for source in test_sources:
        compiled = output / source.relative_to(work).with_suffix(".js")
        if not compiled.is_file():
            raise RuntimeError(f"Compiled TypeScript test was not found: {source.relative_to(work)}")
        emit(f"Running TypeScript test: {source.relative_to(work)}")
        _run(["node", str(compiled)], work, timeout=MAX_PROGRAM_SECONDS)
    emit(f"PASS: TypeScript strict compilation completed; {len(test_sources)} test file(s) executed offline.")
    return 0


_RUST_CRYPTO_DEPENDENCIES = {
    "sha2": "0.11.3",
    "sha3": "0.12.0",
    "ed25519-dalek": "3.0.0",
    "zeroize": "1.9.1",
}


def _verify_rust(work: Path) -> int:
    """Build Rust projects with a small, pinned and pre-vendored crypto set."""
    manifest = work / "Cargo.toml"
    if not manifest.is_file():
        raise ValueError("The Rust profile requires a root Cargo.toml file.")
    if any(work.rglob("Cargo.toml")) and len(list(work.rglob("Cargo.toml"))) > 1:
        raise ValueError("Rust workspaces and nested crates are not enabled in this first offline profile.")
    data = tomllib.loads(manifest.read_text(encoding="utf-8"))
    if "workspace" in data or "patch" in data or "replace" in data or "target" in data:
        raise ValueError("Rust workspaces, target-specific dependencies and Cargo patch/replace sections are not enabled.")
    if any((work / name).exists() for name in (".cargo/config", ".cargo/config.toml")):
        raise ValueError("Project Cargo configuration is disabled; UNFOLD supplies the trusted offline vendor configuration.")
    if (work / "build.rs").exists():
        raise ValueError("Custom Rust build scripts are disabled in the first reviewed crypto profile.")

    for section_name in ("dependencies", "dev-dependencies"):
        table = data.get(section_name, {})
        if not isinstance(table, dict):
            raise ValueError(f"{section_name} must be a TOML table.")
        for name, spec in table.items():
            expected = _RUST_CRYPTO_DEPENDENCIES.get(name)
            if expected is None:
                raise ValueError(f"Rust dependency '{name}' is not in UNFOLD's reviewed offline crypto allowlist.")
            if not isinstance(spec, str):
                raise ValueError(
                    f"Rust dependency '{name}' must use a plain exact-version string; "
                    "custom features and dependency overrides are disabled."
                )
            if spec != "=" + expected:
                raise ValueError(f"Rust dependency '{name}' must be pinned to exactly {expected}.")

    package_settings = data.get("package", {})
    if not isinstance(package_settings, dict):
        raise ValueError("Rust package settings must be a TOML table.")
    if package_settings.get("build") not in (None, False):
        raise ValueError("Custom Rust build scripts are disabled in the first reviewed crypto profile.")
    if data.get("build-dependencies"):
        raise ValueError("External or custom build dependencies are disabled in the Rust profile.")
    cargo_home = Path(os.environ.get("TMPDIR", "/build-tmp")) / "cargo-home"
    cargo_home.mkdir(parents=True, exist_ok=True)
    vendor_config = Path("/opt/unfold-cargo-home/config.toml")
    vendor_index = Path("/opt/unfold-cargo-home/registry/index")
    if not vendor_config.is_file() or not vendor_index.is_dir():
        raise RuntimeError("The trusted Rust vendor configuration or local Cargo index is missing from this runner image.")
    shutil.copyfile(vendor_config, cargo_home / "config.toml")
    shutil.copytree(
        vendor_index,
        cargo_home / "registry" / "index",
        dirs_exist_ok=True,
    )

    lock = work / "Cargo.lock"
    if lock.is_file():
        lock_data = tomllib.loads(lock.read_text(encoding="utf-8"))
        for package in lock_data.get("package", []):
            source = package.get("source")
            if source and source != "registry+https://github.com/rust-lang/crates.io-index":
                raise ValueError("Git, path and alternate-registry packages are not permitted in Cargo.lock.")
    else:
        emit("Generating a lockfile from the runner's local vendor directory (offline)...")
        _run(["cargo", "generate-lockfile", "--offline"], work)

    emit("Normalizing Rust source formatting in the isolated workspace...")
    _run(["cargo", "fmt", "--all"], work)
    emit("Checking normalized Rust source formatting...")
    _run(["cargo", "fmt", "--all", "--", "--check"], work)
    emit("Running Rust tests with the pinned crypto crate vendor set...")
    _run(["cargo", "test", "--locked", "--offline", "--all-targets", "--release"], work, timeout=MAX_SECONDS_PER_HEAVY_CHECK)
    emit("Building the Rust release target...")
    _run(["cargo", "build", "--locked", "--offline", "--release"], work, timeout=MAX_SECONDS_PER_HEAVY_CHECK)
    emit("Running Rust Clippy...")
    _run(["cargo", "clippy", "--locked", "--offline", "--all-targets", "--", "-D", "warnings"], work, timeout=MAX_SECONDS_PER_HEAVY_CHECK)
    emit("PASS: Rust formatting, offline tests, release build and Clippy completed.")
    return 0


def _verify_solidity(work: Path) -> int:
    """Compile and execute local Solidity/Foundry tests without RPC or installs."""
    contracts = sorted(work.rglob("*.sol"))
    if not contracts:
        raise ValueError("The Solidity profile requires at least one .sol file.")
    config = work / "foundry.toml"
    if not config.is_file():
        raise ValueError("The Solidity profile requires a foundry.toml file.")
    data = tomllib.loads(config.read_text(encoding="utf-8"))
    profile = data.get("profile", {}).get("default", {})
    allowed = {
        "src", "test", "script", "out", "cache_path", "libs",
        "solc_version", "auto_detect_solc", "optimizer", "optimizer_runs",
        "evm_version", "bytecode_hash", "cbor_metadata", "ffi",
        "fs_permissions", "via_ir", "gas_reports",
    }
    profiles = data.get("profile", {})
    if not isinstance(profiles, dict) or set(profiles) - {"default"}:
        raise ValueError("Only the default Foundry profile is supported in isolated builds.")
    if set(data) - {"profile"}:
        raise ValueError("Only the [profile.default] Foundry configuration section is permitted.")
    unknown = set(profile) - allowed
    if unknown:
        raise ValueError("Unsupported Foundry settings: " + ", ".join(sorted(unknown)))
    for key in ("src", "test", "script", "out", "cache_path"):
        configured_path = profile.get(key)
        if configured_path is None:
            continue
        if (
            not isinstance(configured_path, str)
            or not configured_path
            or Path(configured_path).is_absolute()
            or ".." in Path(configured_path).parts
        ):
            raise ValueError(f"Foundry {key} path must stay inside the project workspace.")
        resolved_path = (work / configured_path).resolve()
        if work.resolve() not in resolved_path.parents and resolved_path != work.resolve():
            raise ValueError(f"Foundry {key} path escaped the project workspace.")
    if profile.get("ffi", False) or profile.get("fs_permissions", []) not in ([], None):
        raise ValueError("Foundry FFI and filesystem permissions are disabled in isolated jobs.")
    if profile.get("libs", []) not in ([], None) or profile.get("remappings", []) not in ([], None):
        raise ValueError("External Solidity libraries and remappings are disabled in this offline profile.")
    if profile.get("solc_version") not in (None, "0.8.39"):
        raise ValueError("This runner pins Solidity compiler 0.8.39.")
    if profile.get("auto_detect_solc", False):
        raise ValueError("Solidity compiler auto-download is disabled; UNFOLD supplies solc 0.8.39.")
    for section in ("rpc_endpoints", "etherscan", "rpc_storage_caching"):
        if section in data:
            raise ValueError(f"Foundry [{section}] configuration is not allowed in isolated offline builds.")

    for path in contracts:
        content = path.read_text(encoding="utf-8")
        for match in re.finditer(r'(?m)^\s*import\s+(?:[^;]*?\s+from\s+)?["\']([^"\']+)["\']\s*;', content):
            imported = match.group(1)
            if not imported.startswith("."):
                raise ValueError(f"Only relative local Solidity imports are allowed; found '{imported}'.")
            resolved = (path.parent / imported).resolve()
            if work.resolve() not in resolved.parents:
                raise ValueError("A Solidity import escaped the project workspace.")

    root = Path(work).resolve()
    out = Path(os.environ.get("TMPDIR", "/build-tmp")) / "unfold-solidity-out"
    cache = Path(os.environ.get("TMPDIR", "/build-tmp")) / "unfold-solidity-cache"
    out.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    compiler = "/usr/local/bin/solc"
    emit("Compiling Solidity contracts with pinned solc 0.8.39 and no network access...")
    _run([
        "forge", "build", "--offline", "--use", compiler,
        "--root", str(root), "--out", str(out), "--cache-path", str(cache),
    ], work, timeout=MAX_SECONDS_PER_CHECK)
    test_sources = list((root / str(profile.get("test", "test"))).rglob("*.t.sol")) if (root / str(profile.get("test", "test"))).is_dir() else []
    if test_sources:
        emit("Running Foundry Solidity tests in the local EVM (no RPC or broadcasts)...")
        _run([
            "forge", "test", "--offline", "--use", compiler,
            "--root", str(root), "--out", str(out), "--cache-path", str(cache),
        ], work, timeout=MAX_SECONDS_PER_HEAVY_CHECK)
    emit(f"PASS: {len(contracts)} Solidity source file(s) compiled; {len(test_sources)} local test file(s) checked.")
    return 0


def verify(source: Path) -> int:
    root = source.resolve(strict=True)
    source_files = _safe_source(root)
    work = Path(tempfile.gettempdir()) / "unfold-project"
    if work.exists():
        shutil.rmtree(work)
    shutil.copytree(
        root,
        work,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
    )
    _reject_unverified_sources(work)
    profile = _detect_profile(work)
    emit("UNFOLD runner profile: " + profile)
    if profile == "native":
        return _verify_native(work)
    if profile == "dotnet":
        return _verify_dotnet(work)
    if profile == "go":
        return _verify_go(work)
    if profile == "rust":
        return _verify_rust(work)
    if profile == "zig":
        return _verify_zig(work)
    if profile == "typescript":
        return _verify_typescript(work)
    if profile == "solidity":
        return _verify_solidity(work)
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
