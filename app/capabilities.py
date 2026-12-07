"""Trusted capability registry for UNFOLD orchestration.

Only built-in, operator-approved capabilities live here. User projects and
community extension manifests can reference these identifiers but cannot
supply Docker images, shell commands, imports, or arbitrary callbacks.
"""
from pathlib import Path
import os

RUNNER_PROFILES = {
    "default": {
        "image_env": "UNFOLD_BUILD_RUNNER_IMAGE",
        "default_image": "unfold-build-runner:1",
        "label": "Python, JavaScript, HTML/CSS and Bash checks",
        "limitations": [
            "No arbitrary Python or JavaScript package installation",
            "TypeScript and JSX require the dedicated approved TypeScript profile",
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
            "TypeScript checking is supported; external npm packages and install scripts are disabled",
            "JSX/React builds and package installation need a separately reviewed dependency profile",
        ],
    },
    "solidity": {
        "image_env": "UNFOLD_BUILD_RUNNER_SOLIDITY_IMAGE",
        "default_image": "unfold-build-runner-solidity:1",
        "label": "Solidity 0.8.39 with Foundry 1.10.1",
        "limitations": [
            "Forge tests run offline inside disposable containers; remote RPC and deployment are disabled",
            "FFI, filesystem permissions and external Solidity dependencies are disabled",
            "No private keys, wallet signing or funded accounts are supplied to projects",
        ],
    },
}def detect_runner_profile(source_paths: list[str]) -> str:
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
    if names.intersection({"cmakelists.txt", "makefile", "gnumakefile"}) or suffixes.intersection(
        {".c", ".h", ".hpp", ".hh", ".hxx", ".cpp", ".cc", ".cxx"}
    ):
        return "native"
    return "default"
