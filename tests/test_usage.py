from app import usage


def test_owner_context_is_restored():
    assert usage.current_owner_id() is None
    with usage.owner_context("alice"):
        assert usage.current_owner_id() == "alice"
    assert usage.current_owner_id() is None


def test_monthly_reservations_are_atomic_and_owner_scoped(tmp_path, monkeypatch):
    monkeypatch.setenv("USAGE_DATABASE_PATH", str(tmp_path / "usage.sqlite3"))
    monkeypatch.setenv("UNFOLD_MONTHLY_MAX_REQUESTS", "1")
    messages = [{"role": "user", "content": "A small test prompt."}]
    request_id, _ = usage.reserve_usage(
        owner_id="alice", action="materialize", provider="test", model="test",
        messages=messages, max_tokens=100,
    )
    usage.finish_usage(request_id, status="succeeded", completion_tokens=10,
                       provider_prompt_tokens=8, latency_ms=150)
    assert usage.summary("alice")["tokens_used"] == 18
    assert usage.summary("bob")["requests_used"] == 0
    try:
        usage.reserve_usage(
            owner_id="alice", action="code", provider="test", model="test",
            messages=messages, max_tokens=100,
        )
        assert False, "monthly request ceiling must be enforced"
    except usage.UsageLimitExceeded:
        pass
    other, _ = usage.reserve_usage(
        owner_id="bob", action="code", provider="test", model="test",
        messages=messages, max_tokens=100,
    )
    usage.finish_usage(other, status="failed", error_code="ModelGatewayError")
    summary = usage.summary("bob")
    assert summary["failed_requests"] == 1
    assert summary["in_flight_requests"] == 0
    assert "A small test prompt." not in str(summary["recent"])


def test_image_base64_is_excluded_from_prompt_text_estimate():
    messages = [{"role": "user", "content": [
        {"type": "text", "text": "Describe this screenshot."},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + ("A" * 100_000)}},
    ]}]
    assert usage.estimate_prompt_tokens(messages) < 100
