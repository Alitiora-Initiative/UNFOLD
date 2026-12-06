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
                       provider_prompt_tokens=8, provider_completion_tokens=10, latency_ms=150)
    assert usage.summary("alice")["tokens_used"] == 18
    assert usage.summary("alice")["provider_reported_requests"] == 1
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
    assert summary["recent"][0]["token_source"] == "estimated"


def test_image_base64_is_excluded_from_prompt_text_estimate():
    messages = [{"role": "user", "content": [
        {"type": "text", "text": "Describe this screenshot."},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + ("A" * 100_000)}},
    ]}]
    assert usage.estimate_prompt_tokens(messages) < 100


def test_existing_usage_table_gets_token_source_migration(tmp_path, monkeypatch):
    import sqlite3

    database = tmp_path / "legacy-usage.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            CREATE TABLE usage_events (
                request_id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, action TEXT NOT NULL,
                provider TEXT NOT NULL, model TEXT NOT NULL, status TEXT NOT NULL,
                prompt_tokens INTEGER NOT NULL DEFAULT 0,
                completion_tokens INTEGER NOT NULL DEFAULT 0,
                reserved_tokens INTEGER NOT NULL DEFAULT 0,
                latency_ms INTEGER, error_code TEXT, month_key TEXT NOT NULL,
                started_at TEXT NOT NULL, finished_at TEXT
            )
            """
        )
    monkeypatch.setenv("USAGE_DATABASE_PATH", str(database))
    with usage._connect() as connection:
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(usage_events)")}
    assert "token_source" in columns


def test_concurrent_monthly_reservations_are_serialized(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    monkeypatch.setenv("USAGE_DATABASE_PATH", str(tmp_path / "concurrent-usage.sqlite3"))
    monkeypatch.setenv("UNFOLD_MONTHLY_MAX_REQUESTS", "1")
    messages = [{"role": "user", "content": "one request"}]

    def reserve():
        try:
            return usage.reserve_usage(
                owner_id="same-owner", action="generate", provider="test",
                model="test", messages=messages, max_tokens=25,
            )
        except usage.UsageLimitExceeded:
            return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: reserve(), range(2)))
    successes = [item for item in results if item is not None]
    assert len(successes) == 1
    usage.finish_usage(successes[0][0], status="succeeded", completion_tokens=4)
    assert usage.summary("same-owner")["requests_used"] == 1
