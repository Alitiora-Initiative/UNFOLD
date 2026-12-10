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
        "byte_length": 1024,
        "extracted_characters": 17,
        "truncated": False,
        "segments": [{"locator": "paragraph 1", "start": 0, "end": 12}],
    }

    result = asyncio.run(engine.materialize(
        prompt="Build a research workspace",
        source_text="Verified content.",
        source_type="docx",
        source_name="source.docx",
        source_provenance=authoritative,
    ))

    assert result.source_provenance.model_dump(mode="json") == authoritative
    system_prompt = seen["messages"][0]["content"]
    assert "source_provenance" not in system_prompt
    assert "source_provenance" not in seen["response_schema"].get("properties", {})
    assert "SourceProvenance" not in seen["response_schema"].get("$defs", {})
    assert "SourceSegment" not in seen["response_schema"].get("$defs", {})


def test_refinement_preserves_immutable_source_provenance(monkeypatch):
    from app.schema import AppBlock, AppDocument

    monkeypatch.setattr(engine.llm_client, "is_configured", lambda: True)
    provenance = {
        "filename": "research.xlsx",
        "source_type": "xlsx",
        "sha256": "b" * 64,
        "byte_length": 2048,
        "extracted_characters": 10,
        "truncated": False,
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

    assert refined.source_provenance.model_dump(mode="json") == provenance


def test_source_provenance_rejects_invalid_hash_paths_and_offsets():
    import pytest
    from app.schema import SourceProvenance

    base = {
        "filename": "source.docx",
        "source_type": "docx",
        "sha256": "a" * 64,
        "byte_length": 100,
        "extracted_characters": 12,
        "segments": [{"locator": "paragraph 1", "start": 0, "end": 12}],
    }
    SourceProvenance.model_validate(base)

    for changes in (
        {"sha256": "not-a-digest"},
        {"filename": "../private.docx"},
        {"segments": [{"locator": "paragraph", "start": 12, "end": 11}]},
        {"segments": [{"locator": "paragraph", "start": 0, "end": 13}]},
        {"source_type": "xlsm"},
    ):
        invalid = {**base, **changes}
        with pytest.raises(ValueError):
            SourceProvenance.model_validate(invalid)


def test_legacy_empty_provenance_is_normalized_to_no_source():
    from app.schema import AppBlock, AppDocument

    document = AppDocument.model_validate({
        "title": "Legacy workspace",
        "summary": "Saved before provenance was typed.",
        "blocks": [{"kind": "paragraph", "text": "Existing content."}],
        "source_provenance": {},
    })
    assert document.source_provenance is None


def test_prompt_only_materialization_has_no_source_provenance(monkeypatch):
    monkeypatch.setattr(engine.llm_client, "is_configured", lambda: True)

    async def fake_chat_completion(**_kwargs):
        return json.dumps({
            "title": "Prompt only",
            "summary": "No external source was uploaded.",
            "blocks": [{"kind": "paragraph", "text": "Created from the prompt."}],
        })

    monkeypatch.setattr(engine.llm_client, "chat_completion", fake_chat_completion)
    document = asyncio.run(engine.materialize(prompt="Create a simple checklist"))
    assert document.source_provenance is None
