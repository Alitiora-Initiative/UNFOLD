"""Versioned PostgreSQL schema migrations."""
from datetime import datetime, timezone
from pathlib import Path

from app import database

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations" / "postgres"
LOCK_ID = 7419202606


def split_sql_statements(sql: str) -> list[str]:
    """Split PostgreSQL SQL without treating quoted/comment semicolons as terminators.

    This small lexical scanner handles single/double-quoted strings, escaped
    quote delimiters, line and nested block comments, and dollar-quoted
    function bodies. It intentionally does not try to parse SQL grammar.
    """
    statements: list[str] = []
    current: list[str] = []
    index = 0
    length = len(sql)
    state = "normal"
    dollar_delimiter = ""
    block_depth = 0

    while index < length:
        char = sql[index]
        following = sql[index + 1] if index + 1 < length else ""

        if state == "line_comment":
            current.append(char)
            index += 1
            if char == "\\n":
                state = "normal"
            continue

        if state == "block_comment":
            if char == "/" and following == "*":
                current.extend((char, following))
                block_depth += 1
                index += 2
            elif char == "*" and following == "/":
                current.extend((char, following))
                block_depth -= 1
                index += 2
                if block_depth == 0:
                    state = "normal"
            else:
                current.append(char)
                index += 1
            continue

        if state == "single_quote":
            current.append(char)
            index += 1
            if char == "'" and following == "'":
                current.append(following)
                index += 1
            elif char == "'":
                state = "normal"
            elif char == "\\\\" and index < length:
                current.append(sql[index])
                index += 1
            continue

        if state == "double_quote":
            current.append(char)
            index += 1
            if char == '"' and following == '"':
                current.append(following)
                index += 1
            elif char == '"':
                state = "normal"
            continue

        if state == "dollar_quote":
            if sql.startswith(dollar_delimiter, index):
                current.append(dollar_delimiter)
                index += len(dollar_delimiter)
                state = "normal"
            else:
                current.append(char)
                index += 1
            continue

        # Normal SQL text.
        if char == "-" and following == "-":
            current.extend((char, following))
            index += 2
            state = "line_comment"
        elif char == "/" and following == "*":
            current.extend((char, following))
            index += 2
            block_depth = 1
            state = "block_comment"
        elif char == "'":
            current.append(char)
            index += 1
            state = "single_quote"
        elif char == '"':
            current.append(char)
            index += 1
            state = "double_quote"
        elif char == "$":
            end = sql.find("$", index + 1)
            if end >= 0:
                tag = sql[index + 1:end]
                if tag == "" or (tag[0].isalpha() or tag[0] == "_") and all(
                    item.isalnum() or item == "_" for item in tag
                ):
                    dollar_delimiter = sql[index:end + 1]
                    current.append(dollar_delimiter)
                    index = end + 1
                    state = "dollar_quote"
                else:
                    current.append(char)
                    index += 1
            else:
                current.append(char)
                index += 1
        elif char == ";":
            statement = "".join(current).strip()
            if statement:
                statements.append(statement)
            current.clear()
            index += 1
        else:
            current.append(char)
            index += 1

    statement = "".join(current).strip()
    if statement:
        statements.append(statement)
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
