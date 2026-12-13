"""Durable, owner-scoped Build & Verify queue.

Jobs contain an immutable source snapshot. Workers require PostgreSQL and claim
jobs with FOR UPDATE SKIP LOCKED; SQLite is supported only for API unit tests.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from uuid import uuid4

from app import build_artifacts, database, storage
from app.build_manifest import canonical_json, create_build_manifest
from app.project_schema import CodeProjectDocument

MAX_LOG_CHARS = 24_000
MAX_EVIDENCE_BYTES = 16 * 1024
MAX_ACTIVE_PER_OWNER = 5
MAX_ATTEMPTS = 2


class BuildQueueLimitExceeded(ValueError):
    """The owner already has the maximum number of active builds."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _serialize_build_evidence(evidence: dict | None) -> str:
    if evidence is not None and not isinstance(evidence, dict):
        raise ValueError("Build evidence must be a JSON object.")
    try:
        serialized = json.dumps(
            evidence or {}, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("Build evidence must contain finite, JSON-serializable values.") from exc
    if len(serialized.encode("utf-8")) > MAX_EVIDENCE_BYTES:
        raise ValueError("Build evidence exceeds the 16 KiB record limit.")
    return serialized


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
            evidence_json TEXT NOT NULL DEFAULT '{}',
            build_manifest_json TEXT NOT NULL DEFAULT '{}',
            build_manifest_sha256 TEXT,
            runner_profile TEXT,
            runner_image_reference TEXT
        )
        """
    )
    # Existing local SQLite installations are upgraded without deleting
    # queued jobs or their immutable source snapshots.
    columns = {row["name"] for row in connection.execute("PRAGMA table_info(build_jobs)")}
    if "evidence_json" not in columns:
        connection.execute(
            "ALTER TABLE build_jobs ADD COLUMN evidence_json TEXT NOT NULL DEFAULT '{}'"
        )
    manifest_columns = {
        "build_manifest_json": "TEXT NOT NULL DEFAULT '{}'",
        "build_manifest_sha256": "TEXT",
        "runner_profile": "TEXT",
        "runner_image_reference": "TEXT",
    }
    for name, definition in manifest_columns.items():
        if name not in columns:
            connection.execute(f"ALTER TABLE build_jobs ADD COLUMN {name} {definition}")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_build_jobs_owner_queued ON build_jobs(owner_id, queued_at DESC)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_build_jobs_status_heartbeat ON build_jobs(status, heartbeat_at)"
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS build_artifacts (
            job_id TEXT PRIMARY KEY REFERENCES build_jobs(id) ON DELETE CASCADE,
            owner_id TEXT NOT NULL,
            archive BLOB NOT NULL,
            archive_sha256 TEXT NOT NULL,
            file_count INTEGER NOT NULL,
            archive_size_bytes INTEGER NOT NULL,
            expanded_size_bytes INTEGER NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_build_artifacts_owner_created ON build_artifacts(owner_id, created_at DESC)"
    )
    connection.commit()
    return connection


def _decode_optional_json_object(row, column: str, label: str) -> dict:
    """Decode a stored JSON object, allowing only genuinely absent legacy columns.

    Malformed or non-object JSON is data corruption, not an empty evidence
    record. Fail closed so result bundles and API responses cannot silently
    present a damaged manifest/evidence record as if nothing was recorded.
    """
    try:
        value = row[column]
    except (KeyError, IndexError):
        return {}
    if value is None or value == "":
        return {}
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Stored build {label} is not valid JSON.") from exc
    if not isinstance(value, dict):
        raise ValueError(f"Stored build {label} must be a JSON object.")
    return value


def _row_to_public(row) -> dict:
    source_json = str(row["source_json"])
    evidence = _decode_optional_json_object(row, "evidence_json", "execution evidence")
    manifest = _decode_optional_json_object(row, "build_manifest_json", "manifest")
    try:
        manifest_sha256 = row["build_manifest_sha256"]
        runner_profile = row["runner_profile"]
        runner_image_reference = row["runner_image_reference"]
    except (KeyError, IndexError):
        manifest_sha256 = runner_profile = runner_image_reference = None
    return {
        "id": row["id"],
        "source_sha256": hashlib.sha256(source_json.encode("utf-8")).hexdigest(),
        "build_manifest": manifest,
        "build_manifest_sha256": manifest_sha256,
        "runner_profile": runner_profile,
        "runner_image_reference": runner_image_reference,
        "build_evidence": evidence,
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
    if not isinstance(owner_id, str) or not owner_id.strip() or len(owner_id) > 256:
        raise ValueError("Build job owner identifier is invalid.")
    if not isinstance(project_id, str) or not project_id.strip() or len(project_id) > 256:
        raise ValueError("Build job project identifier is invalid.")
    if not isinstance(project, dict):
        raise ValueError("Build job project record must be an object.")
    project_version = project.get("version_number")
    if (
        isinstance(project_version, bool)
        or not isinstance(project_version, int)
        or project_version < 1
    ):
        raise ValueError("Build job project version must be a positive integer.")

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
    manifest, manifest_sha256 = create_build_manifest(
        project_id=project_id,
        project_version=project_version,
        source_json=source,
    )
    manifest_json = canonical_json(manifest)
    runner_profile = manifest["runner"]["profile"]
    runner_image_reference = manifest["runner"]["image_reference"]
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
             source_json, status, queued_at, logs, build_manifest_json,
             build_manifest_sha256, runner_profile, runner_image_reference)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', ?, '', ?, ?, ?, ?)
            """,
            (
                job_id, owner_id, project_id, project_version,
                document.name, document.stack, source, now, manifest_json,
                manifest_sha256, runner_profile, runner_image_reference,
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


def get_job_bundle_record(job_id: str, owner_id: str) -> dict | None:
    """Return an owner-scoped internal export record including the source snapshot.

    The API must pass this only to the deterministic bundle builder. The raw
    source_json field is intentionally not included in ordinary job responses.
    """
    with _connect() as connection:
        row = connection.execute(
            "SELECT * FROM build_jobs WHERE id = ? AND owner_id = ?",
            (job_id, owner_id),
        ).fetchone()
        if row is None:
            return None
        artifact = connection.execute(
            """
            SELECT archive, archive_sha256, file_count,
                   archive_size_bytes, expanded_size_bytes
            FROM build_artifacts
            WHERE job_id = ? AND owner_id = ?
            """,
            (job_id, owner_id),
        ).fetchone()
    record = _row_to_public(row)
    # Raw source, artifact bytes and manifest text are included only in this
    # private owner-scoped export record, never in ordinary job responses.
    record["source_json"] = str(row["source_json"])
    try:
        record["build_manifest_json"] = str(row["build_manifest_json"])
    except (KeyError, IndexError):
        record["build_manifest_json"] = "{}"
    if artifact is None:
        record["artifact_archive"] = None
        record["artifact_sha256"] = None
        record["artifact_file_count"] = 0
        record["artifact_size_bytes"] = 0
        record["artifact_expanded_size_bytes"] = 0
    else:
        record["artifact_archive"] = bytes(artifact["archive"])
        record["artifact_sha256"] = artifact["archive_sha256"]
        record["artifact_file_count"] = int(artifact["file_count"])
        record["artifact_size_bytes"] = int(artifact["archive_size_bytes"])
        record["artifact_expanded_size_bytes"] = int(artifact["expanded_size_bytes"])
    return record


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
    evidence: dict | None = None,
    artifact_archive: bytes | None = None,
    artifact_sha256: str | None = None,
    artifact_file_count: int | None = None,
) -> bool:
    """Atomically settle a job and, only on success, persist verified outputs."""
    if status not in {"succeeded", "failed", "timed_out", "cancelled"}:
        raise ValueError("Invalid terminal build status.")
    supplied_artifact_metadata = any(
        value is not None for value in (artifact_archive, artifact_sha256, artifact_file_count)
    )
    artifact_metadata = None
    if supplied_artifact_metadata:
        if not isinstance(artifact_archive, bytes):
            raise ValueError("Build artifact archive must be bytes.")
        if not isinstance(artifact_sha256, str):
            raise ValueError("Build artifact archive digest is required.")
        if (
            isinstance(artifact_file_count, bool)
            or not isinstance(artifact_file_count, int)
            or artifact_file_count < 1
        ):
            raise ValueError("Build artifact file count is invalid.")
        artifact_metadata = build_artifacts.validate_artifact_archive(
            artifact_archive,
            expected_sha256=artifact_sha256,
            expected_file_count=artifact_file_count,
        )
        if status != "succeeded":
            raise ValueError("Only successful builds may persist compiled output artifacts.")

    now = _now()
    safe_logs = (logs or "")[-MAX_LOG_CHARS:]
    if evidence is not None and not isinstance(evidence, dict):
        raise ValueError("Build evidence must be a JSON object.")
    evidence_record = dict(evidence or {})
    with database.connect_postgres() as connection:
        connection.execute("BEGIN")
        row = connection.execute(
            """
            SELECT owner_id, cancel_requested
            FROM build_jobs
            WHERE id = ? AND worker_id = ? AND status = 'running'
            FOR UPDATE
            """,
            (job_id, worker_id),
        ).fetchone()
        if row is None:
            return False
        effective_status = "cancelled" if bool(row["cancel_requested"]) else status
        if effective_status != "succeeded" and artifact_metadata is not None:
            # Cancellation can race the final worker update. Never retain
            # output from a job that was settled as cancelled.
            artifact_metadata = None
            artifact_archive = None
            evidence_record["artifacts"] = {
                "status": "discarded_non_successful_job",
                "file_count": 0,
            }
        evidence_json = _serialize_build_evidence(evidence_record)
        cursor = connection.execute(
            """
            UPDATE build_jobs
            SET status = ?, exit_code = ?, duration_ms = ?, logs = ?, error_code = ?,
                evidence_json = ?, finished_at = ?, heartbeat_at = ?
            WHERE id = ? AND worker_id = ? AND status = 'running'
            """,
            (effective_status, exit_code, max(0, min(int(duration_ms), 3_600_000)),
             safe_logs, (error_code or "")[:80] or None, evidence_json,
             now, now, job_id, worker_id),
        )
        if cursor.rowcount != 1:
            return False
        connection.execute("DELETE FROM build_artifacts WHERE job_id = ?", (job_id,))
        if artifact_metadata is not None and artifact_archive is not None:
            connection.execute(
                """
                INSERT INTO build_artifacts
                    (job_id, owner_id, archive, archive_sha256, file_count,
                     archive_size_bytes, expanded_size_bytes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    row["owner_id"],
                    artifact_archive,
                    artifact_metadata["sha256"],
                    artifact_metadata["file_count"],
                    artifact_metadata["size_bytes"],
                    artifact_metadata["total_bytes"],
                    now,
                ),
            )
    return True
