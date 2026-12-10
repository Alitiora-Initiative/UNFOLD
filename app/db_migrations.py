"""Versioned PostgreSQL schema migrations."""
from datetime import datetime, timezone
from pathlib import Path
import re

from app import database

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations" / "postgres"
LOCK_ID = 7419202606


def split_sql_statements(script: str) -> list[str]:
    """Split PostgreSQL SQL without cutting comments, quoted strings or dollar blocks."""
    statements: list[str] = []
    current: list[str] = []
    index = 0
    in_single_quote = False
    in_escape_string = False
    in_double_quote = False
    in_line_comment = False
    block_depth = 0
    dollar_tag: str | None = None

    while index < len(script):
        char = script[index]
        following = script[index:index + 2]

        if in_line_comment:
            current.append(char)
            if char in "\r\n":
                in_line_comment = False
            index += 1
            continue

        if block_depth:
            if following == "/*":
                current.extend(("/", "*"))
                block_depth += 1
                index += 2
            elif following == "*/":
                current.extend(("*", "/"))
                block_depth -= 1
                index += 2
            else:
                current.append(char)
                index += 1
            continue

        if dollar_tag is not None:
            if script.startswith(dollar_tag, index):
                current.append(dollar_tag)
                index += len(dollar_tag)
                dollar_tag = None
            else:
                current.append(char)
                index += 1
            continue

        if in_single_quote:
            current.append(char)
            if in_escape_string and char == "\\" and index + 1 < len(script):
                current.append(script[index + 1])
                index += 2
            elif char == "'":
                if index + 1 < len(script) and script[index + 1] == "'":
                    current.append("'")
                    index += 2
                else:
                    in_single_quote = False
                    index += 1
            else:
                index += 1
            continue

        if in_double_quote:
            current.append(char)
            if char == '"':
                if index + 1 < len(script) and script[index + 1] == '"':
                    current.append('"')
                    index += 2
                else:
                    in_double_quote = False
                    index += 1
            else:
                index += 1
            continue

        if following == "--":
            current.extend(("-", "-"))
            in_line_comment = True
            index += 2
            continue
        if following == "/*":
            current.extend(("/", "*"))
            block_depth = 1
            index += 2
            continue
        if char == "'":
            in_single_quote = True
            # PostgreSQL E'...' strings interpret backslash escapes.
            in_escape_string = index > 0 and script[index - 1] in "eE" and (
                index < 2 or not (script[index - 2].isalnum() or script[index - 2] == "_")
            )
            current.append(char)
            index += 1
            continue
        if char == '"':
            in_double_quote = True
            current.append(char)
            index += 1
            continue
        if char == "$":
            match = re.match(r"\$(?:[A-Za-z_][A-Za-z0-9_]*)?\$", script[index:])
            if match:
                dollar_tag = match.group(0)
                current.append(dollar_tag)
                index += len(dollar_tag)
                continue
        if char == ";":
            statement = "".join(current).strip()
            if statement:
                statements.append(statement)
            current = []
            index += 1
            continue

        current.append(char)
        index += 1

    if block_depth:
        raise ValueError("PostgreSQL migration contains an unterminated block comment.")
    if in_single_quote or in_double_quote or dollar_tag is not None:
        raise ValueError("PostgreSQL migration contains an unterminated quoted value or dollar block.")

    tail = "".join(current).strip()
    if tail:
        statements.append(tail)
    return statements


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
            statements = split_sql_statements(path.read_text(encoding="utf-8"))
            for statement in statements:
                connection.execute(statement)
            connection.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (version, path.name, datetime.now(timezone.utc).isoformat()),
            )
            applied_now.append(version)
    return applied_now
