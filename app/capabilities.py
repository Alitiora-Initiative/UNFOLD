"""Trusted capability registry for UNFOLD orchestration.

Only operator-approved runner profiles live here. User projects may select
from registered languages, but cannot choose Docker images or commands.
"""
import os
from pathlib import Path

RUNNER_PROFILES = {
    "default": {
        "image_env": "UNFOLD_BUILD_RUNNER_IMAGE",
        "default_image": "unfold-build-runner:1",
        "label": "Python, JavaScript, HTML/CSS and Bash checks",
        "limitations": [
            "External Python and JavaScript package installation is disabled",
            "Bash scripts are syntax-checked; they are not started as services",
        ],
    },
    "native": {
        "image_env": "UNFOLD_BUILD_RUNNER_NATIVE_IMAGE",
        "default_image": "unfold-build-runner-native:1",
        "label": "C17 and C++20 on Ubuntu 24.04",
        "limitations": [
            "Multi-file native projects need CMakeLists.txt or Makefile",
            "Network package installation and remote dependencies are disabled",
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
            "NuGet package downloads are disabled",
            "The first profile targets package-free .NET projects",
        ],
    },
    "rust": {
        "image_env": "UNFOLD_BUILD_RUNNER_RUST_IMAGE",
        "default_image": "unfold-build-runner-rust:1",
        "label": "Rust 1.100.1 with Cargo",
        "limitations": [
            "Rust standard library projects only; third-party crates are disabled",
            "Cargo.lock is required and builds run offline with --locked",
        ],
    },
    "typescript": {
        "image_env": "UNFOLD_BUILD_RUNNER_TYPESCRIPT_IMAGE",
        "default_image": "unfold-build-runner-typescript:1",
        "label": "TypeScript 7.0.2 on Node.js 26 LTS",
        "limitations": [
            "Strict TypeScript type-checking is supported",
            "External npm packages, React and JSX require a separate reviewed dependency profile",
        ],
    },
    "solidity": {
        "image_env": "UNFOLD_BUILD_RUNNER_SOLIDITY_IMAGE",
        "default_image": "unfold-build-runner-solidity:1",
        "label": "Solidity 0.8.39 with Foundry 1.10.1",
        "limitations": [
            "Forge tests run offline; remote RPC and deployment are disabled",
            "FFI, filesystem permissions and external Solidity dependencies are disabled",
            "Projects receive no private keys, wallet signing or funded accounts",
        ],
    },
}

PROJECT_STACKS = [
    {
        "value": "Vanilla HTML, CSS and JavaScript",
        "label": "Web app — HTML, CSS and JavaScript",
        "runner_profile": "default",
        "build_ready": True,
        "description": "Static browser projects and dependency-free JavaScript, HTML and CSS checks.",
    },
    {
        "value": "Python CLI tool",
        "label": "Python CLI tool",
        "runner_profile": "default",
        "build_ready": True,
        "description": "Python syntax and standard-library unittest; external project packages are disabled.",
    },
    {
        "value": "C (C17) native project",
        "label": "C — C17 (Ubuntu/GCC)",
        "runner_profile": "native",
        "build_ready": True,
        "description": "Single-file C or multi-file projects using CMake or Make, built in isolated Ubuntu.",
    },
    {
        "value": "C++ (C++20) native project",
        "label": "C++ — C++20 (Ubuntu/G++)",
        "runner_profile": "native",
        "build_ready": True,
        "description": "Single-file C++ or multi-file CMake/Make projects, built in isolated Ubuntu.",
    },
    {
        "value": "Go 1.27 CLI application",
        "label": "Go — 1.27 CLI and services",
        "runner_profile": "go",
        "build_ready": True,
        "description": "Go test/build and CLI execution with standard-library packages only.",
    },
    {
        "value": "C# / .NET 10 console application",
        "label": "C# — .NET 10 console application",
        "runner_profile": "dotnet",
        "build_ready": True,
        "description": "Package-free .NET 10 console projects; NuGet package downloads are disabled.",
    },
    {
        "value": "Ubuntu / Linux Bash CLI tool",
        "label": "Ubuntu — Linux Bash CLI tool",
        "runner_profile": "default",
        "build_ready": True,
        "description": "Bash syntax checks and explicit tests in the disposable Linux container.",
    },
    {
        "value": "Rust 1.100.1 systems / cryptography library",
        "label": "Rust — systems and crypto foundations",
        "runner_profile": "rust",
        "build_ready": True,
        "description": "Offline Cargo test/build for standard-library Rust projects with a committed Cargo.lock.",
    },
    {
        "value": "TypeScript 7.0.2 application",
        "label": "TypeScript — Node.js 26 LTS",
        "runner_profile": "typescript",
        "build_ready": True,
        "description": "Strict TypeScript type-checking without external npm dependencies.",
    },
    {
        "value": "Solidity 0.8.39 smart contract",
        "label": "Solidity — EVM smart contracts",
        "runner_profile": "solidity",
        "build_ready": True,
        "description": "Foundry compile/tests offline with pinned Solidity 0.8.39; no deployment or wallet signing.",
    },
    {
        "value": "React and Vite",
        "label": "React + Vite (generation only)",
        "runner_profile": "future-frontend",
        "build_ready": False,
        "description": "Code generation is available; dependency installation and builds need a reviewed frontend runner.",
    },
    {
        "value": "Python and FastAPI",
        "label": "Python + FastAPI (generation only)",
        "runner_profile": "future-python-packages",
        "build_ready": False,
        "description": "Code generation is available; external Python project dependencies need a reviewed runner.",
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
    """Select a fixed runner based on validated source file names."""
    names = {Path(value).name.lower() for value in source_paths}
    suffixes = {Path(value).suffix.lower() for value in source_paths}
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
    native_names = {"cmakelists.txt", "makefile", "gnumakefile"}
    native_suffixes = {".c", ".h", ".hpp", ".hh", ".hxx", ".cpp", ".cc", ".cxx"}
    if names.intersection(native_names) or suffixes.intersection(native_suffixes):
        return "native"
    return "default"


def runner_image(profile: str) -> str:
    """Return only the operator-configured image for a registered profile."""
    settings = RUNNER_PROFILES.get(profile)
    if settings is None:
        raise ValueError("Unsupported runner profile.")
    image = os.getenv(settings["image_env"], settings["default_image"]).strip()
    if not image or len(image) > 256 or any(char.isspace() for char in image) or image.startswith("-"):
        raise ValueError("The configured runner image name is invalid.")
    return image


def public_capabilities() -> dict:
    """Return safe public capability metadata without private image names."""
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
            "terminal": "UNFL Terminal is a native PTY in an isolated Ubuntu container; remote terminal access is not enabled",
        },
        "orchestration": {
            "build": "validate snapshot -> choose trusted profile -> run isolated checks -> record owner-scoped result",
            "extensions": "draft -> validate -> submit -> review -> publish -> install",
            "self_improvement": "source evidence -> proposal -> branch patch -> isolated tests and scans -> human approval -> staged release",
        },
    }
