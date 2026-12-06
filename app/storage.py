"""Small SQLite persistence layer for saved materializations."""
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.schema import AppDocument


DB_PATH = Path(os.getenv("DATABASE_PATH", "data/unfold.sqlite3"))


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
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


def store_app(document: AppDocument) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    app_id = str(uuid4())
    payload = document.model_dump(mode="json")
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO applications
            (id, title, summary, document_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (app_id, document.title, document.summary,
             json.dumps(payload, ensure_ascii=False), now, now),
        )
        row = connection.execute(
            "SELECT * FROM applications WHERE id = ?", (app_id,)
        ).fetchone()
    return _to_record(row)


def list_apps() -> list[dict]:
    with _connect() as connection:
        rows = connection.execute(
            "SELECT * FROM applications ORDER BY updated_at DESC"
        ).fetchall()
    return [_to_record(row) for row in rows]


def get_app(app_id: str) -> dict | None:
    with _connect() as connection:
        row = connection.execute(
            "SELECT * FROM applications WHERE id = ?", (app_id,)
        ).fetchone()
    return _to_record(row) if row else None


def update_app(app_id: str, document: AppDocument) -> dict | None:
    now = datetime.now(timezone.utc).isoformat()
    payload = document.model_dump(mode="json")
    with _connect() as connection:
        cursor = connection.execute(
            """
            UPDATE applications
            SET title = ?, summary = ?, document_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (document.title, document.summary,
             json.dumps(payload, ensure_ascii=False), now, app_id),
        )
        if cursor.rowcount == 0:
            return None
        row = connection.execute(
            "SELECT * FROM applications WHERE id = ?", (app_id,)
        ).fetchone()
    return _to_record(row)


def delete_app(app_id: str) -> bool:
    with _connect() as connection:
        cursor = connection.execute(
            "DELETE FROM applications WHERE id = ?", (app_id,)
        )
    return cursor.rowcount > 0
