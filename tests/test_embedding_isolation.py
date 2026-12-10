import sqlite3

import pytest

from app import embedding_engine, storage


def test_embedding_cache_isolated_between_local_tenants(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "embeddings.sqlite3")
    monkeypatch.setattr(storage.database, "is_postgres_configured", lambda: False)
    digest = "a" * 64

    storage.set_cached_embedding("alice", digest, [0.1, 0.2, 0.3])

    assert storage.get_cached_embedding("alice", digest) == [0.1, 0.2, 0.3]
    assert storage.get_cached_embedding("bob", digest) is None

    storage.set_cached_embedding("bob", digest, [0.9, 0.8, 0.7])
    assert storage.get_cached_embedding("bob", digest) == [0.9, 0.8, 0.7]
    assert storage.get_cached_embedding("alice", digest) == [0.1, 0.2, 0.3]


def test_legacy_sqlite_embedding_cache_is_migrated_without_losing_local_rows(tmp_path, monkeypatch):
    path = tmp_path / "legacy.sqlite3"
    monkeypatch.setattr(storage, "DB_PATH", path)
    monkeypatch.setattr(storage.database, "is_postgres_configured", lambda: False)

    with sqlite3.connect(path) as connection:
        connection.execute(
            """
            CREATE TABLE embedding_cache (
                content_hash TEXT PRIMARY KEY,
                vector_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "INSERT INTO embedding_cache VALUES (?, ?, ?)",
            ("legacy-digest", "[0.25, 0.5]", "2026-01-01T00:00:00+00:00"),
        )

    with storage._connect():
        pass

    assert storage.get_cached_embedding("local", "legacy-digest") == [0.25, 0.5]
    assert storage.get_cached_embedding("alice", "legacy-digest") is None
    with sqlite3.connect(path) as connection:
        info = connection.execute("PRAGMA table_info(embedding_cache)").fetchall()
    primary_key = tuple(row[1] for row in sorted((row for row in info if row[5]), key=lambda row: row[5]))
    assert primary_key == ("owner_id", "content_hash")


def test_embedding_cache_requires_owner_identity(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "embeddings.sqlite3")
    monkeypatch.setattr(storage.database, "is_postgres_configured", lambda: False)
    with pytest.raises(ValueError, match="owner ID is required"):
        storage.get_cached_embedding("", "digest")
    with pytest.raises(ValueError, match="owner ID is required"):
        storage.set_cached_embedding("", "digest", [1.0])


def test_embedding_cache_digest_includes_model_identity(monkeypatch):
    first = embedding_engine._hash("same input", "provider/model-a")
    second = embedding_engine._hash("same input", "provider/model-b")
    assert first != second
    assert first == embedding_engine._hash("same input", "provider/model-a")


def test_embedding_vectors_reject_non_finite_values(monkeypatch):
    class Response:
        status_code = 200

        @staticmethod
        def json():
            return {"data": [{"index": 0, "embedding": [0.1, float("nan")]}]}

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def post(self, *_args, **_kwargs):
            return Response()

    monkeypatch.setenv("HF_TOKEN", "hf_test_secret")
    monkeypatch.setattr(embedding_engine.httpx, "AsyncClient", lambda **_kwargs: Client())
    import asyncio
    with pytest.raises(RuntimeError, match="invalid embedding vector"):
        asyncio.run(embedding_engine._embed(["fixture"], model="provider/model"))
