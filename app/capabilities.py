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
            "TypeScript and JSX require another approved profile",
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
    "dotnet": {
        "image_env": "UNFOLD_BUILD_RUNNER_DOTNET_IMAGE",
        "default_image": "unfold-build-runner-dotnet:1",
        "label": ".NET 10 LTS SDK",
        "limitations": [
            "NuGet package downloads and unreviewed PackageReference entries are disabled",
            "The first profile targets package-free .NET console projects",
        ],
    },
}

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
    names = {Path(value).name.lower() for value in source_paths}
    suffixes = {Path(value).suffix.lower() for value in source_paths}
    if suffixes.intersection({".cs", ".csproj", ".sln", ".slnx"}):
        return "dotnet"
    if names.intersection({"cmakelists.txt", "makefile", "gnumakefile"}) or suffixes.intersection(
        {".c", ".h", ".hpp", ".hh", ".hxx", ".cpp", ".cc", ".cxx"}
    ):
        return "native"
    return "default"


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
        "commands": [{"id": key, **value} for key, value in COMMAND_OPERATIONS.items()],
        "extension_kinds": [
            {"id": key, "description": value}
            for key, value in EXTENSION_KINDS.items()
        ],
        "orchestration": {
            "build": "validate snapshot -> choose trusted profile -> run isolated checks -> record owner-scoped result",
            "extensions": "draft -> validate -> submit -> review -> publish -> install",
            "self_improvement": "source evidence -> proposal -> branch patch -> isolated tests and scans -> human approval -> staged release",
        },
    }
