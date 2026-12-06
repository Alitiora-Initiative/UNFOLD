"""Versioned PostgreSQL schema migrations."""
from datetime import datetime, timezone
from pathlib import Path

from app import database

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations" / "postgres"
LOCK_ID = 7419202606


def apply_migrations() -> list[int]:
    """Apply checked-in migrations under one transaction-scoped advisory lock."""
    if not database.is_postgres_configured():
        return []

    applied_now: list[int] = []
    with database.connect_postgres() as connection:
        connection.execute("SELECT pg_advisory_xact_lock(?)", (LOCK_ID,))
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )
            """
        )
        applied = {
            int(row["version"])
            for row in connection.execute(
                "SELECT version FROM schema_migrations"
            ).fetchall()
        }
        for path in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql")):
            version = int(path.name.split("_", 1)[0])
            if version in applied:
                continue
            statements = [
                statement.strip()
                for statement in path.read_text(encoding="utf-8").split(";")
                if statement.strip()
            ]
            for statement in statements:
                connection.execute(statement)
            connection.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (version, path.name, datetime.now(timezone.utc).isoformat()),
            )
            applied_now.append(version)
    return applied_now
