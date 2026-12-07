import json
from pathlib import Path
from app import capabilities


def test_runner_selection_uses_source_manifest_paths():
    assert capabilities.detect_runner_profile(["Program.cs", "Sample.csproj"]) == "dotnet"
    assert capabilities.detect_runner_profile(["src/main.cpp", "CMakeLists.txt"]) == "native"
    assert capabilities.detect_runner_profile(["main.c"]) == "native"
    assert capabilities.detect_runner_profile(["go.mod", "main.go"]) == "go"
    assert capabilities.detect_runner_profile(["Cargo.toml", "src/lib.rs"]) == "rust"
    assert capabilities.detect_runner_profile(["tsconfig.json", "src/crypto.ts"]) == "typescript"
    assert capabilities.detect_runner_profile(["foundry.toml", "src/Vault.sol"]) == "solidity"
    assert capabilities.detect_runner_profile(["app/main.py", "README.md"]) == "default"
    assert capabilities.detect_runner_profile(["scripts/run.sh"]) == "default"


def test_runner_images_are_operator_configured_and_option_safe(monkeypatch):
    assert capabilities.runner_image("native") == "unfold-build-runner-native:1"
    assert capabilities.runner_image("dotnet") == "unfold-build-runner-dotnet:1"
    assert capabilities.runner_image("go") == "unfold-build-runner-go:1"
    assert capabilities.runner_image("rust") == "unfold-build-runner-rust:1"
    assert capabilities.runner_image("typescript") == "unfold-build-runner-typescript:1"
    assert capabilities.runner_image("solidity") == "unfold-build-runner-solidity:1"
    monkeypatch.setenv("UNFOLD_BUILD_RUNNER_NATIVE_IMAGE", "--privileged")
    try:
        capabilities.runner_image("native")
        assert False, "An option-like image name must be rejected."
    except ValueError:
        pass
    try:
        capabilities.runner_image("untrusted")
        assert False, "An unregistered profile must be rejected."
    except ValueError:
        pass


def test_public_capability_registry_does_not_disclose_private_image_names(monkeypatch):
    monkeypatch.setenv("UNFOLD_BUILD_RUNNER_NATIVE_IMAGE", "internal-build-image")
    public = capabilities.public_capabilities()
    assert [item["id"] for item in public["runners"]] == ["default", "native", "go", "dotnet", "rust", "typescript", "solidity"]
    assert "project.run_checks" in str(public)
    assert "internal-build-image" not in str(public)



def test_project_stack_registry_marks_only_ready_profiles_as_build_ready():
    public = capabilities.public_capabilities()
    stacks = {item["value"]: item for item in public["project_stacks"]}
    assert stacks["C (C17) native project"]["runner_profile"] == "native"
    assert stacks["C++ (C++20) native project"]["build_ready"] is True
    assert stacks["C# / .NET 10 console application"]["runner_profile"] == "dotnet"
    assert stacks["Go 1.27 CLI application"]["runner_profile"] == "go"
    assert stacks["Go 1.27 CLI application"]["build_ready"] is True
    assert stacks["Rust 1.100.1 systems / cryptography library"]["runner_profile"] == "rust"
    assert stacks["Rust 1.100.1 systems / cryptography library"]["build_ready"] is True
    assert stacks["TypeScript 7.0.2 application"]["runner_profile"] == "typescript"
    assert stacks["TypeScript 7.0.2 application"]["build_ready"] is True
    assert stacks["Solidity 0.8.39 smart contract"]["runner_profile"] == "solidity"
    assert stacks["Solidity 0.8.39 smart contract"]["build_ready"] is True
    assert stacks["Ubuntu / Linux Bash CLI tool"]["build_ready"] is True
    assert stacks["React and Vite"]["build_ready"] is False
    assert stacks["Python and FastAPI"]["build_ready"] is False


def test_tauri_desktop_webview_has_a_nonempty_restrictive_csp():
    config_path = Path(__file__).resolve().parents[1] / "desktop/src-tauri/tauri.conf.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    csp = config["app"]["security"]["csp"]
    assert isinstance(csp, str) and csp.strip()
    assert "script-src 'self'" in csp
    assert "connect-src 'self' ipc: http://ipc.localhost" in csp
    assert "object-src 'none'" in csp
    assert "'unsafe-eval'" not in csp
    assert "https://cdn.jsdelivr.net" in csp


def test_public_capabilities_expose_governed_polyglot_catalogue():
    public = capabilities.public_capabilities()
    catalogue = public["polyglot_catalogue"]
    assert catalogue["total_languages"] == 100
    assert catalogue["stage_counts"] == {"active": 7, "ci_pending": 2, "planned": 91}
    assert catalogue["subsystem_counts"] == {"integrated": 3, "planned": 97}
    assert len({entry["component"] for entry in catalogue["languages"]}) == 100
