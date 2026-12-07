"""SQLite persistence with owner-scoped access and versioned source projects."""
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.schema import AppDocument
from app.project_schema import CodeProjectDocument
from app import database


DB_PATH = Path(os.getenv("DATABASE_PATH", "data/unfold.sqlite3"))


def _ensure_column(connection: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
    if column not in columns:
        connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _ensure_embedding_cache_schema(connection: sqlite3.Connection) -> None:
    """Migrate the local cache to a tenant-scoped composite primary key."""
    table_exists = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'embedding_cache'"
    ).fetchone() is not None
    if not table_exists:
        connection.execute(
            """
            CREATE TABLE embedding_cache (
                owner_id TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                vector_json TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (owner_id, content_hash)
            )
            """
        )
    else:
        info = connection.execute("PRAGMA table_info(embedding_cache)").fetchall()
        columns = {row["name"] for row in info}
        primary_key = tuple(
            row["name"] for row in sorted(
                (row for row in info if row["pk"]), key=lambda row: row["pk"]
            )
        )
        if "owner_id" not in columns or primary_key != ("owner_id", "content_hash"):
            connection.execute("ALTER TABLE embedding_cache RENAME TO embedding_cache_legacy")
            connection.execute(
                """
                CREATE TABLE embedding_cache (
                    owner_id TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    vector_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (owner_id, content_hash)
                )
                """
            )
            if "owner_id" in columns:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO embedding_cache
                        (owner_id, content_hash, vector_json, updated_at)
                    SELECT owner_id, content_hash, vector_json, updated_at
                    FROM embedding_cache_legacy
                    """
                )
            else:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO embedding_cache
                        (owner_id, content_hash, vector_json, updated_at)
                    SELECT 'local', content_hash, vector_json, updated_at
                    FROM embedding_cache_legacy
                    """
                )
            connection.execute("DROP TABLE embedding_cache_legacy")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_embedding_cache_owner_updated "
        "ON embedding_cache(owner_id, updated_at DESC)"
    )


def _connect():
    if database.is_postgres_configured():
        return database.connect_postgres()
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH, timeout=8.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 8000")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA synchronous = NORMAL")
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
    _ensure_column(connection, "applications", "version_number", "INTEGER NOT NULL DEFAULT 1")
    _ensure_column(connection, "code_projects", "owner_id", "TEXT NOT NULL DEFAULT 'local'")
    _ensure_column(connection, "code_projects", "version_number", "INTEGER NOT NULL DEFAULT 1")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_applications_owner_updated ON applications(owner_id, updated_at DESC)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_code_projects_owner_created ON code_projects(owner_id, created_at DESC)"
    )
    application_versions_existed = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'application_versions'"
    ).fetchone() is not None
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS application_versions (
            app_id TEXT NOT NULL,
            owner_id TEXT NOT NULL,
            version_number INTEGER NOT NULL,
            title TEXT NOT NULL,
            summary TEXT NOT NULL,
            document_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            restored_from INTEGER,
            PRIMARY KEY (app_id, owner_id, version_number)
        )
        """
    )
    if not application_versions_existed:
        connection.execute(
            """
            INSERT OR IGNORE INTO application_versions
            (app_id, owner_id, version_number, title, summary, document_json, created_at)
            SELECT id, owner_id, version_number, title, summary, document_json, created_at
            FROM applications
            """
        )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_application_versions_owner
        ON application_versions(owner_id, app_id, version_number DESC)
        """
    )
    project_versions_existed = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'project_versions'"
    ).fetchone() is not None
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS project_versions (
            project_id TEXT NOT NULL,
            owner_id TEXT NOT NULL,
            version_number INTEGER NOT NULL,
            name TEXT NOT NULL,
            summary TEXT NOT NULL,
            stack TEXT NOT NULL,
            files_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            restored_from INTEGER,
            PRIMARY KEY (project_id, owner_id, version_number)
        )
        """
    )
    # Backfill legacy projects once, when the history table is first created.
    if not project_versions_existed:
        connection.execute(
            """
            INSERT OR IGNORE INTO project_versions
            (project_id, owner_id, version_number, name, summary, stack, files_json, created_at)
            SELECT id, owner_id, version_number, name, summary, stack, files_json, created_at
            FROM code_projects
            """
        )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_project_versions_owner
        ON project_versions(owner_id, project_id, version_number DESC)
        """
    )
    _ensure_embedding_cache_schema(connection)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS extension_packages (
            id TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            slug TEXT NOT NULL,
            name TEXT NOT NULL,
            summary TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('command', 'formula', 'template', 'mechanic')),
            version TEXT NOT NULL,
            manifest_json TEXT NOT NULL,
            digest TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('draft', 'submitted', 'published', 'rejected')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            submitted_at TEXT,
            reviewed_at TEXT,
            reviewer_id TEXT,
            review_note TEXT,
            UNIQUE(owner_id, slug, version)
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_extension_packages_public ON extension_packages(status, kind, updated_at DESC)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_extension_packages_owner ON extension_packages(owner_id, updated_at DESC)"
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS extension_installs (
            owner_id TEXT NOT NULL,
            package_id TEXT NOT NULL REFERENCES extension_packages(id) ON DELETE CASCADE,
            installed_at TEXT NOT NULL,
            PRIMARY KEY (owner_id, package_id)
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_extension_installs_package ON extension_installs(package_id, owner_id)"
    )
    connection.commit()
    return connection


def _to_record(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "summary": row["summary"],
        "document": json.loads(row["document_json"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "version_number": row["version_number"],
    }


def _insert_app_version(
    connection: sqlite3.Connection,
    *,
    app_id: str,
    owner_id: str,
    version_number: int,
    document: AppDocument,
    created_at: str,
    restored_from: int | None = None,
) -> None:
    payload = document.model_dump(mode="json")
    connection.execute(
        """
        INSERT INTO application_versions
        (app_id, owner_id, version_number, title, summary, document_json, created_at, restored_from)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            app_id, owner_id, version_number, document.title, document.summary,
            json.dumps(payload, ensure_ascii=False), created_at, restored_from,
        ),
    )


def store_app(document: AppDocument, owner_id: str = "local") -> dict:
    now = datetime.now(timezone.utc).isoformat()
    app_id = str(uuid4())
    payload = document.model_dump(mode="json")
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO applications
            (id, title, summary, document_json, created_at, updated_at, owner_id, version_number)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (app_id, document.title, document.summary,
             json.dumps(payload, ensure_ascii=False), now, now, owner_id),
        )
        _insert_app_version(
            connection,
            app_id=app_id,
            owner_id=owner_id,
            version_number=1,
            document=document,
            created_at=now,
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
        connection.execute("BEGIN IMMEDIATE")
        current = connection.execute(
            "SELECT version_number FROM applications WHERE id = ? AND owner_id = ? /*LOCK_ROW*/",
            (app_id, owner_id),
        ).fetchone()
        if current is None:
            return None
        next_version = int(current["version_number"]) + 1
        connection.execute(
            """
            UPDATE applications
            SET title = ?, summary = ?, document_json = ?, updated_at = ?, version_number = ?
            WHERE id = ? AND owner_id = ?
            """,
            (
                document.title, document.summary, json.dumps(payload, ensure_ascii=False),
                now, next_version, app_id, owner_id,
            ),
        )
        _insert_app_version(
            connection,
            app_id=app_id,
            owner_id=owner_id,
            version_number=next_version,
            document=document,
            created_at=now,
        )
        row = connection.execute(
            "SELECT * FROM applications WHERE id = ? AND owner_id = ?",
            (app_id, owner_id),
        ).fetchone()
    return _to_record(row)


def list_app_versions(app_id: str, owner_id: str = "local") -> list[dict]:
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT version_number, title, summary, created_at, restored_from,
                   length(document_json) AS document_bytes
            FROM application_versions
            WHERE app_id = ? AND owner_id = ?
            ORDER BY version_number DESC
            """,
            (app_id, owner_id),
        ).fetchall()
    return [
        {
            "version_number": row["version_number"],
            "title": row["title"],
            "summary": row["summary"],
            "created_at": row["created_at"],
            "restored_from": row["restored_from"],
            "document_bytes": row["document_bytes"],
        }
        for row in rows
    ]


def restore_app_version(
    app_id: str,
    version_number: int,
    owner_id: str = "local",
) -> dict | None:
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        current = connection.execute(
            "SELECT version_number FROM applications WHERE id = ? AND owner_id = ? /*LOCK_ROW*/",
            (app_id, owner_id),
        ).fetchone()
        target = connection.execute(
            """
            SELECT * FROM application_versions
            WHERE app_id = ? AND owner_id = ? AND version_number = ?
            """,
            (app_id, owner_id, version_number),
        ).fetchone()
        if current is None or target is None:
            return None
        next_version = int(current["version_number"]) + 1
        document = AppDocument.model_validate(json.loads(target["document_json"]))
        connection.execute(
            """
            UPDATE applications
            SET title = ?, summary = ?, document_json = ?, updated_at = ?, version_number = ?
            WHERE id = ? AND owner_id = ?
            """,
            (
                document.title, document.summary, target["document_json"],
                now, next_version, app_id, owner_id,
            ),
        )
        _insert_app_version(
            connection,
            app_id=app_id,
            owner_id=owner_id,
            version_number=next_version,
            document=document,
            created_at=now,
            restored_from=version_number,
        )
        row = connection.execute(
            "SELECT * FROM applications WHERE id = ? AND owner_id = ?",
            (app_id, owner_id),
        ).fetchone()
    return _to_record(row)


def delete_app(app_id: str, owner_id: str = "local") -> bool:
    with _connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        cursor = connection.execute(
            "DELETE FROM applications WHERE id = ? AND owner_id = ?",
            (app_id, owner_id),
        )
        if cursor.rowcount == 0:
            return False
        connection.execute(
            "DELETE FROM application_versions WHERE app_id = ? AND owner_id = ?",
            (app_id, owner_id),
        )
    return True


def _project_files_json(document: CodeProjectDocument) -> str:
    return json.dumps(
        [item.model_dump(mode="json") for item in document.files],
        ensure_ascii=False,
    )


def _to_project_record(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "summary": row["summary"],
        "stack": row["stack"],
        "files": json.loads(row["files_json"]),
        "created_at": row["created_at"],
        "version_number": row["version_number"],
    }


def _insert_project_version(
    connection: sqlite3.Connection,
    *,
    project_id: str,
    owner_id: str,
    version_number: int,
    name: str,
    summary: str,
    stack: str,
    files_json: str,
    created_at: str,
    restored_from: int | None = None,
) -> None:
    connection.execute(
        """
        INSERT INTO project_versions
        (project_id, owner_id, version_number, name, summary, stack, files_json, created_at, restored_from)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            project_id, owner_id, version_number, name, summary, stack,
            files_json, created_at, restored_from,
        ),
    )


def store_code_project(document: CodeProjectDocument, owner_id: str = "local") -> dict:
    now = datetime.now(timezone.utc).isoformat()
    project_id = str(uuid4())
    payload = _project_files_json(document)
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO code_projects
            (id, name, summary, stack, files_json, created_at, owner_id, version_number)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (project_id, document.name, document.summary, document.stack, payload, now, owner_id),
        )
        _insert_project_version(
            connection,
            project_id=project_id,
            owner_id=owner_id,
            version_number=1,
            name=document.name,
            summary=document.summary,
            stack=document.stack,
            files_json=payload,
            created_at=now,
        )
        row = connection.execute(
            "SELECT * FROM code_projects WHERE id = ? AND owner_id = ?",
            (project_id, owner_id),
        ).fetchone()
    return _to_project_record(row)


def list_code_projects(owner_id: str = "local") -> list[dict]:
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT id, name, summary, stack, created_at, version_number
            FROM code_projects
            WHERE owner_id = ?
            ORDER BY created_at DESC
            """,
            (owner_id,),
        ).fetchall()
    return [
        {
            "id": row["id"],
            "name": row["name"],
            "summary": row["summary"],
            "stack": row["stack"],
            "created_at": row["created_at"],
            "version_number": row["version_number"],
        }
        for row in rows
    ]


def get_code_project(project_id: str, owner_id: str = "local") -> dict | None:
    with _connect() as connection:
        row = connection.execute(
            "SELECT * FROM code_projects WHERE id = ? AND owner_id = ?",
            (project_id, owner_id),
        ).fetchone()
    return _to_project_record(row) if row else None


def delete_code_project(project_id: str, owner_id: str = "local") -> bool:
    with _connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        cursor = connection.execute(
            "DELETE FROM code_projects WHERE id = ? AND owner_id = ?",
            (project_id, owner_id),
        )
        if cursor.rowcount == 0:
            return False
        connection.execute(
            "DELETE FROM project_versions WHERE project_id = ? AND owner_id = ?",
            (project_id, owner_id),
        )
    return True


def update_code_project(
    project_id: str,
    document: CodeProjectDocument,
    owner_id: str = "local",
) -> dict | None:
    now = datetime.now(timezone.utc).isoformat()
    payload = _project_files_json(document)
    with _connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        current = connection.execute(
            "SELECT version_number FROM code_projects WHERE id = ? AND owner_id = ? /*LOCK_ROW*/",
            (project_id, owner_id),
        ).fetchone()
        if current is None:
            return None
        next_version = int(current["version_number"]) + 1
        connection.execute(
            """
            UPDATE code_projects
            SET name = ?, summary = ?, stack = ?, files_json = ?, version_number = ?
            WHERE id = ? AND owner_id = ?
            """,
            (
                document.name, document.summary, document.stack, payload,
                next_version, project_id, owner_id,
            ),
        )
        _insert_project_version(
            connection,
            project_id=project_id,
            owner_id=owner_id,
            version_number=next_version,
            name=document.name,
            summary=document.summary,
            stack=document.stack,
            files_json=payload,
            created_at=now,
        )
        row = connection.execute(
            "SELECT * FROM code_projects WHERE id = ? AND owner_id = ?",
            (project_id, owner_id),
        ).fetchone()
    return _to_project_record(row)


def list_code_project_versions(project_id: str, owner_id: str = "local") -> list[dict]:
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT version_number, name, summary, stack, created_at, restored_from,
                   length(files_json) AS source_bytes
            FROM project_versions
            WHERE project_id = ? AND owner_id = ?
            ORDER BY version_number DESC
            """,
            (project_id, owner_id),
        ).fetchall()
    return [
        {
            "version_number": row["version_number"],
            "name": row["name"],
            "summary": row["summary"],
            "stack": row["stack"],
            "created_at": row["created_at"],
            "restored_from": row["restored_from"],
            "source_bytes": row["source_bytes"],
        }
        for row in rows
    ]


def restore_code_project_version(
    project_id: str,
    version_number: int,
    owner_id: str = "local",
) -> dict | None:
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        current = connection.execute(
            "SELECT version_number FROM code_projects WHERE id = ? AND owner_id = ? /*LOCK_ROW*/",
            (project_id, owner_id),
        ).fetchone()
        target = connection.execute(
            """
            SELECT * FROM project_versions
            WHERE project_id = ? AND owner_id = ? AND version_number = ?
            """,
            (project_id, owner_id, version_number),
        ).fetchone()
        if current is None or target is None:
            return None

        next_version = int(current["version_number"]) + 1
        connection.execute(
            """
            UPDATE code_projects
            SET name = ?, summary = ?, stack = ?, files_json = ?, version_number = ?
            WHERE id = ? AND owner_id = ?
            """,
            (
                target["name"], target["summary"], target["stack"],
                target["files_json"], next_version, project_id, owner_id,
            ),
        )
        _insert_project_version(
            connection,
            project_id=project_id,
            owner_id=owner_id,
            version_number=next_version,
            name=target["name"],
            summary=target["summary"],
            stack=target["stack"],
            files_json=target["files_json"],
            created_at=now,
            restored_from=version_number,
        )
        row = connection.execute(
            "SELECT * FROM code_projects WHERE id = ? AND owner_id = ?",
            (project_id, owner_id),
        ).fetchone()
    return _to_project_record(row)


def get_cached_embedding(owner_id: str, content_hash: str) -> list[float] | None:
    if not owner_id or not owner_id.strip():
        raise ValueError("An owner ID is required to read an embedding cache entry.")
    with _connect() as connection:
        row = connection.execute(
            "SELECT vector_json FROM embedding_cache WHERE owner_id = ? AND content_hash = ?",
            (owner_id, content_hash),
        ).fetchone()
    return json.loads(row["vector_json"]) if row else None


def set_cached_embedding(owner_id: str, content_hash: str, vector: list[float]) -> None:
    if not owner_id or not owner_id.strip():
        raise ValueError("An owner ID is required to write an embedding cache entry.")
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO embedding_cache (owner_id, content_hash, vector_json, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(owner_id, content_hash) DO UPDATE SET
                vector_json = excluded.vector_json,
                updated_at = excluded.updated_at
            """,
            (owner_id, content_hash, json.dumps(vector), now),
        )
