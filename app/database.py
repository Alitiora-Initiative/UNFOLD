"""Shared database configuration and pooled PostgreSQL connections."""
import os
from threading import RLock
from typing import Any
from urllib.parse import parse_qs, urlsplit

_POOL_LOCK = RLock()
_POOL = None
_POOL_URL: str | None = None


def database_url() -> str:
    return os.getenv("DATABASE_URL", "").strip()


def is_postgres_configured() -> bool:
    url = database_url().lower()
    if not url:
        return False
    if url.startswith(("postgres://", "postgresql://")):
        return True
    raise RuntimeError("DATABASE_URL must use postgres:// or postgresql://, or be left blank for SQLite.")


def backend_name() -> str:
    return "postgresql" if is_postgres_configured() else "sqlite"


def validate_configuration() -> None:
    production = os.getenv("APP_ENV", "development").strip().lower() in {"production", "prod"}
    if not is_postgres_configured():
        if production:
            raise RuntimeError("Production deployments require DATABASE_URL for durable PostgreSQL storage.")
        return

    parsed = urlsplit(database_url())
    is_local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if production and parsed.hostname and not is_local:
        sslmode = parse_qs(parsed.query).get("sslmode", [""])[0].lower()
        if sslmode not in {"require", "verify-ca", "verify-full"}:
            raise RuntimeError(
                "Production DATABASE_URL must specify sslmode=require, verify-ca or verify-full."
            )


def _get_pool():
    global _POOL, _POOL_URL
    validate_configuration()
    url = database_url()
    with _POOL_LOCK:
        if _POOL is None or _POOL_URL != url:
            if _POOL is not None:
                _POOL.close()
            try:
                from psycopg.rows import dict_row
                from psycopg_pool import ConnectionPool
            except ImportError as exc:
                raise RuntimeError(
                    "PostgreSQL support is not installed. Install the UNFOLD requirements."
                ) from exc
            try:
                max_size = int(os.getenv("DB_POOL_MAX_SIZE", "10"))
            except ValueError:
                max_size = 10
            _POOL = ConnectionPool(
                conninfo=url,
                min_size=1,
                max_size=max(2, min(max_size, 40)),
                timeout=10,
                max_lifetime=1800,
                kwargs={
                    "connect_timeout": 5,
                    "application_name": "unfold-api",
                    "prepare_threshold": None,
                    "row_factory": dict_row,
                },
                open=True,
            )
            _POOL_URL = url
        return _POOL


class PostgresConnection:
    """Qmark-compatible connection lease around Psycopg 3's transaction pool."""

    def __init__(self, pool):
        self._manager = pool.connection()
        self._connection = None

    def __enter__(self):
        self._connection = self._manager.__enter__()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return self._manager.__exit__(exc_type, exc_value, traceback)

    def execute(self, sql: str, params: Any = None):
        if self._connection is None:
            raise RuntimeError("Use database connections inside a with block.")
        query = sql.strip()
        if query.upper() == "BEGIN IMMEDIATE":
            query = "BEGIN"
        query = query.replace("/*LOCK_ROW*/", "FOR UPDATE")
        query = query.replace("?", "%s")
        return self._connection.execute(query, params or ())


def connect_postgres() -> PostgresConnection:
    return PostgresConnection(_get_pool())


def close_postgres_pool() -> None:
    global _POOL, _POOL_URL
    with _POOL_LOCK:
        if _POOL is not None:
            _POOL.close()
        _POOL = None
        _POOL_URL = None


def check_connection() -> None:
    validate_configuration()
    if is_postgres_configured():
        with connect_postgres() as connection:
            connection.execute("SELECT 1").fetchone()
        return
    from app import storage
    with storage._connect() as connection:
        connection.execute("SELECT 1").fetchone()
