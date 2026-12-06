"""Hugging Face-backed materialization with a deterministic local fallback."""
import csv
import io
import json
import os

import httpx

from app.schema import AppBlock, AppDocument


DEFAULT_MODEL = "deepseek-ai/DeepSeek-V4.1-Flash:cheapest"
HF_ENDPOINT = "https://router.huggingface.co/v1/chat/completions"


class MaterializationError(RuntimeError):
    """Raised when the configured inference provider cannot produce an app."""


def runtime_config() -> dict:
    configured = bool(os.getenv("HF_TOKEN", "").strip())
    return {
        "mode": "huggingface" if configured else "demo",
        "model": os.getenv("HF_MODEL", DEFAULT_MODEL),
        "huggingface_configured": configured,
        "models": {
            "materializer": os.getenv("HF_MODEL", DEFAULT_MODEL),
            "code": os.getenv("HF_CODE_MODEL", "Qwen/Qwen3-Coder-Next:parasail"),
            "vision": os.getenv("HF_VISION_MODEL", "Qwen/Qwen3.5-9B:deepinfra"),
            "embeddings": os.getenv("HF_EMBEDDING_MODEL", "Qwen/Qwen3-Embedding-0.6B:deepinfra"),
        },
    }


def _system_prompt() -> str:
    schema = json.dumps(AppDocument.model_json_schema(), ensure_ascii=False)
    return (
        "You are UNFOLD, a product designer that turns source material into a useful "
        "small interactive application. Return ONLY one valid JSON object matching "
        "the supplied schema. Do not return markdown fences. Do not include HTML, "
        "JavaScript, Python, shell commands, URLs as executable actions, or code. "
        "Use only these block kinds: heading, paragraph, metric, list, checklist, "
        "table, callout, input. Make the result practical, specific, and concise. "
        "Use a table for tabular CSV data. Keep at most 12 useful rows and 8 columns. "
        "Do not invent facts from source material. Clearly label assumptions. "
        "Schema: " + schema
    )


def _extract_json(content: str) -> dict:
    cleaned = content.strip()
    fence = chr(96) * 3
    if cleaned.startswith(fence):
        cleaned = cleaned.split("\n", 1)[-1]
        if cleaned.rstrip().endswith(fence):
            cleaned = cleaned.rstrip()[:-3]
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        raise MaterializationError("The model did not return a JSON application.")
    try:
        parsed = json.loads(cleaned[start:end + 1])
    except json.JSONDecodeError as exc:
        raise MaterializationError("The model returned invalid JSON.") from exc
    if not isinstance(parsed, dict):
        raise MaterializationError("The model response must be a JSON object.")
    return parsed


async def _call_huggingface(user_prompt: str, image_data_uri: str | None = None) -> AppDocument:
    token = os.getenv("HF_TOKEN", "").strip()
    if not token:
        raise MaterializationError("Hugging Face is not configured.")

    model = os.getenv("HF_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    user_content = user_prompt
    if image_data_uri:
        model = os.getenv("HF_VISION_MODEL", "Qwen/Qwen3.5-9B:deepinfra").strip()
        user_content = [
            {"type": "text", "text": user_prompt},
            {"type": "image_url", "image_url": {"url": image_data_uri}},
        ]
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": _system_prompt()},
            {"role": "user", "content": user_content},
        ],
        "temperature": 0.25,
        "max_tokens": 2200,
    }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(75.0)) as client:
            response = await client.post(
                HF_ENDPOINT,
                headers={
                    "Authorization": "Bearer " + token,
                    "Content-Type": "application/json",
                },
                json=payload,
            )
        if response.status_code >= 400:
            detail = "Hugging Face returned HTTP " + str(response.status_code)
            try:
                error_data = response.json()
                if isinstance(error_data, dict) and error_data.get("error"):
                    detail += ": " + str(error_data["error"])[:300]
            except ValueError:
                pass
            raise MaterializationError(detail)
        data = response.json()
        content = data["choices"][0]["message"]["content"]
        if not isinstance(content, str):
            raise MaterializationError("The inference response contained no text.")
        return AppDocument.model_validate(_extract_json(content))
    except httpx.TimeoutException as exc:
        raise MaterializationError("Hugging Face inference timed out. Try again.") from exc
    except httpx.RequestError as exc:
        raise MaterializationError("Could not reach the Hugging Face inference router.") from exc
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise MaterializationError("Could not validate the Hugging Face response.") from exc


def _safe_name(filename: str) -> str:
    name = filename.rsplit("/", 1)[-1].rsplit(".", 1)[0].strip()
    return (name or "Imported file").replace("_", " ").replace("-", " ")[:48].title()


def _demo_document(
    prompt: str, source_text: str, source_type: str, source_name: str
) -> AppDocument:
    instruction = prompt.strip() or "Explore the uploaded source material"
    lowered = instruction.lower()
    title = "Your new workspace"
    if any(word in lowered for word in ("plan", "roadmap", "project")):
        title = "Project planner"
    elif any(word in lowered for word in ("track", "habit", "progress")):
        title = "Progress tracker"
    elif any(word in lowered for word in ("budget", "expense", "finance")):
        title = "Budget workspace"
    elif source_type == "csv":
        title = _safe_name(source_name) + " workspace"

    blocks = [
        AppBlock(kind="heading", text="A workspace made from your idea"),
        AppBlock(
            kind="paragraph",
            text=(
                "Demo mode is active. This is a local starter materialization based on "
                "your instruction. Add a Hugging Face token to create model-generated "
                "workspaces."
            ),
        ),
        AppBlock(kind="callout", title="Your brief", text=instruction[:500]),
    ]

    if source_text and source_type == "csv":
        rows = list(csv.reader(io.StringIO(source_text)))
        if rows:
            columns = [cell[:60] or "Column" for cell in rows[0][:8]] or ["Column"]
            data_rows = [
                [cell[:120] for cell in row[:len(columns)]]
                + [""] * max(0, len(columns) - len(row[:len(columns)]))
                for row in rows[1:13]
            ]
            blocks.append(
                AppBlock(kind="table", title="Imported data", columns=columns, rows=data_rows)
            )
    elif source_text:
        blocks.append(
            AppBlock(
                kind="paragraph",
                title="Source preview" if source_name else None,
                text=source_text.strip()[:900] or "No readable source text was found.",
            )
        )

    blocks.extend(
        [
            AppBlock(
                kind="checklist",
                title="Make it yours",
                items=[
                    "Review the generated structure",
                    "Add or change details in the refinement panel",
                    "Export the workspace when it is ready",
                ],
            ),
            AppBlock(
                kind="input",
                label="Add a note to this workspace",
                placeholder="Write a thought, requirement, or next step...",
            ),
        ]
    )
    return AppDocument(
        title=title[:80],
        summary=("Starter workspace for: " + instruction)[:240],
        category="Starter workspace",
        blocks=blocks,
    )


async def materialize(
    prompt: str, source_text: str = "", source_type: str = "", source_name: str = "",
    image_data_uri: str | None = None,
) -> AppDocument:
    if not os.getenv("HF_TOKEN", "").strip():
        return _demo_document(prompt, source_text, source_type, source_name)

    context = (
        "USER REQUEST:\n" + (prompt.strip() or "Create a useful application from the source.")
        + "\n\nSOURCE FILE: " + (source_name or "none")
        + "\nSOURCE TYPE: " + (source_type or "none")
        + "\nSOURCE CONTENT:\n" + (source_text[:12000] or "No source file supplied.")
    )
    return await _call_huggingface(context, image_data_uri=image_data_uri)


async def refine(document: AppDocument, prompt: str) -> AppDocument:
    if not os.getenv("HF_TOKEN", "").strip():
        updated = document.model_copy(deep=True)
        updated.blocks.append(
            AppBlock(
                kind="callout",
                title="Refinement note",
                text=(
                    "Demo mode recorded your requested change: "
                    + prompt.strip()[:500]
                    + ". Connect Hugging Face to apply model-generated structural edits."
                ),
            )
        )
        updated.blocks = updated.blocks[:24]
        return updated

    context = (
        "REFINE THIS EXISTING APPLICATION. Preserve useful content and apply the "
        "user's requested change. Return the complete updated application JSON.\n"
        "CURRENT APPLICATION:\n"
        + document.model_dump_json()
        + "\n\nREQUESTED CHANGE:\n"
        + prompt.strip()
    )
    return await _call_huggingface(context)
