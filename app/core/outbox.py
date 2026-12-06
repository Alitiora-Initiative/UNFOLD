"""Owner-scoped PostgreSQL event inbox and review-gated action outbox.

This module persists trusted domain events and declarative action intents atomically.
It deliberately does not execute actions or perform network I/O.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app import database
from app.core.domain_event_bus import DomainEvent

MAX_INTENTS_PER_EVENT = 40
MAX_OWNER_ID_LENGTH = 128
MAX_REVIEW_NOTE_LENGTH = 500
ALLOWED_ACTIONS = frozenset({"notify_owner", "tag_project", "create_followup"})
OWNER_ID_PATTERN = re.compile(r"^[^\x00-\x1f\x7f]{1,128}$")


def _plain_json(value: Any, depth: int = 0) -> Any:
    if depth > 12:
        raise ValueError("Event data is nested too deeply.")
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, Mapping):
        return {str(key): _plain_json(item, depth + 1) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain_json(item, depth + 1) for item in value]
    raise ValueError("Event data must contain JSON-compatible values.")


def _validate_owner(owner_id: str) -> str:
    if not isinstance(owner_id, str) or not OWNER_ID_PATTERN.fullmatch(owner_id):
        raise ValueError("A valid authenticated owner identifier is required.")
    return owner_id


def _validate_intent(event_id: str, intent: dict[str, Any], index: int) -> dict[str, str]:
    if not isinstance(intent, dict):
        raise ValueError("Every action intent must be an object.")
    if intent.get("event_id") != event_id:
        raise ValueError("Action intent event ID does not match its event.")
    extension_id = intent.get("extension_id")
    extension_version = intent.get("extension_version")
    action_type = intent.get("action_type")
    if not isinstance(extension_id, str) or not 1 <= len(extension_id) <= 128:
        raise ValueError("Action intent extension ID is invalid.")
    if not isinstance(extension_version, str) or not 1 <= len(extension_version) <= 32:
        raise ValueError("Action intent extension version is invalid.")
    if not isinstance(action_type, str) or action_type not in ALLOWED_ACTIONS:
        raise ValueError("Action intent type is not approved.")
    if intent.get("status") != "pending_review":
        raise ValueError("New action intents must require owner review.")
    value = intent.get("value", "")
    if not isinstance(value, str) or len(value) > 500:
        raise ValueError("Action intent value exceeds its limit.")
    action_key = hashlib.sha256(
        f"{extension_id}:{extension_version}:{index}".encode("utf-8")
    ).hexdigest()
    return {
        "id": uuid4().hex,
        "action_key": action_key,
        "extension_id": extension_id,
        "extension_version": extension_version,
        "action_type": action_type,
        "value": value,
    }


def persist_event_and_intents(
    owner_id: str, event: DomainEvent, intents: list[dict[str, Any]]
) -> dict[str, Any]:
    """Persist one event and all of its intents in a single PostgreSQL transaction."""
    owner_id = _validate_owner(owner_id)
    if not isinstance(event, DomainEvent):
        raise ValueError("A validated DomainEvent is required.")
    if not isinstance(intents, list) or len(intents) > MAX_INTENTS_PER_EVENT:
        raise ValueError("The event may contain at most 40 action intents.")
    payload = _plain_json(event.payload)
    normalized_intents = [
        _validate_intent(event.event_id, item, index)
        for index, item in enumerate(intents)
    ]
    payload_json = json.dumps(payload, ensure_ascii=False, allow_nan=False)
    if not database.is_postgres_configured():
        raise RuntimeError("Durable event storage requires the shared PostgreSQL backend.")

    with database.connect_postgres() as connection:
        inserted = connection.execute(
            """
            INSERT INTO domain_events
                (owner_id, event_id, event_name, aggregate_id, occurred_at,
                 correlation_id, schema_version, payload_json)
            VALUES (?, ?, ?, ?, ?::timestamptz, ?, ?, ?::jsonb)
            ON CONFLICT (owner_id, event_id) DO NOTHING
            RETURNING event_id
            """,
            (
                owner_id, event.event_id, event.name, event.aggregate_id,
                event.occurred_at, event.correlation_id, event.schema_version,
                payload_json,
            ),
        ).fetchone()
        if inserted is None:
            return {
                "event_id": event.event_id,
                "duplicate": True,
                "persisted_intents": 0,
            }

        for item in normalized_intents:
            connection.execute(
                """
                INSERT INTO event_outbox
                    (id, owner_id, event_id, action_key, extension_id,
                     extension_version, action_type, action_payload, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?::jsonb, 'pending_review')
                """,
                (
                    item["id"], owner_id, event.event_id, item["action_key"],
                    item["extension_id"], item["extension_version"],
                    item["action_type"],
                    json.dumps({"value": item["value"]}, ensure_ascii=False),
                ),
            )

    return {
        "event_id": event.event_id,
        "duplicate": False,
        "persisted_intents": len(normalized_intents),
    }



def evaluate_and_persist(owner_id: str, event: DomainEvent) -> dict[str, Any]:
    """Evaluate this owner's published mechanics and atomically persist the event/intents."""
    if not isinstance(event, DomainEvent):
        raise ValueError("A validated DomainEvent is required.")
    from app.mechanics import evaluate_installed_mechanics

    envelope = {
        "event_id": event.event_id,
        "trigger": event.name,
        "payload": _plain_json(event.payload),
    }
    intents = evaluate_installed_mechanics(_validate_owner(owner_id), envelope)
    return persist_event_and_intents(owner_id, event, intents)


def list_owner_intents(
    owner_id: str, *, status: str = "pending_review", limit: int = 50
) -> list[dict[str, Any]]:
    owner_id = _validate_owner(owner_id)
    if not isinstance(status, str) or status not in {
        "pending_review", "approved", "rejected", "cancelled",
        "processing", "retry", "delivered", "dead_letter",
    }:
        raise ValueError("Unsupported outbox status.")
    limit = max(1, min(int(limit), 100))
    if not database.is_postgres_configured():
        raise RuntimeError("Durable event storage requires the shared PostgreSQL backend.")
    with database.connect_postgres() as connection:
        rows = connection.execute(
            """
            SELECT id, event_id, extension_id, extension_version, action_type,
                   action_payload, status, created_at, reviewed_at, review_note
            FROM event_outbox
            WHERE owner_id = ? AND status = ?
            ORDER BY created_at DESC, id
            LIMIT ?
            """,
            (owner_id, status, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def review_intent(
    owner_id: str, intent_id: str, decision: str, note: str = ""
) -> dict[str, Any] | None:
    """Record an owner's explicit decision; approval does not execute the action."""
    owner_id = _validate_owner(owner_id)
    if not isinstance(intent_id, str) or not 1 <= len(intent_id) <= 64:
        raise ValueError("Action intent ID is invalid.")
    if not isinstance(decision, str) or decision not in {"approve", "reject", "cancel"}:
        raise ValueError("Decision must be approve, reject or cancel.")
    if not isinstance(note, str) or len(note) > MAX_REVIEW_NOTE_LENGTH:
        raise ValueError("Review note exceeds 500 characters.")
    status = {"approve": "approved", "reject": "rejected", "cancel": "cancelled"}[decision]
    if not database.is_postgres_configured():
        raise RuntimeError("Durable event storage requires the shared PostgreSQL backend.")
    with database.connect_postgres() as connection:
        row = connection.execute(
            """
            UPDATE event_outbox
            SET status = ?, reviewed_by = ?, reviewed_at = ?::timestamptz,
                review_note = ?
            WHERE id = ? AND owner_id = ? AND status = 'pending_review'
            RETURNING id, event_id, status, reviewed_at
            """,
            (
                status, owner_id, datetime.now(timezone.utc).isoformat(),
                note, intent_id, owner_id,
            ),
        ).fetchone()
    return dict(row) if row else None
