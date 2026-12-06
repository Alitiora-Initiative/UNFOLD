"""Privacy-safe per-owner AI usage metering and monthly budget reservations.

The ledger uses the same SQLite file as the local application by default. It is
suitable for a single-instance deployment only; shared production metering must
move with the application database to a transactional managed store.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
from uuid import uuid4
import hashlib

from app import database


_owner_context: ContextVar[str | None] = ContextVar("unfold_usage_owner", default=None)


class UsageLimitExceeded(RuntimeError):
    """The account's monthly AI request or token allowance has been reached."""


@contextmanager
def owner_context(owner_id: str):
    token = _owner_context.set(owner_id)
    try:
        yield
    finally:
        _owner_context.reset(token)


def current_owner_id() -> str | None:
    return _owner_context.get()


def _database_path() -> Path:
    configured = os.getenv("USAGE_DATABASE_PATH", "").strip()
    if configured:
        return Path(configured)
    # Share the application's database path, including test-time path overrides.
    try:
        from app import storage
        return Path(storage.DB_PATH)
    except Exception:
        return Path(os.getenv("DATABASE_PATH", "data/unfold.sqlite3"))


def _connect():
    if database.is_postgres_configured():
        return database.connect_postgres()
    path = _database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=15.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 15000")
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS usage_events (
            request_id TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            action TEXT NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            status TEXT NOT NULL,
            prompt_tokens INTEGER NOT NULL DEFAULT 0,
            completion_tokens INTEGER NOT NULL DEFAULT 0,
            reserved_tokens INTEGER NOT NULL DEFAULT 0,
            latency_ms INTEGER,
            error_code TEXT,
            month_key TEXT NOT NULL,
            started_at TEXT NOT NULL,
            finished_at TEXT
        )
        """
    )
    columns = {row["name"] for row in connection.execute("PRAGMA table_info(usage_events)")}
    if "token_source" not in columns:
        connection.execute(
            "ALTER TABLE usage_events ADD COLUMN token_source TEXT NOT NULL DEFAULT 'estimated'"
        )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_usage_owner_month
        ON usage_events(owner_id, month_key, started_at DESC)
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_usage_month_status
        ON usage_events(month_key, status)
        """
    )
    return connection


def _month_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def _limit(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(0, min(value, 100_000_000))


def _safe_message_text(messages: list[dict]) -> str:
    """Count ordinary prompt text while excluding embedded base64 image payloads."""
    parts: list[str] = []

    def walk(value, parent_key: str = ""):
        if isinstance(value, dict):
            for key, child in value.items():
                if key in {"image_url", "image"}:
                    continue
                walk(child, key)
        elif isinstance(value, list):
            for child in value:
                walk(child, parent_key)
        elif isinstance(value, str):
            if value.startswith("data:") or len(value) > 200_000:
                return
            parts.append(value)

    walk(messages)
    return "\n".join(parts)


def estimate_prompt_tokens(messages: list[dict]) -> int:
    # A conservative planning estimate, never represented as provider-reported usage.
    text = _safe_message_text(messages)
    return max(1, (len(text) + 2) // 3)


def reserve_usage(
    *,
    owner_id: str,
    action: str,
    provider: str,
    model: str,
    messages: list[dict],
    max_tokens: int,
) -> tuple[str, int]:
    """Reserve a request and its expected token ceiling atomically."""
    prompt_estimate = estimate_prompt_tokens(messages)
    reservation = prompt_estimate + max(1, int(max_tokens))
    request_limit = _limit("UNFOLD_MONTHLY_MAX_REQUESTS", 120)
    token_limit = _limit("UNFOLD_MONTHLY_MAX_TOKENS", 300_000)
    month = _month_key()
    now = datetime.now(timezone.utc).isoformat()
    request_id = str(uuid4())

    with _connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        if database.is_postgres_configured():
            lock_bytes = hashlib.sha256((owner_id + ":" + month).encode("utf-8")).digest()[:8]
            lock_id = int.from_bytes(lock_bytes, byteorder="big", signed=True)
            connection.execute("SELECT pg_advisory_xact_lock(?)", (lock_id,))
        usage = connection.execute(
            """
            SELECT COUNT(*) AS request_count,
                   COALESCE(SUM(prompt_tokens + completion_tokens + reserved_tokens), 0) AS tokens_used
            FROM usage_events
            WHERE owner_id = ? AND month_key = ?
            """,
            (owner_id, month),
        ).fetchone()
        request_count = int(usage["request_count"])
        tokens_used = int(usage["tokens_used"])

        if request_limit > 0 and request_count >= request_limit:
            raise UsageLimitExceeded(
                "Your monthly AI request allowance has been reached. It resets at the start of the next UTC month."
            )
        if token_limit > 0 and tokens_used + reservation > token_limit:
            raise UsageLimitExceeded(
                "This request would exceed your remaining monthly AI token allowance. Try a shorter prompt or a smaller task."
            )

        connection.execute(
            """
            INSERT INTO usage_events
            (request_id, owner_id, action, provider, model, status,
             prompt_tokens, completion_tokens, reserved_tokens, month_key, started_at)
            VALUES (?, ?, ?, ?, ?, 'pending', ?, 0, ?, ?, ?)
            """,
            (
                request_id, owner_id, action[:40], provider[:40], model[:180],
                prompt_estimate, reservation - prompt_estimate, month, now,
            ),
        )
    return request_id, prompt_estimate


def finish_usage(
    request_id: str,
    *,
    status: str,
    completion_tokens: int = 0,
    provider_prompt_tokens: int | None = None,
    provider_completion_tokens: int | None = None,
    latency_ms: int | None = None,
    error_code: str | None = None,
) -> None:
    """Settle a reservation. No prompt, response, credential or raw error is stored."""
    if status not in {"succeeded", "failed"}:
        raise ValueError("Invalid usage status.")
    completion = max(0, min(int(completion_tokens), 10_000_000))
    latency = None if latency_ms is None else max(0, min(int(latency_ms), 86_400_000))
    with _connect() as connection:
        row = connection.execute(
            "SELECT prompt_tokens FROM usage_events WHERE request_id = ? AND status = 'pending'",
            (request_id,),
        ).fetchone()
        if row is None:
            return
        prompt = int(row["prompt_tokens"])
        if provider_prompt_tokens is not None:
            prompt = max(0, min(int(provider_prompt_tokens), 10_000_000))
        if provider_completion_tokens is not None and status == "succeeded":
            completion = max(0, min(int(provider_completion_tokens), 10_000_000))
        if status == "failed":
            completion = 0
        token_source = (
            "provider_reported"
            if provider_prompt_tokens is not None and provider_completion_tokens is not None
            else "mixed"
            if provider_prompt_tokens is not None or provider_completion_tokens is not None
            else "estimated"
        )
        connection.execute(
            """
            UPDATE usage_events
            SET status = ?, prompt_tokens = ?, completion_tokens = ?,
                reserved_tokens = 0, latency_ms = ?, error_code = ?, finished_at = ?,
                token_source = ?
            WHERE request_id = ? AND status = 'pending'
            """,
            (
                status, prompt, completion, latency,
                (error_code or "")[:80] or None,
                datetime.now(timezone.utc).isoformat(), token_source, request_id,
            ),
        )


def summary(owner_id: str) -> dict:
    """Return only the authenticated owner's monthly totals and recent safe metadata."""
    month = _month_key()
    with _connect() as connection:
        totals = connection.execute(
            """
            SELECT COUNT(*) AS request_count,
                   COALESCE(SUM(prompt_tokens + completion_tokens + reserved_tokens), 0) AS tokens_used,
                   SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed_count,
                   SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending_count,
                   SUM(CASE WHEN token_source = 'provider_reported' THEN 1 ELSE 0 END) AS provider_count,
                   SUM(CASE WHEN token_source IN ('estimated', 'mixed') THEN 1 ELSE 0 END) AS estimated_count
            FROM usage_events
            WHERE owner_id = ? AND month_key = ?
            """,
            (owner_id, month),
        ).fetchone()
        recent = connection.execute(
            """
            SELECT action, provider, model, status, prompt_tokens,
                   completion_tokens, reserved_tokens, latency_ms, started_at, token_source
            FROM usage_events
            WHERE owner_id = ?
            ORDER BY started_at DESC
            LIMIT 12
            """,
            (owner_id,),
        ).fetchall()

    request_limit = _limit("UNFOLD_MONTHLY_MAX_REQUESTS", 120)
    token_limit = _limit("UNFOLD_MONTHLY_MAX_TOKENS", 300_000)
    requests = int(totals["request_count"] or 0)
    tokens = int(totals["tokens_used"] or 0)
    return {
        "period": month,
        "timezone": "UTC",
        "requests_used": requests,
        "requests_limit": request_limit or None,
        "requests_remaining": max(0, request_limit - requests) if request_limit else None,
        "tokens_used": tokens,
        "tokens_limit": token_limit or None,
        "tokens_remaining": max(0, token_limit - tokens) if token_limit else None,
        "failed_requests": int(totals["failed_count"] or 0),
        "in_flight_requests": int(totals["pending_count"] or 0),
        "provider_reported_requests": int(totals["provider_count"] or 0),
        "estimated_or_mixed_requests": int(totals["estimated_count"] or 0),
        "recent": [
            {
                "action": row["action"],
                "provider": row["provider"],
                "model": row["model"],
                "status": row["status"],
                "prompt_tokens": row["prompt_tokens"],
                "completion_tokens": row["completion_tokens"],
                "reserved_tokens": row["reserved_tokens"],
                "latency_ms": row["latency_ms"],
                "started_at": row["started_at"],
                "token_source": row["token_source"],
            }
            for row in recent
        ],
    }
