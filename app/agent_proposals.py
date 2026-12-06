"""Owner-scoped, review-gated source proposals from connected AI agents.

Agents can read project source and submit candidate snapshots. They cannot
overwrite a workspace directly; a maintainer must accept a proposal, which
creates a new immutable project version in the same PostgreSQL transaction.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app import database, storage
from app.project_schema import CodeProjectDocument

AGENT_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
MAX_SUMMARY = 500


def _require_postgres() -> None:
    if not database.is_postgres_configured():
        raise RuntimeError("Agent proposals require the shared PostgreSQL backend.")


def _public(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "base_version": int(row["base_version"]),
        "agent_id": row["agent_id"],
        "summary": row["summary"],
        "status": row["status"],
        "created_at": row["created_at"],
        "reviewed_at": row["reviewed_at"],
        "review_note": row["review_note"],
    }


def create_proposal(
    owner_id: str,
    project_id: str,
    base_version: int,
    agent_id: str,
    summary: str,
    files: list[dict[str, str]],
) -> dict[str, Any]:
    _require_postgres()
    if not isinstance(agent_id, str) or not AGENT_ID.fullmatch(agent_id):
        raise ValueError("Agent ID must be 1-64 safe identifier characters.")
    if not isinstance(summary, str) or not summary.strip() or len(summary) > MAX_SUMMARY:
        raise ValueError("Proposal summary must contain 1-500 characters.")
    if isinstance(base_version, bool) or not isinstance(base_version, int) or base_version < 1:
        raise ValueError("A positive project base version is required.")

    with database.connect_postgres() as connection:
        project = connection.execute(
            "SELECT name, summary, stack, version_number FROM code_projects "
            "WHERE id = ? AND owner_id = ?",
            (project_id, owner_id),
        ).fetchone()
    if project is None:
        raise LookupError("Project not found.")
    if int(project["version_number"]) != base_version:
        raise ValueError("The project changed. Read its latest version before proposing again.")

    document = CodeProjectDocument(
        name=project["name"],
        summary=project["summary"],
        stack=project["stack"],
        files=files,
    )
    snapshot = json.dumps(
        document.model_dump(mode="json"),
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )
    proposal_id = str(uuid4())
    now = datetime.now(timezone.utc).isoformat()
    with database.connect_postgres() as connection:
        connection.execute(
            """
            INSERT INTO agent_proposals
                (id, owner_id, project_id, base_version, agent_id, summary,
                 snapshot_json, status, created_at)
            SELECT ?, ?, ?, ?, ?, ?, ?::jsonb, 'pending_review', ?
            WHERE EXISTS (
                SELECT 1 FROM code_projects
                WHERE id = ? AND owner_id = ? AND version_number = ?
            )
            """,
            (
                proposal_id, owner_id, project_id, base_version, agent_id,
                summary.strip(), snapshot, now, project_id, owner_id, base_version,
            ),
        )
        row = connection.execute(
            "SELECT * FROM agent_proposals WHERE id = ? AND owner_id = ?",
            (proposal_id, owner_id),
        ).fetchone()
    if row is None:
        raise ValueError("The project changed while the proposal was being submitted.")
    return _public(row)


def list_proposals(owner_id: str, limit: int = 50) -> list[dict[str, Any]]:
    _require_postgres()
    limit = max(1, min(int(limit), 100))
    with database.connect_postgres() as connection:
        rows = connection.execute(
            """
            SELECT * FROM agent_proposals
            WHERE owner_id = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (owner_id, limit),
        ).fetchall()
    return [_public(row) for row in rows]


def review_proposal(
    owner_id: str,
    proposal_id: str,
    decision: str,
    note: str = "",
) -> dict[str, Any] | None:
    _require_postgres()
    if decision not in {"accept", "reject"}:
        raise ValueError("Decision must be accept or reject.")
    if not isinstance(note, str) or len(note) > MAX_SUMMARY:
        raise ValueError("Review note must be 500 characters or fewer.")

    now = datetime.now(timezone.utc).isoformat()
    with database.connect_postgres() as connection:
        proposal = connection.execute(
            """
            SELECT * FROM agent_proposals
            WHERE id = ? AND owner_id = ? AND status = 'pending_review'
            FOR UPDATE
            """,
            (proposal_id, owner_id),
        ).fetchone()
        if proposal is None:
            return None

        status = "rejected"
        new_version = None
        if decision == "accept":
            project = connection.execute(
                """
                SELECT * FROM code_projects
                WHERE id = ? AND owner_id = ?
                FOR UPDATE
                """,
                (proposal["project_id"], owner_id),
            ).fetchone()
            if project is None:
                status = "stale"
                note = "The source project no longer exists."
            elif int(project["version_number"]) != int(proposal["base_version"]):
                status = "stale"
                note = "The source project changed after this proposal was created."
            else:
                document = CodeProjectDocument.model_validate(proposal["snapshot_json"])
                new_version = int(project["version_number"]) + 1
                payload = storage._project_files_json(document)
                connection.execute(
                    """
                    UPDATE code_projects
                    SET name = ?, summary = ?, stack = ?, files_json = ?, version_number = ?
                    WHERE id = ? AND owner_id = ?
                    """,
                    (
                        document.name, document.summary, document.stack, payload,
                        new_version, proposal["project_id"], owner_id,
                    ),
                )
                storage._insert_project_version(
                    connection,
                    project_id=proposal["project_id"],
                    owner_id=owner_id,
                    version_number=new_version,
                    name=document.name,
                    summary=document.summary,
                    stack=document.stack,
                    files_json=payload,
                    created_at=now,
                )
                status = "accepted"

        connection.execute(
            """
            UPDATE agent_proposals
            SET status = ?, reviewed_at = ?, review_note = ?
            WHERE id = ? AND owner_id = ? AND status = 'pending_review'
            """,
            (status, now, note.strip(), proposal_id, owner_id),
        )
        updated = connection.execute(
            "SELECT * FROM agent_proposals WHERE id = ? AND owner_id = ?",
            (proposal_id, owner_id),
        ).fetchone()
    result = _public(updated)
    result["new_project_version"] = new_version
    return result
