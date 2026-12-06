"""Code-project generation with Qwen3-Coder-Next on Hugging Face."""
import json
import os

import httpx

from app.project_schema import CodeProjectDocument


DEFAULT_CODE_MODEL = "Qwen/Qwen3-Coder-Next:parasail"
HF_CHAT_ENDPOINT = "https://router.huggingface.co/v1/chat/completions"


class ProjectGenerationError(RuntimeError):
    """Raised when the coding model cannot produce a validated project."""


def _system_prompt() -> str:
    schema = json.dumps(CodeProjectDocument.model_json_schema(), ensure_ascii=False)
    return (
        "You are UNFOLD Code Studio, a senior software engineer. Build a small but "
        "complete, runnable project from the user's specification. Return ONLY JSON "
        "matching this schema: " + schema + ". No markdown fences. Files must be "
        "complete, internally consistent, and useful; include a README and a minimal "
        "test or verification file when appropriate. Prefer a simple stack and avoid "
        "unnecessary dependencies. Never include credentials, API keys, personal data, "
        "private keys, or secret values; use environment variable placeholders and an "
        ".env.example only. Do not generate malware, credential theft, covert access, "
        "destructive payloads, or code intended to compromise systems. Do not ask the "
        "server to run shell commands. The output is downloadable source code only and "
        "will not be executed by UNFOLD. Keep the source under 220 KB total and at "
        "most 24 files. Do not invent external API credentials or claim integrations "
        "work without configuration."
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
        raise ProjectGenerationError("The coding model did not return a JSON project.")
    try:
        value = json.loads(cleaned[start:end + 1])
    except json.JSONDecodeError as exc:
        raise ProjectGenerationError("The coding model returned invalid JSON.") from exc
    if not isinstance(value, dict):
        raise ProjectGenerationError("The coding model response must be a JSON object.")
    return value


async def generate_project(prompt: str, stack: str) -> CodeProjectDocument:
    token = os.getenv("HF_TOKEN", "").strip()
    if not token:
        raise ProjectGenerationError("Code Studio needs HF_TOKEN with Hugging Face Inference permissions.")
    model = os.getenv("HF_CODE_MODEL", DEFAULT_CODE_MODEL).strip() or DEFAULT_CODE_MODEL
    messages = [
        {"role": "system", "content": _system_prompt()},
        {"role": "user", "content": "Preferred technology stack: " + stack.strip()
         + "\n\nBuild specification:\n" + prompt.strip()},
    ]
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(150.0)) as client:
            response = await client.post(
                HF_CHAT_ENDPOINT,
                headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
                json={"model": model, "messages": messages, "temperature": 0.15, "max_tokens": 9000},
            )
        if response.status_code >= 400:
            detail = "Hugging Face coding inference returned HTTP " + str(response.status_code)
            try:
                error = response.json().get("error")
                if error:
                    detail += ": " + str(error)[:300]
            except (ValueError, AttributeError):
                pass
            raise ProjectGenerationError(detail)
        content = response.json()["choices"][0]["message"]["content"]
        if not isinstance(content, str):
            raise ProjectGenerationError("The coding model returned no text.")
        return CodeProjectDocument.model_validate(_parse_json(content))
    except httpx.TimeoutException as exc:
        raise ProjectGenerationError("Code generation timed out. Try a smaller project brief.") from exc
    except httpx.RequestError as exc:
        raise ProjectGenerationError("Could not reach the Hugging Face coding provider.") from exc
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ProjectGenerationError("The coding model response could not be validated.") from exc
