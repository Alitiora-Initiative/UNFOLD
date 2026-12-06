import json
import sqlite3
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app import auth, storage
from app.main import app
from app.schema import AppBlock, AppDocument


def make_client(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "workspace-versions.sqlite3")
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    return TestClient(app)


def document(title="Workspace v1", text="Initial content"):
    return AppDocument(
        title=title,
        summary="A workspace version history fixture.",
        category="Test fixture",
        blocks=[AppBlock(kind="paragraph", text=text)],
    )


def test_workspace_versions_increment_and_restore_as_new_version(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "workspace-history.sqlite3")
    first = storage.store_app(document(), owner_id="alice")
    assert first["version_number"] == 1

    second = storage.update_app(
        first["id"],
        document("Workspace v2", "Changed content"),
        owner_id="alice",
    )
    assert second["version_number"] == 2
    assert second["title"] == "Workspace v2"

    history = storage.list_app_versions(first["id"], owner_id="alice")
    assert [item["version_number"] for item in history] == [2, 1]

    restored = storage.restore_app_version(first["id"], 1, owner_id="alice")
    assert restored is not None
    assert restored["version_number"] == 3
    assert restored["title"] == "Workspace v1"
    assert restored["document"]["blocks"][0]["text"] == "Initial content"

    history = storage.list_app_versions(first["id"], owner_id="alice")
    assert [item["version_number"] for item in history] == [3, 2, 1]
    assert history[0]["restored_from"] == 1


def test_workspace_history_is_owner_scoped_and_deleted_with_workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "workspace-owner-history.sqlite3")
    alice = storage.store_app(document("Alice workspace"), owner_id="alice")
    storage.store_app(document("Bob workspace"), owner_id="bob")
    storage.update_app(alice["id"], document("Alice v2"), owner_id="alice")

    assert [v["version_number"] for v in storage.list_app_versions(alice["id"], "alice")] == [2, 1]
    assert storage.list_app_versions(alice["id"], "bob") == []
    assert storage.restore_app_version(alice["id"], 1, "bob") is None
    assert storage.delete_app(alice["id"], "bob") is False
    assert storage.delete_app(alice["id"], "alice") is True
    assert storage.list_app_versions(alice["id"], "alice") == []


def test_legacy_workspace_gets_initial_version_snapshot(tmp_path, monkeypatch):
    db = tmp_path / "legacy-workspaces.sqlite3"
    now = datetime.now(timezone.utc).isoformat()
    payload = document("Legacy workspace", "Old content").model_dump(mode="json")
    with sqlite3.connect(db) as connection:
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
            "INSERT INTO applications VALUES (?, ?, ?, ?, ?, ?)",
            ("legacy-app", payload["title"], payload["summary"], json.dumps(payload), now, now),
        )
    monkeypatch.setattr(storage, "DB_PATH", db)

    loaded = storage.get_app("legacy-app", "local")
    assert loaded is not None
    assert loaded["version_number"] == 1
    history = storage.list_app_versions("legacy-app", "local")
    assert len(history) == 1
    assert history[0]["version_number"] == 1


def test_workspace_history_api_and_restore_are_owner_scoped(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("SUPABASE_URL", "https://unfold-test.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test_key")
    monkeypatch.setattr(auth, "verify_access_token", lambda token: {"alice": "alice", "bob": "bob"}[token])

    alice = storage.store_app(document("Alice workspace"), owner_id="alice")
    storage.update_app(alice["id"], document("Alice v2"), owner_id="alice")
    alice_headers = {"Authorization": "Bearer alice"}
    bob_headers = {"Authorization": "Bearer bob"}

    assert client.get(f"/api/apps/{alice['id']}/versions", headers=alice_headers).status_code == 200
    assert [v["version_number"] for v in client.get(
        f"/api/apps/{alice['id']}/versions", headers=alice_headers
    ).json()["items"]] == [2, 1]
    assert client.get(f"/api/apps/{alice['id']}/versions", headers=bob_headers).status_code == 404
    assert client.post(f"/api/apps/{alice['id']}/restore/1", headers=bob_headers).status_code == 404

    restored = client.post(f"/api/apps/{alice['id']}/restore/1", headers=alice_headers)
    assert restored.status_code == 200
    assert restored.json()["version_number"] == 3
