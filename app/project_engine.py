"""Code Studio powered by the same configured Qwen4 model gateway."""
import json

from app import llm_client
from app.project_schema import CodeProjectDocument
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
        "Do not return markdown fences. Implement every visible control and advertised "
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
                        + current.model_dump_json()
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
        return document
    except llm_client.ModelGatewayError as exc:
        raise ProjectGenerationError(str(exc), status_code=exc.status_code) from exc
    except ValueError as exc:
        raise ProjectGenerationError(
            "The refined source files did not pass validation."
        ) from exc
