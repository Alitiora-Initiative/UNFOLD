from fastapi.testclient import TestClient
from io import BytesIO
import hashlib
import json
import zipfile

from app import project_engine, storage
from app.main import app
from app.project_schema import CodeProjectDocument, ProjectFile


def make_client(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "project-versions.sqlite3")
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    return TestClient(app)


def project(name="Project v1", content="def answer():\n    return 1\n"):
    return CodeProjectDocument(
        name=name,
        summary=f"Versioned fixture: {name}",
        stack="Python",
        files=[
            ProjectFile(path="README.md", content="# Project\n\nRun the verification script.\n"),
            ProjectFile(path="tests/test_app.py", content="def test_answer():\n    assert 1 + 1 == 2\n"),
            ProjectFile(path="app.py", content=content),
        ],
    )


def test_project_versions_increment_and_restore_as_new_version(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "version-history.sqlite3")
    first = storage.store_code_project(project(), owner_id="alice")
    assert first["version_number"] == 1

    second = storage.update_code_project(
        first["id"],
        project("Project v2", "def answer():\n    return 2\n"),
        owner_id="alice",
    )
    assert second["version_number"] == 2
    assert second["name"] == "Project v2"

    history = storage.list_code_project_versions(first["id"], owner_id="alice")
    assert [item["version_number"] for item in history] == [2, 1]

    restored = storage.restore_code_project_version(first["id"], 1, owner_id="alice")
    assert restored is not None
    assert restored["version_number"] == 3
    assert restored["name"] == "Project v1"
    assert "return 1" in next(item["content"] for item in restored["files"] if item["path"] == "app.py")

    history = storage.list_code_project_versions(first["id"], owner_id="alice")
    assert [item["version_number"] for item in history] == [3, 2, 1]
    assert history[0]["restored_from"] == 1


def test_project_history_is_owner_scoped(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "owner-history.sqlite3")
    alice = storage.store_code_project(project("Alice project"), owner_id="alice")
    storage.store_code_project(project("Bob project"), owner_id="bob")

    assert [v["version_number"] for v in storage.list_code_project_versions(alice["id"], "alice")] == [1]
    assert storage.list_code_project_versions(alice["id"], "bob") == []
    assert storage.get_code_project(alice["id"], "bob") is None
    assert storage.restore_code_project_version(alice["id"], 1, "bob") is None


def test_legacy_projects_receive_initial_version_snapshot(tmp_path, monkeypatch):
    import json
    import sqlite3
    from datetime import datetime, timezone

    db = tmp_path / "legacy-projects.sqlite3"
    created = datetime.now(timezone.utc).isoformat()
    file_data = [
        {"path": "README.md", "content": "# Legacy\n"},
        {"path": "tests/test_app.py", "content": "def test_it():\n    assert True\n"},
    ]
    with sqlite3.connect(db) as connection:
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
        connection.execute(
            "INSERT INTO code_projects VALUES (?, ?, ?, ?, ?, ?)",
            ("legacy-id", "Legacy project", "Pre-history project", "Python",
             json.dumps(file_data), created),
        )
    monkeypatch.setattr(storage, "DB_PATH", db)

    loaded = storage.get_code_project("legacy-id", "local")
    assert loaded is not None
    assert loaded["version_number"] == 1
    history = storage.list_code_project_versions("legacy-id", "local")
    assert len(history) == 1
    assert history[0]["version_number"] == 1


def test_project_refinement_api_saves_new_version_and_keeps_download(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    initial = storage.store_code_project(project(), owner_id="local")

    async def fake_refine(current, prompt):
        assert prompt == "Change the return value to two"
        return project("Project v2", "def answer():\n    return 2\n")

    monkeypatch.setattr(project_engine, "refine_project", fake_refine)
    response = client.post(
        f"/api/projects/{initial['id']}/refine",
        json={"prompt": "Change the return value to two"},
    )
    assert response.status_code == 200
    assert response.json()["version_number"] == 2

    versions = client.get(f"/api/projects/{initial['id']}/versions")
    assert versions.status_code == 200
    assert [item["version_number"] for item in versions.json()["items"]] == [2, 1]

    restored = client.post(f"/api/projects/{initial['id']}/restore/1")
    assert restored.status_code == 200
    assert restored.json()["version_number"] == 3

    download = client.get(f"/api/projects/{initial['id']}/download")
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(BytesIO(download.content)) as archive:
        files = set(archive.namelist())
        manifest = json.loads(archive.read("UNFOLD_EXPORT_MANIFEST.json"))
        assert manifest["format"] == "unfold.source-project"
        assert manifest["format_version"] == 1
        assert manifest["project"]["version_number"] == 3
        source_entry = next(item for item in manifest["files"] if item["path"] == "app.py")
        assert source_entry["sha256"] == hashlib.sha256(archive.read("app.py")).hexdigest()
        checksum_lines = archive.read("UNFOLD_EXPORT_SHA256SUMS.txt").decode().splitlines()
        assert any(line.endswith("  UNFOLD_EXPORT_MANIFEST.json") for line in checksum_lines)
        assert "README.md" in files and "app.py" in files


def test_refine_api_does_not_expose_another_owners_project(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    alice = storage.store_code_project(project("Alice project"), owner_id="alice")
    monkeypatch.setattr(project_engine, "refine_project", lambda *_: None)

    # In local mode, the API's owner is the explicit local account, not Alice.
    response = client.post(
        f"/api/projects/{alice['id']}/refine",
        json={"prompt": "Change one feature"},
    )
    assert response.status_code == 404


def test_saved_project_list_and_detail_endpoints_are_owner_scoped(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    alice = storage.store_code_project(project("Alice saved project"), owner_id="local")
    listed = client.get("/api/projects")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["id"] == alice["id"]
    assert listed.json()["items"][0]["name"] == "Alice saved project"
    assert "files" not in listed.json()["items"][0]

    detail = client.get("/api/projects/" + alice["id"])
    assert detail.status_code == 200
    assert detail.json()["name"] == "Alice saved project"
    assert len(detail.json()["files"]) == 3


def test_project_list_and_detail_do_not_cross_authenticated_owners(tmp_path, monkeypatch):
    from app import auth

    client = make_client(tmp_path, monkeypatch)
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("SUPABASE_URL", "https://unfold-test.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test_key")
    monkeypatch.setattr(auth, "verify_access_token", lambda token: {"alice": "alice", "bob": "bob"}[token])
    alice = storage.store_code_project(project("Alice private source"), owner_id="alice")

    alice_headers = {"Authorization": "Bearer alice"}
    bob_headers = {"Authorization": "Bearer bob"}
    assert client.get("/api/projects", headers=alice_headers).json()["items"][0]["id"] == alice["id"]
    assert client.get("/api/projects", headers=bob_headers).json()["items"] == []
    assert client.get("/api/projects/" + alice["id"], headers=bob_headers).status_code == 404


def test_delete_project_removes_only_the_owner_record_and_snapshots(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "delete-project.sqlite3")
    alice = storage.store_code_project(project("Alice project"), owner_id="alice")
    bob = storage.store_code_project(project("Bob project"), owner_id="bob")
    storage.update_code_project(alice["id"], project("Alice project v2"), owner_id="alice")

    assert storage.delete_code_project(alice["id"], owner_id="bob") is False
    assert storage.get_code_project(alice["id"], owner_id="alice") is not None
    assert storage.delete_code_project(alice["id"], owner_id="alice") is True
    assert storage.get_code_project(alice["id"], owner_id="alice") is None
    assert storage.list_code_project_versions(alice["id"], owner_id="alice") == []
    assert storage.get_code_project(bob["id"], owner_id="bob") is not None


def test_delete_project_api_is_owner_scoped(tmp_path, monkeypatch):
    from app import auth

    client = make_client(tmp_path, monkeypatch)
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("SUPABASE_URL", "https://unfold-test.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test_key")
    monkeypatch.setattr(auth, "verify_access_token", lambda token: {"alice": "alice", "bob": "bob"}[token])
    alice = storage.store_code_project(project("Alice protected project"), owner_id="alice")

    bob_response = client.delete(
        "/api/projects/" + alice["id"],
        headers={"Authorization": "Bearer bob"},
    )
    alice_response = client.delete(
        "/api/projects/" + alice["id"],
        headers={"Authorization": "Bearer alice"},
    )
    assert bob_response.status_code == 404
    assert alice_response.status_code == 200
    assert alice_response.json()["deleted"] is True
