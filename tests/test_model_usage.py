import asyncio

from app import llm_client, usage


def test_provider_token_usage_is_recorded(tmp_path, monkeypatch):
    monkeypatch.setenv("USAGE_DATABASE_PATH", str(tmp_path / "model-usage.sqlite3"))
    monkeypatch.setenv("LLM_PROVIDER", "hf_router")
    monkeypatch.setenv("HF_TOKEN", "hf_test_secret")

    class Response:
        status_code = 200
        @staticmethod
        def json():
            return {"choices": [{"message": {"content": "output"}}],
                    "usage": {"prompt_tokens": 21, "completion_tokens": 7}}

    class Client:
        async def __aenter__(self): return self
        async def __aexit__(self, *_args): return False
        async def post(self, *_args, **_kwargs): return Response()

    monkeypatch.setattr(llm_client.httpx, "AsyncClient", lambda **_kwargs: Client())

    async def invoke():
        with usage.owner_context("alice"):
            return await llm_client.chat_completion(
                role="materializer", messages=[{"role": "user", "content": "secret prompt"}],
                temperature=0.2, max_tokens=100,
            )

    assert asyncio.run(invoke()) == "output"
    result = usage.summary("alice")
    assert result["tokens_used"] == 28
    assert result["recent"][0]["prompt_tokens"] == 21
    assert result["recent"][0]["completion_tokens"] == 7
    assert result["recent"][0]["token_source"] == "provider_reported"
    assert result["provider_reported_requests"] == 1
    assert "secret prompt" not in str(result["recent"])
