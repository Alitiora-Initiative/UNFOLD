"""Trusted capability registry for UNFOLD orchestration.

Only built-in, operator-approved capabilities live here. User projects and
community extension manifests can reference these identifiers but cannot
supply Docker images, shell commands, imports, or arbitrary callbacks.
"""
from pathlib import Path
import os

from app import polyglot_registry

RUNNER_PROFILES = {
    "default": {
        "image_env": "UNFOLD_BUILD_RUNNER_IMAGE",
        "default_image": "unfold-build-runner:1",
        "label": "Python, JavaScript, HTML/CSS and Bash checks",
        "limitations": [
            "No arbitrary Python or JavaScript package installation",
            "React/JSX requires a separately reviewed frontend profile",
            "Bash is syntax-checked, not launched as a background service",
        ],
    },
    "native": {
        "image_env": "UNFOLD_BUILD_RUNNER_NATIVE_IMAGE",
        "default_image": "unfold-build-runner-native:1",
        "label": "C17 and C++20 on Ubuntu 24.04 LTS",
        "limitations": [
            "Multi-file native projects need CMakeLists.txt or Makefile",
            "No network package installation or remote dependencies",
        ],
    },
    "go": {
        "image_env": "UNFOLD_BUILD_RUNNER_GO_IMAGE",
        "default_image": "unfold-build-runner-go:1",
        "label": "Go 1.27 CLI and library projects",
        "limitations": [
            "Go standard library only; external module downloads are disabled",
            "A root go.mod file is required",
        ],
    },
    "dotnet": {
        "image_env": "UNFOLD_BUILD_RUNNER_DOTNET_IMAGE",
        "default_image": "unfold-build-runner-dotnet:1",
        "label": ".NET 10 LTS SDK",
        "limitations": [
            "NuGet package downloads and unreviewed PackageReference entries are disabled",
            "The first profile targets package-free .NET console projects",
        ],
    },
    "rust": {
        "image_env": "UNFOLD_BUILD_RUNNER_RUST_IMAGE",
        "default_image": "unfold-build-runner-rust:1",
        "label": "Rust 1.100 with offline RustCrypto primitives",
        "limitations": [
            "Only the pinned sha2, sha3, ed25519-dalek and zeroize crates are pre-vendored",
            "Cargo runs offline; Git, alternate registries, custom Cargo configuration and workspaces are disabled",
            "Custom build scripts are disabled in this first reviewed profile",
        ],
    },
    "zig": {
        "image_env": "UNFOLD_BUILD_RUNNER_ZIG_IMAGE",
        "default_image": "unfold-build-runner-zig:1",
        "label": "Zig 0.14.1 native systems profile",
        "limitations": [
            "Dependency-free Zig source only; build.zig and package manifests are disabled",
            "Compilation and unit tests run offline inside the disposable worker container",
        ],
    },
    "typescript": {
        "image_env": "UNFOLD_BUILD_RUNNER_TYPESCRIPT_IMAGE",
        "default_image": "unfold-build-runner-typescript:1",
        "label": "TypeScript 7.0.2 on Node.js 26 LTS",
        "limitations": [
            "Dependency-free .ts projects only; npm packages and React/JSX are not installed",
            "The browser-compatible Web Crypto API is available for hashing and signing tests",
        ],
    },
    "solidity": {
        "image_env": "UNFOLD_BUILD_RUNNER_SOLIDITY_IMAGE",
        "default_image": "unfold-build-runner-solidity:1",
        "label": "Solidity 0.8.39 with Foundry 1.10.1",
        "limitations": [
            "Forge builds and local EVM tests are offline; external Solidity libraries are disabled",
            "No RPC, chain fork, deployment, wallet signing or transaction broadcasting",
            "Foundry FFI and project filesystem permissions are disabled",
        ],
    },
}

PROJECT_STACKS = [
    {
        "value": "Vanilla HTML, CSS and JavaScript",
        "label": "Web app — HTML, CSS and JavaScript",
        "runner_profile": "default",
        "build_ready": True,
        "description": "Static browser projects, dependency-free JavaScript, HTML and CSS checks.",
    },
    {
        "value": "Python CLI tool",
        "label": "Python CLI tool",
        "runner_profile": "default",
        "build_ready": True,
        "description": "Python syntax and standard-library unittest. External Python packages are currently disabled.",
    },
    {
        "value": "C (C17) native project",
        "label": "C — C17 (Ubuntu/GCC)",
        "runner_profile": "native",
        "build_ready": True,
        "description": "Single-file C, or multi-file projects with CMake or Make. Compiles and runs inside the isolated Ubuntu container.",
    },
    {
        "value": "C++ (C++20) native project",
        "label": "C++ — C++20 (Ubuntu/G++)",
        "runner_profile": "native",
        "build_ready": True,
        "description": "Single-file C++, or multi-file projects with CMake or Make. CTest and Make test targets are supported.",
    },
    {
        "value": "Go 1.27 CLI application",
        "label": "Go — 1.27 CLI and services",
        "runner_profile": "go",
        "build_ready": True,
        "description": "Go test/build and console execution using the standard library; external modules are disabled in the offline profile.",
    },
    {
        "value": "C# / .NET 10 console application",
        "label": "C# — .NET 10 console application",
        "runner_profile": "dotnet",
        "build_ready": True,
        "description": "Package-free .NET 10 console projects. NuGet package downloads are currently disabled.",
    },
    {
        "value": "Rust crypto project",
        "label": "Rust — cryptography and systems",
        "runner_profile": "rust",
        "build_ready": True,
        "description": "Rust 1.100 with offline SHA-2, Keccak/SHA-3, Ed25519 verification and zeroize crates; cargo test, build, format and Clippy run in Ubuntu.",
    },
    {
        "value": "Zig systems utility",
        "label": "Zig — secure path and secret scanner",
        "runner_profile": "zig",
        "build_ready": True,
        "description": "Zig 0.14.1 compiles dependency-free systems utilities, runs unit tests and executes a deterministic self-test in a network-disabled container.",
    },
    {
        "value": "TypeScript cryptography project",
        "label": "TypeScript — Web Crypto",
        "runner_profile": "typescript",
        "build_ready": True,
        "description": "Strict TypeScript compilation on Node.js 26 with built-in Web Crypto hash and signature tests; npm package downloads are disabled.",
    },
    {
        "value": "Solidity smart contract project",
        "label": "Solidity — smart contracts and Foundry",
        "runner_profile": "solidity",
        "build_ready": True,
        "description": "Solidity 0.8.39 contracts compiled and tested with Foundry 1.10.1 in a local EVM; no RPC, deployment or broadcasts.",
    },
    {
        "value": "Ubuntu / Linux Bash CLI tool",
        "label": "Ubuntu — Linux Bash CLI tool",
        "runner_profile": "default",
        "build_ready": True,
        "description": "Bash syntax checks and explicit tests under tests/*.sh run inside the disposable Linux container.",
    },
    {
        "value": "React and Vite",
        "label": "React + Vite (generation only)",
        "runner_profile": "future-frontend",
        "build_ready": False,
        "description": "Code generation is available; dependency installation and React/Vite builds need a reviewed frontend runner.",
    },
    {
        "value": "Python and FastAPI",
        "label": "Python + FastAPI (generation only)",
        "runner_profile": "future-python-packages",
        "build_ready": False,
        "description": "Code generation is available; installing FastAPI or other external project packages needs a reviewed dependency runner.",
    },
]


COMMAND_OPERATIONS = {
    "project.run_checks": {
        "label": "Run isolated project checks",
        "required_inputs": ["project_id"],
        "status": "active",
    },
}

EXTENSION_KINDS = {
    "command": "An allow-listed operation routed through UNFOLD's command dispatcher.",
    "formula": "A bounded mathematical expression evaluated by a safe formula interpreter.",
    "template": "A validated Code Studio source template.",
    "mechanic": "A declarative event/condition/action definition; automatic execution is not enabled yet.",
}


def detect_runner_profile(source_paths: list[str]) -> str:
    """Select exactly one trusted toolchain family; mixed projects fail closed."""
    names = {Path(value).name.lower() for value in source_paths}
    suffixes = {Path(value).suffix.lower() for value in source_paths}
    candidates = set()
    if suffixes.intersection({".cs", ".csproj", ".sln", ".slnx", ".props", ".targets"}):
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
            "This build request contains multiple language toolchain families. "
            "Submit each language component as a separate Build & Verify job."
        )
    return next(iter(candidates), "default")


def runner_image(profile: str) -> str:
    settings = RUNNER_PROFILES.get(profile)
    if settings is None:
        raise ValueError("Unsupported runner profile.")
    image = os.getenv(settings["image_env"], settings["default_image"]).strip()
    if not image or len(image) > 256 or any(char.isspace() for char in image) or image.startswith("-"):
        raise ValueError("The configured runner image name is invalid.")
    return image


def public_capabilities() -> dict:
    return {
        "runners": [
            {
                "id": profile,
                "label": settings["label"],
                "limitations": list(settings["limitations"]),
                "network_access": False,
            }
            for profile, settings in RUNNER_PROFILES.items()
        ],
        "project_stacks": [dict(stack) for stack in PROJECT_STACKS],
        "commands": [{"id": key, **value} for key, value in COMMAND_OPERATIONS.items()],
        "extension_kinds": [
            {"id": key, "description": value}
            for key, value in EXTENSION_KINDS.items()
        ],
        "agent_access": {
            "protocol": "MCP Streamable HTTP",
            "endpoint": "/mcp/",
            "enabled_when": ["SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "UNFOLD_MCP_RESOURCE_URL"],
            "write_policy": "agent source writes are proposals; owner approval creates a new immutable project version",
            "terminal": "interactive Ubuntu terminal is not yet available; use isolated Build & Verify jobs",
        },
        "orchestration": {
            "build": "validate snapshot -> choose trusted profile -> run isolated checks -> record owner-scoped result",
            "extensions": "draft -> validate -> submit -> review -> publish -> install",
            "self_improvement": "source evidence -> proposal -> branch patch -> isolated tests and scans -> human approval -> staged release",
        },
        "polyglot_catalogue": polyglot_registry.public_catalogue(),
    }
