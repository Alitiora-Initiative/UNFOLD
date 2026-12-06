from fastapi.testclient import TestClient

from app import engine, project_engine, rate_limit, storage
from app.main import app
from app.project_schema import CodeProjectDocument, ProjectFile
from app.schema import AppBlock, AppDocument


def make_client(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "rate-test.sqlite3")
    rate_limit.limiter.reset()
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    return TestClient(app)


def test_sliding_window_limiter_enforces_limit_and_retry():
    limiter = rate_limit.SlidingWindowLimiter()
    allowed, retry = limiter.check("unique:bucket", limit=1, window_seconds=60)
    assert allowed is True
    assert retry == 0

    allowed, retry = limiter.check("unique:bucket", limit=1, window_seconds=60)
    assert allowed is False
    assert 1 <= retry <= 60


def test_rate_limit_keys_include_owner_and_client_ip(monkeypatch):
    monkeypatch.setenv("UNFOLD_MATERIALIZE_RPM", "1")
    # A request from a different user is independently limited.
    assert rate_limit.check_user_request("alice", "materialize", "192.0.2.1")[0] is True
    assert rate_limit.check_user_request("bob", "materialize", "192.0.2.1")[0] is True
    # A new IP for the same user is also separately identifiable.
    assert rate_limit.check_user_request("alice", "materialize", "192.0.2.2")[0] is True


def test_materialize_api_returns_429_after_configured_limit(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    monkeypatch.setenv("UNFOLD_MATERIALIZE_RPM", "1")

    async def fake_materialize(**_kwargs):
        return AppDocument(
            title="Rate limit test",
            summary="A labelled rate-limit fixture.",
            blocks=[AppBlock(kind="paragraph", text="Fixture only.")],
        )

    monkeypatch.setattr(engine, "materialize", fake_materialize)
    first = client.post("/api/materialize", data={"prompt": "Create a test workspace"})
    second = client.post("/api/materialize", data={"prompt": "Create another test workspace"})

    assert first.status_code == 200
    assert second.status_code == 429
    assert int(second.headers["retry-after"]) >= 1


def test_code_generation_api_enforces_separate_limit(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    monkeypatch.setenv("UNFOLD_CODE_GENERATE_RPM", "1")

    async def fake_generate(prompt, stack):
        return CodeProjectDocument(
            name="Rate limit fixture",
            summary="A labelled test fixture for code generation limits.",
            stack=stack,
            files=[
                ProjectFile(path="README.md", content="# Fixture\n"),
                ProjectFile(path="tests/test_app.py", content="def test_it():\n    assert True\n"),
                ProjectFile(path="app.py", content="def answer():\n    return 42\n"),
            ],
        )

    monkeypatch.setattr(project_engine, "generate_project", fake_generate)
    first = client.post("/api/projects/generate", json={"prompt": "Build a small app", "stack": "Python"})
    second = client.post("/api/projects/generate", json={"prompt": "Build another small app", "stack": "Python"})

    assert first.status_code == 200
    assert second.status_code == 429
