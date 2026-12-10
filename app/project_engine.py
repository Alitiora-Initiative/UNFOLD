"""Code Studio powered by the same configured Qwen4 model gateway."""
import json

from app import capabilities, llm_client
from app.project_environment import (
    PROJECT_DESCRIPTOR_PATH,
    ENVIRONMENT_LOCK_PATH,
    parse_project_descriptor,
    resolve_project_environment,
)
from app.project_schema import CodeProjectDocument, ProjectFile
from app.project_quality import validate_project_document


class ProjectGenerationError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


def _system_prompt() -> str:
    schema = json.dumps(CodeProjectDocument.model_json_schema(), ensure_ascii=False)
    return (
        "You are UNFOLD Code Studio, a senior software engineer and test-focused "
        "builder. Produce a complete and internally consistent project from the user's "
        "requirements. Return only JSON matching this schema: " + schema + ". "
        "Do not return markdown fences. Do not create the reserved UNFOLD files "
        + repr(PROJECT_DESCRIPTOR_PATH) + " or " + repr(ENVIRONMENT_LOCK_PATH)
        + "; the trusted backend creates and validates this metadata after source checks. "
        "For supported build-ready stacks, keep generated source to at most 23 files "
        "so the server can attach its portable project descriptor. "
        "Implement every visible control and advertised "
        "feature. Do not produce pseudo-code, fake production records, mock API "
        "responses presented as live data, dead buttons, TODO-only files, empty "
        "placeholder pages, or pretend integrations. Where a real credential, account, "
        "or external service is required, implement the real integration and document "
        "the exact environment configuration; never invent credentials or claim it "
        "has been connected. Include a root README.md and at least one meaningful automated test file or a "
        "repeatable verification script. Test fixtures must be labelled and isolated "
        "from production. Do not include secrets, private keys, or personal data. "
        "Do not generate malware, credential theft, covert access, destructive "
        "payloads, or code intended to compromise systems. Do not request that the "
        "UNFOLD backend execute generated code. Files are downloadable source only. "
        "Supported source stacks include: Python 3.11; dependency-free JavaScript; TypeScript 7 on Node.js 26 using built-in Web Crypto (plain .ts only, no npm packages or JSX); C17 or C++20 (one source file, or a CMakeLists.txt/Makefile for a multi-file project); Go 1.27 standard-library projects; C#/.NET 10 console projects using a package-free .csproj; Rust 1.100 using only the approved exact offline dependency set sha2 0.11.3, sha3 0.12.0, ed25519-dalek 3.0.0 and zeroize 1.9.1; Solidity 0.8.39 using Foundry 1.10.1 and local EVM tests; and Ubuntu/Linux Bash CLI tools. Rust projects must use a single Cargo package, exact dependency pins and no build.rs, workspaces or custom Cargo configuration. Solidity projects need foundry.toml, relative local imports and tests under test/; never configure RPC endpoints, FFI, filesystem permissions, broadcasts or deployments. Native C and C++ multi-file projects should include CMakeLists.txt and CTest tests where appropriate. .NET projects must be restorable from the local SDK without NuGet packages. Bash scripts must pass bash -n. Do not assume outbound network access or install packages during a build. Never include private keys, seed phrases or signing secrets in generated files. For every stack, provide repeatable tests or verification steps appropriate to its profile. Keep the project at most 24 files and 220 KB. Record incomplete items honestly."
    )


def _registered_profile_for_stack(stack: str) -> str | None:
    selected = next(
        (item for item in capabilities.PROJECT_STACKS if item["value"] == stack),
        None,
    )
    if not selected or not selected.get("build_ready"):
        return None
    profile = selected.get("runner_profile")
    return profile if profile in capabilities.RUNNER_PROFILES else None


def _descriptor_text(document: CodeProjectDocument, profile: str) -> str:
    # JSON string syntax is compatible with TOML basic strings for these
    # values, and json.dumps escapes quotes, backslashes and control characters.
    name = json.dumps(document.name, ensure_ascii=False)
    stack = json.dumps(document.stack, ensure_ascii=False)
    return (
        'format = "unfold.project"\n'
        'format_version = 1\n\n'
        '[project]\n'
        f'name = {name}\n'
        f'stack = {stack}\n\n'
        '[environment]\n'
        f'runner_profile = "{profile}"\n'
        'target = "linux-x86_64"\n'
        'dependency_policy = "registered-profile"\n'
    )


def _validate_runner_layout(document: CodeProjectDocument, profile: str) -> None:
    """Require the minimum source layout that the real registered runner uses."""
    paths = [item.path for item in document.files]
    root_names = {path for path in paths if "/" not in path}
    if profile == "rust":
        cargo_files = [path for path in paths if path.rsplit("/", 1)[-1].lower() == "cargo.toml"]
        if "Cargo.toml" not in root_names or cargo_files != ["Cargo.toml"]:
            raise ProjectGenerationError(
                "A build-ready Rust project needs exactly one root Cargo.toml; workspaces and nested crates are not supported.",
                status_code=422,
            )
    elif profile == "go":
        if "go.mod" not in root_names:
            raise ProjectGenerationError(
                "A build-ready Go project must include a root go.mod file.",
                status_code=422,
            )
    elif profile == "dotnet":
        projects = [path for path in paths if path.endswith(".csproj")]
        solutions = [path for path in paths if path.endswith((".sln", ".slnx"))]
        if not projects:
            raise ProjectGenerationError(
                "A build-ready .NET project must include at least one .csproj file.",
                status_code=422,
            )
        if len(projects) > 1 and not solutions:
            raise ProjectGenerationError(
                "Multiple .NET projects require a .sln or .slnx solution file.",
                status_code=422,
            )
    elif profile == "typescript":
        if not any(path.endswith(".ts") for path in paths):
            raise ProjectGenerationError(
                "A build-ready TypeScript project must include at least one .ts source file.",
                status_code=422,
            )
        if any(path.endswith((".tsx", ".jsx")) for path in paths):
            raise ProjectGenerationError(
                "The registered TypeScript runner supports plain .ts files only; JSX needs a separate frontend profile.",
                status_code=422,
            )
    elif profile == "solidity":
        if "foundry.toml" not in root_names or not any(path.endswith(".sol") for path in paths):
            raise ProjectGenerationError(
                "A build-ready Solidity project needs a root foundry.toml and at least one .sol contract.",
                status_code=422,
            )
        if not any(path.startswith("test/") and path.endswith(".sol") for path in paths):
            raise ProjectGenerationError(
                "A build-ready Solidity project needs at least one Foundry test contract under test/.",
                status_code=422,
            )
    elif profile == "native":
        c_sources = [path for path in paths if path.endswith(".c")]
        cpp_sources = [
            path for path in paths
            if path.endswith((".cc", ".cpp", ".cxx"))
        ]
        has_cmake = "CMakeLists.txt" in root_names
        has_make = bool(root_names.intersection({"Makefile", "makefile", "GNUmakefile"}))
        if not c_sources and not cpp_sources and not has_cmake and not has_make:
            raise ProjectGenerationError(
                "A build-ready native project needs C/C++ source files or a root CMakeLists.txt/Makefile.",
                status_code=422,
            )
        if c_sources and cpp_sources and not has_cmake:
            raise ProjectGenerationError(
                "Mixed C and C++ source projects need a root CMakeLists.txt.",
                status_code=422,
            )
        if len(c_sources) + len(cpp_sources) > 1 and not has_cmake and not has_make:
            raise ProjectGenerationError(
                "Multi-file C/C++ projects need a root CMakeLists.txt or Makefile.",
                status_code=422,
            )


def _attach_environment_descriptor(
    document: CodeProjectDocument,
    profile: str | None,
    *,
    preserved_lock: str | None = None,
) -> CodeProjectDocument:
    """Attach trusted environment metadata after model source validation."""
    reserved = {PROJECT_DESCRIPTOR_PATH, ENVIRONMENT_LOCK_PATH}
    if any(item.path in reserved for item in document.files):
        raise ProjectGenerationError(
            "Generated source included a reserved UNFOLD environment file. The trusted backend creates this metadata.",
            status_code=422,
        )
    if profile is None:
        return document
    actual_profile = capabilities.detect_runner_profile([item.path for item in document.files])
    if actual_profile != profile:
        raise ProjectGenerationError(
            "Generated source files do not match the selected registered runner profile.",
            status_code=422,
        )
    _validate_runner_layout(document, profile)
    if len(document.files) >= 24:
        raise ProjectGenerationError(
            "The project uses all 24 source-file slots. Remove a nonessential file so UNFOLD can attach its environment descriptor.",
            status_code=422,
        )

    descriptor = ProjectFile(
        path=PROJECT_DESCRIPTOR_PATH,
        content=_descriptor_text(document, profile),
    )
    files = [*document.files, descriptor]
    if preserved_lock is not None:
        try:
            lock_file = ProjectFile(path=ENVIRONMENT_LOCK_PATH, content=preserved_lock)
            resolve_project_environment(
                files=[*files, lock_file],
                project_name=document.name,
                project_stack=document.stack,
                runner_profile=profile,
                runner_image_reference=capabilities.runner_image(profile),
            )
            files.append(lock_file)
        except (TypeError, ValueError):
            # A previously committed lock may become stale after refinement or
            # an operator changes the trusted image reference. Do not carry it
            # forward as though it still describes the new project state.
            pass
    try:
        return CodeProjectDocument(
            name=document.name,
            summary=document.summary,
            stack=document.stack,
            files=files,
        )
    except ValueError as exc:
        raise ProjectGenerationError(
            "The generated project could not include its trusted environment descriptor.",
            status_code=422,
        ) from exc


def _model_visible_project(document: CodeProjectDocument) -> CodeProjectDocument:
    """Hide server-owned environment metadata from refinement model output."""
    visible_files = [
        item for item in document.files
        if item.path not in {PROJECT_DESCRIPTOR_PATH, ENVIRONMENT_LOCK_PATH}
    ]
    return CodeProjectDocument(
        name=document.name,
        summary=document.summary,
        stack=document.stack,
        files=visible_files,
    )


def _parse_json(content: str) -> dict:
    cleaned = content.strip()
    fence = chr(96) * 3
    if cleaned.startswith(fence):
        cleaned = cleaned.split("\n", 1)[-1]
        if cleaned.rstrip().endswith(fence):
            cleaned = cleaned.rstrip()[:-3]
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise ProjectGenerationError("The model did not return a code project.")
    try:
        parsed = json.loads(cleaned[start:end + 1])
    except json.JSONDecodeError as exc:
        raise ProjectGenerationError("The model returned invalid project JSON.") from exc
    if not isinstance(parsed, dict):
        raise ProjectGenerationError("The model response must be a JSON object.")
    return parsed


async def generate_project(prompt: str, stack: str) -> CodeProjectDocument:
    if not llm_client.is_configured():
        raise ProjectGenerationError(
            "Code Studio has no model configured. Connect Hugging Face or start local Qwen4.",
            status_code=503,
        )
    try:
        content = await llm_client.chat_completion(
            role="code",
            messages=[
                {"role": "system", "content": _system_prompt()},
                {
                    "role": "user",
                    "content": (
                        "Preferred stack: " + stack.strip()
                        + "\n\nBuild specification:\n" + prompt.strip()
                    ),
                },
            ],
            temperature=0.15,
            max_tokens=10000,
            response_schema=CodeProjectDocument.model_json_schema(),
            timeout_seconds=300.0,
        )
        document = CodeProjectDocument.model_validate(_parse_json(content))
        issues = validate_project_document(document)
        if issues:
            raise ProjectGenerationError(
                "Generated project failed static quality checks: " + "; ".join(issues[:6]),
                status_code=422,
            )
        profile = _registered_profile_for_stack(stack.strip())
        document = _attach_environment_descriptor(document, profile)
        issues = validate_project_document(document)
        if issues:
            raise ProjectGenerationError(
                "Generated project with its trusted environment descriptor failed quality checks: "
                + "; ".join(issues[:6]),
                status_code=422,
            )
        return document
    except llm_client.ModelGatewayError as exc:
        raise ProjectGenerationError(str(exc), status_code=exc.status_code) from exc
    except ValueError as exc:
        raise ProjectGenerationError(
            "The generated source files did not pass validation."
        ) from exc


async def refine_project(
    current: CodeProjectDocument,
    prompt: str,
) -> CodeProjectDocument:
    """Revise a project while retaining its existing structure and quality gates."""
    if not llm_client.is_configured():
        raise ProjectGenerationError(
            "Code Studio has no model configured. Connect Hugging Face or start local Qwen4.",
            status_code=503,
        )
    try:
        content = await llm_client.chat_completion(
            role="code",
            messages=[
                {"role": "system", "content": _system_prompt()},
                {
                    "role": "user",
                    "content": (
                        "Revise the existing project. Preserve working features and "
                        "existing source facts. Make the requested change across all "
                        "affected files, keep imports and interfaces consistent, update "
                        "tests and README where needed, and return the complete project. "
                        "Do not silently remove features.\n\nCURRENT PROJECT JSON:\n"
                        + _model_visible_project(current).model_dump_json()
                        + "\n\nREQUESTED CHANGE:\n"
                        + prompt.strip()
                    ),
                },
            ],
            temperature=0.12,
            max_tokens=10000,
            response_schema=CodeProjectDocument.model_json_schema(),
            timeout_seconds=300.0,
        )
        document = CodeProjectDocument.model_validate(_parse_json(content))
        issues = validate_project_document(document)
        if issues:
            raise ProjectGenerationError(
                "Refined project failed static quality checks: " + "; ".join(issues[:6]),
                status_code=422,
            )
        current_descriptor = next(
            (item.content for item in current.files if item.path == PROJECT_DESCRIPTOR_PATH),
            None,
        )
        current_lock = next(
            (item.content for item in current.files if item.path == ENVIRONMENT_LOCK_PATH),
            None,
        )
        if current_descriptor is not None:
            try:
                source_paths = [
                    item.path for item in current.files
                    if item.path not in {PROJECT_DESCRIPTOR_PATH, ENVIRONMENT_LOCK_PATH}
                ]
                existing_profile = capabilities.detect_runner_profile(source_paths)
                parsed_descriptor = parse_project_descriptor(
                    current_descriptor,
                    project_name=current.name,
                    project_stack=current.stack,
                    runner_profile=existing_profile,
                )
                profile = parsed_descriptor["environment"]["runner_profile"]
            except ValueError as exc:
                raise ProjectGenerationError(
                    "The existing project environment descriptor is invalid and must be repaired before refinement.",
                    status_code=409,
                ) from exc
        else:
            profile = _registered_profile_for_stack(current.stack)
        document = _attach_environment_descriptor(
            document,
            profile,
            preserved_lock=current_lock,
        )
        issues = validate_project_document(document)
        if issues:
            raise ProjectGenerationError(
                "Refined project with its trusted environment descriptor failed quality checks: "
                + "; ".join(issues[:6]),
                status_code=422,
            )
        return document
    except llm_client.ModelGatewayError as exc:
        raise ProjectGenerationError(str(exc), status_code=exc.status_code) from exc
    except ValueError as exc:
        raise ProjectGenerationError(
            "The refined source files did not pass validation."
        ) from exc
