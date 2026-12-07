"""Semantic search over saved UNFOLD apps using Hugging Face embeddings."""
import asyncio
import hashlib
import logging
import math
import os
import time

import httpx

from app import storage, usage


DEFAULT_EMBEDDING_MODEL = "Qwen/Qwen3-Embedding-0.6B:deepinfra"
HF_EMBEDDINGS_ENDPOINT = "https://router.huggingface.co/v1/embeddings"


def _search_text(record: dict) -> str:
    document = record.get("document") or {}
    pieces = [record.get("title", ""), record.get("summary", ""), document.get("category", "")]
    for block in document.get("blocks", [])[:24]:
        for key in ("title", "text", "label", "detail"):
            if block.get(key):
                pieces.append(str(block[key]))
        pieces.extend(str(item) for item in block.get("items", []))
        pieces.extend(str(cell) for row in block.get("rows", []) for cell in row)
    return "\n".join(pieces)[:6000]


def _hash(text: str, model: str | None = None) -> str:
    selected_model = model or os.getenv("HF_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL).strip() or DEFAULT_EMBEDDING_MODEL
    payload = selected_model + "\0" + text
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


async def _embed(texts: list[str], model: str | None = None) -> tuple[list[list[float]], int | None]:
    token = os.getenv("HF_TOKEN", "").strip()
    if not token:
        raise RuntimeError("Hugging Face embeddings are not configured.")
    model = model or os.getenv("HF_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL).strip() or DEFAULT_EMBEDDING_MODEL
    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0)) as client:
        response = await client.post(
            HF_EMBEDDINGS_ENDPOINT,
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
            json={"model": model, "input": texts, "encoding_format": "float"},
        )
    if response.status_code >= 400:
        raise RuntimeError("Hugging Face embedding provider returned HTTP " + str(response.status_code))
    body = response.json()
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, list) or len(data) != len(texts):
        raise RuntimeError("Hugging Face returned an incomplete embedding response.")
    if any(
        not isinstance(item, dict)
        or type(item.get("index")) is not int
        or not isinstance(item.get("embedding"), list)
        for item in data
    ):
        raise RuntimeError("Hugging Face returned malformed embedding records.")
    ordered = sorted(data, key=lambda item: item["index"])
    if [item["index"] for item in ordered] != list(range(len(texts))):
        raise RuntimeError("Hugging Face returned duplicate or missing embedding indexes.")
    vectors = [item["embedding"] for item in ordered]
    dimensions = len(vectors[0]) if vectors else 0
    if dimensions == 0 or any(
        len(vector) != dimensions
        or any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(float(value))
            for value in vector
        )
        for vector in vectors
    ):
        raise RuntimeError("Hugging Face returned an invalid embedding vector.")
    usage_data = body.get("usage", {}) if isinstance(body, dict) else {}
    reported_tokens = None
    if isinstance(usage_data, dict):
        candidate = usage_data.get("prompt_tokens", usage_data.get("total_tokens"))
        if isinstance(candidate, int) and not isinstance(candidate, bool) and 0 <= candidate <= 10_000_000:
            reported_tokens = candidate
    return vectors, reported_tokens


def _cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right):
        return 0.0
    dot = sum(float(a) * float(b) for a, b in zip(left, right))
    norm_left = math.sqrt(sum(float(a) ** 2 for a in left))
    norm_right = math.sqrt(sum(float(b) ** 2 for b in right))
    return dot / (norm_left * norm_right) if norm_left and norm_right else 0.0


def _keyword_results(query: str, records: list[dict]) -> list[dict]:
    words = {word.lower().strip(".,!?:;") for word in query.split() if len(word) > 1}
    scored = []
    for record in records:
        tokens = set(_search_text(record).lower().split())
        overlap = len(words & tokens)
        score = overlap / max(1, len(words))
        if score > 0:
            scored.append((score, record))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [
        {"id": record["id"], "title": record["title"], "summary": record["summary"], "score": round(score, 4)}
        for score, record in scored
    ]


async def search_apps(query: str, owner_id: str = 'local') -> dict:
    if not owner_id or not owner_id.strip():
        raise ValueError("An owner ID is required for semantic search.")
    model = os.getenv("HF_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL).strip() or DEFAULT_EMBEDDING_MODEL
    records = (await asyncio.to_thread(storage.list_apps, owner_id))[:40]
    if not records:
        return {"mode": "keyword", "items": []}
    if not os.getenv("HF_TOKEN", "").strip():
        return {"mode": "keyword", "items": _keyword_results(query, records)}

    texts = [_search_text(record) for record in records]
    hashes = [_hash(text, model) for text in texts]
    cached = await asyncio.gather(*(
        asyncio.to_thread(storage.get_cached_embedding, owner_id, digest) for digest in hashes
    ))
    missing_indices = [index for index, vector in enumerate(cached) if vector is None]
    request_texts = [query] + [texts[index] for index in missing_indices]
    request_id = None
    started = time.monotonic()
    try:
        request_id, _reserved_tokens = usage.reserve_usage(
            owner_id=owner_id,
            action="embedding_search",
            provider="huggingface",
            model=model,
            messages=[{"role": "user", "content": value} for value in request_texts],
            max_tokens=1,
        )
        vectors, provider_prompt_tokens = await _embed(request_texts, model=model)
        usage.finish_usage(
            request_id,
            status="succeeded",
            completion_tokens=0,
            provider_prompt_tokens=provider_prompt_tokens,
            provider_completion_tokens=0 if provider_prompt_tokens is not None else None,
            latency_ms=int((time.monotonic() - started) * 1000),
        )
        query_vector = vectors[0]
        for offset, index in enumerate(missing_indices, start=1):
            cached[index] = vectors[offset]
            await asyncio.to_thread(storage.set_cached_embedding, owner_id, hashes[index], vectors[offset])
        scored = []
        for record, vector in zip(records, cached):
            if vector is not None:
                scored.append((_cosine(query_vector, vector), record))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return {
            "mode": "semantic",
            "model": model,
            "items": [
                {"id": record["id"], "title": record["title"], "summary": record["summary"], "score": round(score, 4)}
                for score, record in scored if score > 0
            ],
        }
    except usage.UsageLimitExceeded:
        return {"mode": "keyword-budget-limited", "items": _keyword_results(query, records)}
    except Exception:
        if request_id is not None:
            try:
                usage.finish_usage(
                    request_id,
                    status="failed",
                    latency_ms=int((time.monotonic() - started) * 1000),
                    error_code="embedding_provider_failed",
                )
            except Exception:
                logging.getLogger(__name__).warning(
                    "Could not settle the failed embedding usage reservation."
                )
        return {"mode": "keyword-fallback", "items": _keyword_results(query, records)}
