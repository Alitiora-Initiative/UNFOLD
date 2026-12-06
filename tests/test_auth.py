import sqlite3
import time
from types import SimpleNamespace

import jwt
import pytest
from jwt.exceptions import PyJWTError, PyJWKClientError
from cryptography.hazmat.primitives.asymmetric import rsa

from fastapi.testclient import TestClient

from app import auth, storage
from app.main import app
from app.schema import AppBlock, AppDocument


def make_client(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "auth-test.sqlite3")
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_PUBLISHABLE_KEY", raising=False)
    return TestClient(app)


def sample_document(title="Private workspace"):
    return AppDocument(
        title=title,
        summary="A private owner-isolation fixture.",
        category="Test fixture",
        blocks=[AppBlock(kind="paragraph", text="Owner-scoped test content.")],
    )


def test_owner_scoped_storage_hides_other_users_workspaces(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "owners.sqlite3")
    alice = storage.store_app(sample_document("Alice workspace"), owner_id="alice")
    storage.store_app(sample_document("Bob workspace"), owner_id="bob")

    assert [row["title"] for row in storage.list_apps("alice")] == ["Alice workspace"]
    assert storage.get_app(alice["id"], owner_id="bob") is None
    assert storage.delete_app(alice["id"], owner_id="bob") is False
    assert storage.get_app(alice["id"], owner_id="alice")["title"] == "Alice workspace"


def test_existing_sqlite_database_migrates_to_local_owner(tmp_path, monkeypatch):
    db_path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            """
            CREATE TABLE applications (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                summary TEXT NOT NULL,
                document_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE code_projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                summary TEXT NOT NULL,
                stack TEXT NOT NULL,
                files_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
    monkeypatch.setattr(storage, "DB_PATH", db_path)

    assert storage.list_apps("local") == []
    with sqlite3.connect(db_path) as connection:
        app_columns = {row[1] for row in connection.execute("PRAGMA table_info(applications)")}
        project_columns = {row[1] for row in connection.execute("PRAGMA table_info(code_projects)")}
    assert "owner_id" in app_columns
    assert "owner_id" in project_columns


def test_auth_required_rejects_missing_or_invalid_bearer(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("SUPABASE_URL", "https://unfold-test.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test_key")
    monkeypatch.setattr(auth, "verify_access_token", lambda token: (_ for _ in ()).throw(ValueError("invalid")))

    assert client.get("/api/apps").status_code == 401
    assert client.get("/api/apps", headers={"Authorization": "Basic wrong"}).status_code == 401
    assert client.get("/api/apps", headers={"Authorization": "Bearer bad-token"}).status_code == 401


def test_api_data_isolation_uses_verified_token_subject(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("SUPABASE_URL", "https://unfold-test.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test_key")
    monkeypatch.setattr(auth, "verify_access_token", lambda token: {"alice-token": "alice", "bob-token": "bob"}[token])
    alice_record = storage.store_app(sample_document("Alice private"), owner_id="alice")

    alice_headers = {"Authorization": "Bearer alice-token"}
    bob_headers = {"Authorization": "Bearer bob-token"}
    assert client.get("/api/apps", headers=alice_headers).json()["items"][0]["id"] == alice_record["id"]
    assert client.get("/api/apps", headers=bob_headers).json()["items"] == []
    assert client.get("/api/apps/" + alice_record["id"], headers=bob_headers).status_code == 404
    assert client.delete("/api/apps/" + alice_record["id"], headers=bob_headers).status_code == 404


def test_production_mode_fails_closed_without_supabase_auth_config(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    monkeypatch.delenv("AUTH_REQUIRED", raising=False)
    monkeypatch.setenv("APP_ENV", "production")
    assert client.get("/api/apps").status_code == 503


def test_auth_config_exposes_only_publishable_client_settings(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("SUPABASE_URL", "https://unfold-test.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_public_value")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "sb_secret_should_not_be_exposed")

    config = client.get("/api/config").json()["auth"]
    assert config["required"] is True
    assert config["configured"] is True
    assert config["supabase_url"] == "https://unfold-test.supabase.co"
    assert config["publishable_key"] == "sb_publishable_public_value"
    assert "sb_secret_should_not_be_exposed" not in str(config)


def test_production_cannot_disable_auth_with_auth_required_false(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_PUBLISHABLE_KEY", raising=False)
    assert client.get("/api/apps").status_code == 503


def test_production_rejects_http_supabase_jwks_endpoint(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SUPABASE_URL", "http://unfold-test.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test")
    try:
        auth.verify_access_token("not-a-real-token")
        assert False, "production must reject HTTP Supabase URLs before JWT/JWKS retrieval"
    except RuntimeError as exc:
        assert "HTTPS" in str(exc)


def test_sqlite_uses_wal_and_busy_timeout(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "wal.sqlite3")
    with storage._connect() as connection:
        journal_mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
        busy_timeout = connection.execute("PRAGMA busy_timeout").fetchone()[0]
    assert journal_mode.lower() == "wal"
    assert busy_timeout == 8000


def test_supabase_access_token_signature_and_claims_are_verified(monkeypatch):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()

    class FakeJWKSClient:
        def get_signing_key_from_jwt(self, _token):
            return SimpleNamespace(key=public_key)

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SUPABASE_URL", "https://unfold-test.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test_key")
    monkeypatch.setattr(auth, "_jwks_client", lambda _url: FakeJWKSClient())

    claims = {
        "iss": "https://unfold-test.supabase.co/auth/v1",
        "aud": "authenticated",
        "sub": "owner-user-123",
        "role": "authenticated",
        "exp": int(time.time()) + 300,
    }
    token = jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": "test-key"})
    assert auth.verify_access_token(token) == "owner-user-123"

    invalid_role = dict(claims, role="service_role")
    bad_role_token = jwt.encode(invalid_role, private_key, algorithm="RS256", headers={"kid": "test-key"})
    with pytest.raises(PyJWTError):
        auth.verify_access_token(bad_role_token)

    expired = dict(claims, exp=int(time.time()) - 120)
    expired_token = jwt.encode(expired, private_key, algorithm="RS256", headers={"kid": "test-key"})
    with pytest.raises(jwt.PyJWTError):
        auth.verify_access_token(expired_token)


def test_legacy_hs256_tokens_are_verified_by_supabase_auth_endpoint(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SUPABASE_URL", "https://unfold-test.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test_key")
    calls = {}

    class FakeResponse:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "id": "owner-from-auth-server",
                "aud": "authenticated",
                "role": "authenticated",
            }

    def fake_get(url, headers, timeout):
        calls["url"] = url
        calls["headers"] = headers
        calls["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(auth.httpx, "get", fake_get)
    token = jwt.encode(
        {"sub": "untrusted-local-sub", "role": "authenticated"},
        "test-shared-secret",
        algorithm="HS256",
    )

    assert auth.verify_access_token(token) == "owner-from-auth-server"
    assert calls["url"] == "https://unfold-test.supabase.co/auth/v1/user"
    assert calls["headers"]["apikey"] == "sb_publishable_test_key"
    assert calls["headers"]["Authorization"] == "Bearer " + token


def test_legacy_hs256_server_rejection_is_not_accepted(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SUPABASE_URL", "https://unfold-test.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test_key")

    class FakeResponse:
        status_code = 401

    monkeypatch.setattr(auth.httpx, "get", lambda *_args, **_kwargs: FakeResponse())
    token = jwt.encode(
        {"sub": "attacker", "role": "authenticated"},
        "not-the-project-secret",
        algorithm="HS256",
    )
    with pytest.raises(PyJWTError):
        auth.verify_access_token(token)


def test_empty_jwks_uses_supabase_server_verification(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SUPABASE_URL", "https://unfold-test.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test_key")

    class EmptyJWKS:
        def get_signing_key_from_jwt(self, _token):
            raise PyJWKClientError("No keys in JWKS")

    class FakeResponse:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"id": "user-from-supabase", "aud": "authenticated", "role": "authenticated"}

    monkeypatch.setattr(auth, "_jwks_client", lambda _url: EmptyJWKS())
    monkeypatch.setattr(auth.httpx, "get", lambda *_args, **_kwargs: FakeResponse())
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = jwt.encode(
        {
            "iss": "https://unfold-test.supabase.co/auth/v1",
            "aud": "authenticated",
            "sub": "ignored-client-claim",
            "role": "authenticated",
            "exp": int(time.time()) + 300,
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "unknown-key"},
    )
    assert auth.verify_access_token(token) == "user-from-supabase"


def test_supabase_auth_outage_returns_503_not_invalid_session(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SUPABASE_URL", "https://unfold-test.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test_key")
    monkeypatch.setattr(
        auth,
        "verify_access_token",
        lambda _token: (_ for _ in ()).throw(RuntimeError("provider unreachable")),
    )
    response = client.get("/api/apps", headers={"Authorization": "Bearer valid-shape"})
    assert response.status_code == 503
    assert response.headers["retry-after"] == "5"
