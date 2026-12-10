import asyncio

from app import embedding_engine, usage


def _record():
    return {
        "id": "workspace-1",
        "title": "Monthly budget",
        "summary": "Track spending and token limits",
        "document": {"blocks": [{"kind": "paragraph", "text": "budget planning overview"}]},
    }


def test_embedding_inference_reserves_and_settles_owner_usage(monkeypatch):
    calls = {}
    finishes = []
    monkeypatch.setenv("HF_TOKEN", "hf_test_token")
    monkeypatch.setattr(embedding_engine.storage, "list_apps", lambda owner: [_record()])
    monkeypatch.setattr(embedding_engine.storage, "get_cached_embedding", lambda owner, digest: None)
    monkeypatch.setattr(
        embedding_engine.storage,
        "set_cached_embedding",
        lambda owner, digest, vector: calls.setdefault("cache_owner", owner),
    )

    def reserve(**kwargs):
        calls["reservation"] = kwargs
        return "request-123", 12

    def finish(request_id, **kwargs):
        finishes.append((request_id, kwargs))

    async def embed(texts, model=None):
        calls["texts"] = texts
        calls["model"] = model
        return [[1.0, 0.0], [0.8, 0.2]], 15

    monkeypatch.setattr(embedding_engine.usage, "reserve_usage", reserve)
    monkeypatch.setattr(embedding_engine.usage, "finish_usage", finish)
    monkeypatch.setattr(embedding_engine, "_embed", embed)

    result = asyncio.run(embedding_engine.search_apps("budget", owner_id="alice"))

    assert result["mode"] == "semantic"
    assert calls["reservation"]["owner_id"] == "alice"
    assert calls["reservation"]["action"] == "embedding_search"
    assert calls["reservation"]["provider"] == "huggingface"
    assert calls["reservation"]["max_tokens"] == 1
    assert len(finishes) == 1
    request_id, settlement = finishes[0]
    assert request_id == "request-123"
    assert settlement["status"] == "succeeded"
    assert settlement["completion_tokens"] == 0
    assert settlement["provider_prompt_tokens"] == 15
    assert settlement["provider_completion_tokens"] == 0
    assert settlement["latency_ms"] >= 0
    assert calls["cache_owner"] == "alice"


def test_embedding_budget_limit_never_calls_provider(monkeypatch):
    monkeypatch.setenv("HF_TOKEN", "hf_test_token")
    monkeypatch.setattr(embedding_engine.storage, "list_apps", lambda _owner: [_record()])
    monkeypatch.setattr(embedding_engine.storage, "get_cached_embedding", lambda _owner, _digest: None)
    provider_called = False

    def reject_budget(**_kwargs):
        raise usage.UsageLimitExceeded("monthly budget reached")

    async def embed(_texts, model=None):
        nonlocal provider_called
        provider_called = True
        raise AssertionError("the provider must not be called without a reservation")

    monkeypatch.setattr(embedding_engine.usage, "reserve_usage", reject_budget)
    monkeypatch.setattr(embedding_engine, "_embed", embed)

    result = asyncio.run(embedding_engine.search_apps("budget", owner_id="alice"))

    assert result["mode"] == "keyword-budget-limited"
    assert result["items"]
    assert provider_called is False


def test_failed_embedding_request_releases_the_reservation(monkeypatch):
    monkeypatch.setenv("HF_TOKEN", "hf_test_token")
    monkeypatch.setattr(embedding_engine.storage, "list_apps", lambda _owner: [_record()])
    monkeypatch.setattr(embedding_engine.storage, "get_cached_embedding", lambda _owner, _digest: None)
    settled = []

    monkeypatch.setattr(
        embedding_engine.usage, "reserve_usage", lambda **_kwargs: ("request-failed", 10)
    )
    monkeypatch.setattr(
        embedding_engine.usage,
        "finish_usage",
        lambda request_id, **kwargs: settled.append((request_id, kwargs)),
    )

    async def fail_provider(_texts, model=None):
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(embedding_engine, "_embed", fail_provider)

    result = asyncio.run(embedding_engine.search_apps("budget", owner_id="alice"))

    assert result["mode"] == "keyword-fallback"
    assert settled[0][0] == "request-failed"
    assert settled[0][1]["status"] == "failed"
    assert settled[0][1]["error_code"] == "embedding_provider_failed"
