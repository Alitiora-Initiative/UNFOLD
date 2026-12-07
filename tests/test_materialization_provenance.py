import asyncio
import json

from app import engine


def test_model_cannot_forge_or_remove_server_extraction_provenance(monkeypatch):
    monkeypatch.setattr(engine.llm_client, "is_configured", lambda: True)
    seen = {}
    payload = {
        "title": "Source-backed workspace",
        "summary": "Built from a verified uploaded document.",
        "category": "Research",
        "blocks": [{"kind": "paragraph", "text": "Verified content."}],
        "source_provenance": {"filename": "forged.txt"},
    }

    async def fake_chat_completion(**kwargs):
        seen.update(kwargs)
        return json.dumps(payload)

    monkeypatch.setattr(engine.llm_client, "chat_completion", fake_chat_completion)
    authoritative = {
        "filename": "source.docx",
        "source_type": "docx",
        "sha256": "a" * 64,
        "segments": [{"locator": "paragraph 1", "start": 0, "end": 12}],
    }

    result = asyncio.run(engine.materialize(
        prompt="Build a research workspace",
        source_text="Verified content.",
        source_type="docx",
        source_name="source.docx",
        source_provenance=authoritative,
    ))

    assert result.source_provenance == authoritative
    system_prompt = seen["messages"][0]["content"]
    assert "source_provenance" not in system_prompt


def test_refinement_preserves_immutable_source_provenance(monkeypatch):
    from app.schema import AppBlock, AppDocument

    monkeypatch.setattr(engine.llm_client, "is_configured", lambda: True)
    provenance = {
        "filename": "research.xlsx",
        "source_type": "xlsx",
        "sha256": "b" * 64,
        "segments": [{"locator": "sheet 'Sales' row 2", "start": 0, "end": 10}],
    }

    async def fake_chat_completion(**_kwargs):
        return json.dumps({
            "title": "Refined workspace",
            "summary": "The original source link remains available.",
            "category": "Research",
            "blocks": [{"kind": "paragraph", "text": "Refined without changing source facts."}],
        })

    monkeypatch.setattr(engine.llm_client, "chat_completion", fake_chat_completion)
    original = AppDocument(
        title="Original",
        summary="Original summary",
        blocks=[AppBlock(kind="paragraph", text="Original fact.")],
        source_provenance=provenance,
    )

    refined = asyncio.run(engine.refine(original, "Improve the wording"))

    assert refined.source_provenance == provenance
