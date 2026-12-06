"""SQLite persistence with owner-scoped access for user data."""
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.schema import AppDocument
from app.project_schema import CodeProjectDocument


DB_PATH = Path(os.getenv("DATABASE_PATH", "data/unfold.sqlite3"))


def _ensure_column(connection: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
    if column not in columns:
        connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS applications (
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
        CREATE TABLE IF NOT EXISTS code_projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            summary TEXT NOT NULL,
            stack TEXT NOT NULL,
            files_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    _ensure_column(connection, "applications", "owner_id", "TEXT NOT NULL DEFAULT 'local'")
    _ensure_column(connection, "code_projects", "owner_id", "TEXT NOT NULL DEFAULT 'local'")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_applications_owner_updated ON applications(owner_id, updated_at DESC)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_code_projects_owner_created ON code_projects(owner_id, created_at DESC)"
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS embedding_cache (
            content_hash TEXT PRIMARY KEY,
            vector_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    return connection


def _to_record(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "summary": row["summary"],
        "document": json.loads(row["document_json"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def store_app(document: AppDocument, owner_id: str = "local") -> dict:
    now = datetime.now(timezone.utc).isoformat()
    app_id = str(uuid4())
    payload = document.model_dump(mode="json")
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO applications
            (id, title, summary, document_json, created_at, updated_at, owner_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (app_id, document.title, document.summary,
             json.dumps(payload, ensure_ascii=False), now, now, owner_id),
        )
        row = connection.execute(
            "SELECT * FROM applications WHERE id = ? AND owner_id = ?",
            (app_id, owner_id),
        ).fetchone()
    return _to_record(row)


def list_apps(owner_id: str = "local") -> list[dict]:
    with _connect() as connection:
        rows = connection.execute(
            "SELECT * FROM applications WHERE owner_id = ? ORDER BY updated_at DESC",
            (owner_id,),
        ).fetchall()
    return [_to_record(row) for row in rows]


def get_app(app_id: str, owner_id: str = "local") -> dict | None:
    with _connect() as connection:
        row = connection.execute(
            "SELECT * FROM applications WHERE id = ? AND owner_id = ?",
            (app_id, owner_id),
        ).fetchone()
    return _to_record(row) if row else None


def update_app(app_id: str, document: AppDocument, owner_id: str = "local") -> dict | None:
    now = datetime.now(timezone.utc).isoformat()
    payload = document.model_dump(mode="json")
    with _connect() as connection:
        cursor = connection.execute(
            """
            UPDATE applications
            SET title = ?, summary = ?, document_json = ?, updated_at = ?
            WHERE id = ? AND owner_id = ?
            """,
            (document.title, document.summary,
             json.dumps(payload, ensure_ascii=False), now, app_id, owner_id),
        )
        if cursor.rowcount == 0:
            return None
        row = connection.execute(
            "SELECT * FROM applications WHERE id = ? AND owner_id = ?",
            (app_id, owner_id),
        ).fetchone()
    return _to_record(row)


def delete_app(app_id: str, owner_id: str = "local") -> bool:
    with _connect() as connection:
        cursor = connection.execute(
            "DELETE FROM applications WHERE id = ? AND owner_id = ?",
            (app_id, owner_id),
        )
    return cursor.rowcount > 0


def store_code_project(document: CodeProjectDocument, owner_id: str = "local") -> dict:
    now = datetime.now(timezone.utc).isoformat()
    project_id = str(uuid4())
    payload = [item.model_dump(mode="json") for item in document.files]
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO code_projects
            (id, name, summary, stack, files_json, created_at, owner_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (project_id, document.name, document.summary, document.stack,
             json.dumps(payload, ensure_ascii=False), now, owner_id),
        )
        row = connection.execute(
            "SELECT * FROM code_projects WHERE id = ? AND owner_id = ?",
            (project_id, owner_id),
        ).fetchone()
    return _to_project_record(row)


def _to_project_record(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "summary": row["summary"],
        "stack": row["stack"],
        "files": json.loads(row["files_json"]),
        "created_at": row["created_at"],
    }


def get_code_project(project_id: str, owner_id: str = "local") -> dict | None:
    with _connect() as connection:
        row = connection.execute(
            "SELECT * FROM code_projects WHERE id = ? AND owner_id = ?",
            (project_id, owner_id),
        ).fetchone()
    return _to_project_record(row) if row else None


def get_cached_embedding(content_hash: str) -> list[float] | None:
    with _connect() as connection:
        row = connection.execute(
            "SELECT vector_json FROM embedding_cache WHERE content_hash = ?",
            (content_hash,),
        ).fetchone()
    return json.loads(row["vector_json"]) if row else None


def set_cached_embedding(content_hash: str, vector: list[float]) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO embedding_cache (content_hash, vector_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(content_hash) DO UPDATE SET
                vector_json = excluded.vector_json,
                updated_at = excluded.updated_at
            """,
            (content_hash, json.dumps(vector), now),
        )
