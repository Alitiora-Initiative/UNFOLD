"""Safe, deterministic evaluation of installed declarative mechanics.

This module deliberately produces action intents only. It never sends notifications,
mutates projects, executes code, or performs network I/O. A separately reviewed
dispatcher must add durable idempotency, authorization, rate limits and audit
persistence before any intent can cause a side effect.
"""
from __future__ import annotations

import math
from typing import Any

from app import extensions


MAX_EVENT_FIELDS = 64
MAX_EVENT_VALUE_LENGTH = 2_000
MAX_INTENTS_PER_EVENT = 40


def _valid_scalar(value: Any) -> bool:
    if isinstance(value, bool):
        return True
    if isinstance(value, (int, float)):
        try:
            return math.isfinite(float(value))
        except OverflowError:
            return False
    return isinstance(value, str) and len(value) <= MAX_EVENT_VALUE_LENGTH


def validate_event(event: dict[str, Any]) -> dict[str, Any]:
    """Validate a minimal event envelope and return a detached safe copy."""
    if not isinstance(event, dict):
        raise ValueError("Event must be an object.")
    if set(event) != {"event_id", "trigger", "payload"}:
        raise ValueError("Event must contain only event_id, trigger and payload.")
    event_id = event["event_id"]
    trigger = event["trigger"]
    payload = event["payload"]
    if not isinstance(event_id, str) or not 1 <= len(event_id) <= 128:
        raise ValueError("Event ID must contain 1 to 128 characters.")
    if not isinstance(trigger, str) or trigger not in extensions.MECHANIC_TRIGGERS:
        raise ValueError("Event trigger is not supported.")
    if not isinstance(payload, dict) or len(payload) > MAX_EVENT_FIELDS:
        raise ValueError("Event payload must be an object with at most 64 fields.")
    safe_payload: dict[str, Any] = {}
    for key, value in payload.items():
        if not isinstance(key, str) or not key.isidentifier() or len(key) > 40:
            raise ValueError("Event payload field names must be simple identifiers.")
        if not _valid_scalar(value):
            raise ValueError("Event payload values must be bounded strings or finite numbers.")
        safe_payload[key] = value
    return {"event_id": event_id, "trigger": trigger, "payload": safe_payload}


def _condition_matches(condition: dict[str, Any], payload: dict[str, Any]) -> bool:
    field = condition["field"]
    if field not in payload:
        return False
    actual = payload[field]
    expected = condition["value"]
    operator = condition["operator"]

    if operator == "equals":
        return type(actual) is type(expected) and actual == expected
    if operator == "not_equals":
        return type(actual) is not type(expected) or actual != expected
    if operator == "contains":
        return isinstance(actual, str) and isinstance(expected, str) and expected in actual

    # Python booleans are integers; reject them from numeric comparisons.
    if isinstance(actual, bool) or isinstance(expected, bool):
        return False
    if not isinstance(actual, (int, float)) or not isinstance(expected, (int, float)):
        return False
    try:
        if not math.isfinite(float(actual)) or not math.isfinite(float(expected)):
            return False
    except OverflowError:
        return False
    if operator == "greater_than":
        return actual > expected
    if operator == "greater_or_equal":
        return actual >= expected
    if operator == "less_than":
        return actual < expected
    if operator == "less_or_equal":
        return actual <= expected
    return False


def evaluate_mechanic(manifest: dict[str, Any], event: dict[str, Any]) -> list[dict[str, Any]]:
    """Return declarative action intents when all mechanic conditions match."""
    safe_event = validate_event(event)
    if not isinstance(manifest, dict) or manifest.get("kind") != "mechanic":
        return []
    payload = manifest.get("payload")
    if not isinstance(payload, dict) or payload.get("trigger") != safe_event["trigger"]:
        return []
    conditions = payload.get("conditions", [])
    actions = payload.get("actions", [])
    if not isinstance(conditions, list) or not isinstance(actions, list):
        return []
    if not all(_condition_matches(rule, safe_event["payload"]) for rule in conditions):
        return []

    extension_id = manifest.get("id")
    version = manifest.get("version")
    if not isinstance(extension_id, str) or not isinstance(version, str):
        return []
    intents = []
    for action in actions[:4]:
        if not isinstance(action, dict) or action.get("type") not in extensions.MECHANIC_ACTIONS:
            continue
        intents.append({
            "event_id": safe_event["event_id"],
            "extension_id": extension_id,
            "extension_version": version,
            "action_type": action["type"],
            "value": str(action.get("value", ""))[:160],
            "status": "pending_review",
        })
    return intents[:MAX_INTENTS_PER_EVENT]


def evaluate_installed_mechanics(owner_id: str, event: dict[str, Any]) -> list[dict[str, Any]]:
    """Evaluate only published mechanics installed by this owner."""
    safe_event = validate_event(event)
    intents: list[dict[str, Any]] = []
    for package in extensions.list_installed(owner_id):
        if package.get("kind") != "mechanic" or package.get("status") != "published":
            continue
        stored_manifest = package.get("manifest")
        if not isinstance(stored_manifest, dict):
            continue
        manifest = {
            **stored_manifest,
            "id": package.get("id"),
            "version": package.get("version"),
            "kind": package.get("kind"),
        }
        intents.extend(evaluate_mechanic(manifest, safe_event))
        if len(intents) >= MAX_INTENTS_PER_EVENT:
            break
    return intents[:MAX_INTENTS_PER_EVENT]
