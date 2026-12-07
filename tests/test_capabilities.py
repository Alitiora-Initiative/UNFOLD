from app import capabilities


def test_runner_selection_uses_source_manifest_paths():
    assert capabilities.detect_runner_profile(["Program.cs", "Sample.csproj"]) == "dotnet"
    assert capabilities.detect_runner_profile(["src/main.cpp", "CMakeLists.txt"]) == "native"
    assert capabilities.detect_runner_profile(["main.c"]) == "native"
    assert capabilities.detect_runner_profile(["path_secret_scanner.zig"]) == "zig"
    assert capabilities.detect_runner_profile(["cosine.S", "harness.c"]) == "native"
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
    assert capabilities.runner_image("zig") == "unfold-build-runner-zig:1"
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
    assert [item["id"] for item in public["runners"]] == ["default", "native", "go", "dotnet", "rust", "typescript", "solidity", "zig"]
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
    assert stacks["Rust crypto project"]["runner_profile"] == "rust"
    assert stacks["Rust crypto project"]["build_ready"] is True
    assert stacks["TypeScript cryptography project"]["runner_profile"] == "typescript"
    assert stacks["TypeScript cryptography project"]["build_ready"] is True
    assert stacks["Solidity smart contract project"]["runner_profile"] == "solidity"
    assert stacks["Solidity smart contract project"]["build_ready"] is True
    assert stacks["Ubuntu / Linux Bash CLI tool"]["build_ready"] is True
    assert stacks["React and Vite"]["build_ready"] is False
    assert stacks["Python and FastAPI"]["build_ready"] is False


def test_public_capabilities_expose_governed_polyglot_catalogue():
    public = capabilities.public_capabilities()
    catalogue = public["polyglot_catalogue"]
    assert catalogue["total_languages"] == 100
    assert catalogue["stage_counts"] == {"active": 8, "ci_pending": 2, "planned": 90}
    assert catalogue["subsystem_counts"] == {"integrated": 4, "planned": 96}
    assert len({entry["component"] for entry in catalogue["languages"]}) == 100


def test_runner_selection_fails_closed_for_mixed_toolchain_families():
    try:
        capabilities.detect_runner_profile([
            "Cargo.toml", "src/lib.rs", "foundry.toml", "src/Vault.sol"
        ])
        assert False, "A mixed Rust/Solidity project must not silently select one runner."
    except ValueError as exc:
        assert "multiple language toolchain families" in str(exc)


def test_manifest_only_toolchains_select_the_same_trusted_profile():
    assert capabilities.detect_runner_profile(["Cargo.lock"]) == "rust"
    assert capabilities.detect_runner_profile(["go.sum"]) == "go"
    assert capabilities.detect_runner_profile(["Directory.Build.props"]) == "dotnet"
    assert capabilities.detect_runner_profile(["Directory.Build.targets"]) == "dotnet"
