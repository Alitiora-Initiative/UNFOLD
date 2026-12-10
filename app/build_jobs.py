"""Durable, owner-scoped Build & Verify queue.

Jobs contain an immutable source snapshot. Workers require PostgreSQL and claim
jobs with FOR UPDATE SKIP LOCKED; SQLite is supported only for API unit tests.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from uuid import uuid4

from app import capabilities, database, storage
from app.project_schema import CodeProjectDocument

MAX_LOG_CHARS = 24_000
MAX_ACTIVE_PER_OWNER = 5
MAX_ATTEMPTS = 2


class BuildQueueLimitExceeded(ValueError):
    """The owner already has the maximum number of active builds."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect():
    if database.is_postgres_configured():
        return database.connect_postgres()
    connection = storage._connect()
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS build_jobs (
            id TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            project_version INTEGER NOT NULL,
            project_name TEXT NOT NULL,
            stack TEXT NOT NULL,
            source_json TEXT NOT NULL,
            status TEXT NOT NULL,
            queued_at TEXT NOT NULL,
            started_at TEXT,
            heartbeat_at TEXT,
            finished_at TEXT,
            worker_id TEXT,
            attempts INTEGER NOT NULL DEFAULT 0,
            exit_code INTEGER,
            duration_ms INTEGER,
            logs TEXT NOT NULL DEFAULT '',
            error_code TEXT,
            cancel_requested INTEGER NOT NULL DEFAULT 0,
            contract_version INTEGER NOT NULL DEFAULT 1,
            snapshot_digest TEXT NOT NULL DEFAULT '',
            runner_profile TEXT NOT NULL DEFAULT '',
            result_digest TEXT
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_build_jobs_owner_queued ON build_jobs(owner_id, queued_at DESC)"
    )
    for column, definition in (
        ("contract_version", "INTEGER NOT NULL DEFAULT 1"),
        ("snapshot_digest", "TEXT NOT NULL DEFAULT ''"),
        ("runner_profile", "TEXT NOT NULL DEFAULT ''"),
        ("result_digest", "TEXT"),
    ):
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(build_jobs)")}
        if column not in columns:
            connection.execute(f"ALTER TABLE build_jobs ADD COLUMN {column} {definition}")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_build_jobs_status_heartbeat ON build_jobs(status, heartbeat_at)"
    )
    connection.commit()
    return connection


def _row_to_public(row) -> dict:
    return {
        "id": row["id"],
        "contract_version": int(row["contract_version"]),
        "snapshot_digest": row["snapshot_digest"],
        "runner_profile": row["runner_profile"],
        "result_digest": row["result_digest"],
        "project_id": row["project_id"],
        "project_version": int(row["project_version"]),
        "project_name": row["project_name"],
        "stack": row["stack"],
        "status": row["status"],
        "queued_at": row["queued_at"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
        "attempts": int(row["attempts"]),
        "exit_code": row["exit_code"],
        "duration_ms": row["duration_ms"],
        "logs": (row["logs"] or "")[-MAX_LOG_CHARS:],
        "error_code": row["error_code"],
        "cancel_requested": bool(row["cancel_requested"]),
    }


def create_job(
    *,
    owner_id: str,
    project_id: str,
    project: dict,
) -> dict:
    """Queue a validated, immutable project snapshot for isolated checks."""
    document = CodeProjectDocument(
        name=project["name"],
        summary=project["summary"],
        stack=project["stack"],
        files=project["files"],
    )
    source = json.dumps(
        {"name": document.name, "summary": document.summary, "stack": document.stack,
         "files": [file.model_dump(mode="json") for file in document.files]},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    source_digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    runner_profile = capabilities.detect_runner_profile([file.path for file in document.files])
    now = _now()
    job_id = str(uuid4())
    with _connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        if database.is_postgres_configured():
            lock_bytes = hashlib.sha256(("build:" + owner_id).encode("utf-8")).digest()[:8]
            lock_id = int.from_bytes(lock_bytes, byteorder="big", signed=True)
            connection.execute("SELECT pg_advisory_xact_lock(?)", (lock_id,))
        active = connection.execute(
            """
            SELECT COUNT(*) AS count FROM build_jobs
            WHERE owner_id = ? AND status IN ('queued', 'running')
            """,
            (owner_id,),
        ).fetchone()
        if int(active["count"]) >= MAX_ACTIVE_PER_OWNER:
            raise BuildQueueLimitExceeded("You already have five queued or running builds. Wait for one to finish.")
        connection.execute(
            """
            INSERT INTO build_jobs
            (id, owner_id, project_id, project_version, project_name, stack,
             source_json, status, queued_at, logs, contract_version, snapshot_digest,
             runner_profile)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', ?, '', 1, ?, ?)
            """,
            (
                job_id, owner_id, project_id, int(project["version_number"]),
                document.name, document.stack, source, now, source_digest, runner_profile,
            ),
        )
        row = connection.execute(
            "SELECT * FROM build_jobs WHERE id = ? AND owner_id = ?",
            (job_id, owner_id),
        ).fetchone()
    return _row_to_public(row)


def get_job(job_id: str, owner_id: str) -> dict | None:
    with _connect() as connection:
        row = connection.execute(
            "SELECT * FROM build_jobs WHERE id = ? AND owner_id = ?",
            (job_id, owner_id),
        ).fetchone()
    return _row_to_public(row) if row else None


def list_project_jobs(project_id: str, owner_id: str, limit: int = 10) -> list[dict]:
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT * FROM build_jobs
            WHERE project_id = ? AND owner_id = ?
            ORDER BY queued_at DESC LIMIT ?
            """,
            (project_id, owner_id, max(1, min(int(limit), 20))),
        ).fetchall()
    return [_row_to_public(row) for row in rows]


def cancel_job(job_id: str, owner_id: str) -> dict | None:
    now = _now()
    with _connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT status FROM build_jobs WHERE id = ? AND owner_id = ? /*LOCK_ROW*/",
            (job_id, owner_id),
        ).fetchone()
        if row is None:
            return None
        status = row["status"]
        if status == "queued":
            connection.execute(
                """
                UPDATE build_jobs SET status = 'cancelled', finished_at = ?,
                    error_code = 'cancelled_before_start'
                WHERE id = ? AND owner_id = ? AND status = 'queued'
                """,
                (now, job_id, owner_id),
            )
        elif status == "running":
            connection.execute(
                "UPDATE build_jobs SET cancel_requested = TRUE WHERE id = ? AND owner_id = ? AND status = 'running'",
                (job_id, owner_id),
            )
        result = connection.execute(
            "SELECT * FROM build_jobs WHERE id = ? AND owner_id = ?",
            (job_id, owner_id),
        ).fetchone()
    return _row_to_public(result)


def claim_next_job(worker_id: str, stale_after_seconds: int = 120) -> dict | None:
    """Atomically claim one job, reclaiming stale worker leases at most once."""
    if not database.is_postgres_configured():
        raise RuntimeError("Build workers require DATABASE_URL configured for PostgreSQL.")
    now = datetime.now(timezone.utc)
    now_text = now.isoformat()
    cutoff = (now - timedelta(seconds=max(30, stale_after_seconds))).isoformat()
    with database.connect_postgres() as connection:
        connection.execute("BEGIN")
        connection.execute(
            """
            UPDATE build_jobs
            SET status = 'failed', finished_at = ?, error_code = 'worker_lost',
                logs = LEFT(COALESCE(logs, '') || E'\\nWorker lease expired after retry limit.', 24000)
            WHERE status = 'running'
              AND COALESCE(heartbeat_at, started_at) < ?
              AND attempts >= ?
            """,
            (now_text, cutoff, MAX_ATTEMPTS),
        )
        row = connection.execute(
            """
            SELECT * FROM build_jobs
            WHERE status = 'queued'
               OR (status = 'running'
                   AND COALESCE(heartbeat_at, started_at) < ?
                   AND attempts < ?)
            ORDER BY queued_at ASC
            LIMIT 1
            FOR UPDATE SKIP LOCKED
            """,
            (cutoff, MAX_ATTEMPTS),
        ).fetchone()
        if row is None:
            return None
        attempt = int(row["attempts"]) + 1
        connection.execute(
            """
            UPDATE build_jobs
            SET status = 'running', worker_id = ?, attempts = ?, started_at = ?,
                heartbeat_at = ?, finished_at = NULL, exit_code = NULL,
                duration_ms = NULL, logs = '', error_code = NULL, cancel_requested = FALSE
            WHERE id = ?
            """,
            (worker_id, attempt, row["started_at"] or now_text, now_text, row["id"]),
        )
        claimed = connection.execute(
            "SELECT * FROM build_jobs WHERE id = ?",
            (row["id"],),
        ).fetchone()
    return dict(claimed)


def heartbeat_job(job_id: str, worker_id: str) -> bool:
    now = _now()
    with database.connect_postgres() as connection:
        cursor = connection.execute(
            """
            UPDATE build_jobs SET heartbeat_at = ?
            WHERE id = ? AND worker_id = ? AND status = 'running'
            """,
            (now, job_id, worker_id),
        )
    return cursor.rowcount == 1


def cancellation_requested(job_id: str, worker_id: str) -> bool:
    with database.connect_postgres() as connection:
        row = connection.execute(
            """
            SELECT cancel_requested FROM build_jobs
            WHERE id = ? AND worker_id = ? AND status = 'running'
            """,
            (job_id, worker_id),
        ).fetchone()
    return row is None or bool(row["cancel_requested"])


def finish_job(
    job_id: str,
    worker_id: str,
    *,
    status: str,
    exit_code: int | None,
    duration_ms: int,
    logs: str,
    error_code: str | None = None,
    snapshot_digest: str | None = None,
    runner_profile: str | None = None,
) -> bool:
    if status not in {"succeeded", "failed", "timed_out", "cancelled"}:
        raise ValueError("Invalid terminal build status.")
    now = _now()
    safe_logs = (logs or "")[-MAX_LOG_CHARS:]
    with database.connect_postgres() as connection:
        row = connection.execute(
            """
            SELECT contract_version, snapshot_digest, runner_profile, cancel_requested,
                   owner_id, project_id, project_version
            FROM build_jobs
            WHERE id = ? AND worker_id = ? AND status = 'running' /*LOCK_ROW*/
            """,
            (job_id, worker_id),
        ).fetchone()
        if row is None:
            return False
        terminal_status = "cancelled" if bool(row["cancel_requested"]) else status
        stored_digest = row["snapshot_digest"] or snapshot_digest or ""
        stored_profile = row["runner_profile"] or runner_profile or ""
        if snapshot_digest and row["snapshot_digest"] and snapshot_digest != row["snapshot_digest"]:
            return False
        if runner_profile and row["runner_profile"] and runner_profile != row["runner_profile"]:
            return False
        result_record = {
            "contract_version": int(row["contract_version"]),
            "job_id": job_id,
            "owner_id": row["owner_id"],
            "project_id": row["project_id"],
            "project_version": int(row["project_version"]),
            "snapshot_digest": stored_digest,
            "runner_profile": stored_profile,
            "status": terminal_status,
            "exit_code": exit_code,
            "duration_ms": max(0, min(int(duration_ms), 3_600_000)),
            "logs": safe_logs,
            "error_code": (error_code or "")[:80] or None,
        }
        result_digest = hashlib.sha256(
            json.dumps(result_record, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        cursor = connection.execute(
            """
            UPDATE build_jobs
            SET status = CASE WHEN cancel_requested THEN 'cancelled' ELSE ? END,
                exit_code = ?, duration_ms = ?, logs = ?, error_code = ?,
                finished_at = ?, heartbeat_at = ?, result_digest = ?,
                snapshot_digest = ?, runner_profile = ?
            WHERE id = ? AND worker_id = ? AND status = 'running'
            """,
            (status, exit_code, max(0, min(int(duration_ms), 3_600_000)),
             safe_logs, (error_code or "")[:80] or None, now, now, result_digest,
             stored_digest, stored_profile, job_id, worker_id),
        )
    return cursor.rowcount == 1
