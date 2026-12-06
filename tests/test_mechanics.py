import pytest

from app.mechanics import evaluate_mechanic, validate_event


def mechanic():
    return {
        "id": "extension-123",
        "version": "1.0.0",
        "kind": "mechanic",
        "payload": {
            "trigger": "project.build.completed",
            "conditions": [
                {"field": "status", "operator": "equals", "value": "succeeded"},
                {"field": "duration_ms", "operator": "less_than", "value": 30000},
            ],
            "actions": [
                {"type": "notify_owner", "value": "Build completed."},
                {"type": "tag_project", "value": "verified"},
            ],
        },
    }


def event(**payload):
    return {
        "event_id": "evt-001",
        "trigger": "project.build.completed",
        "payload": payload,
    }


def test_mechanic_returns_pending_intents_when_all_conditions_match():
    intents = evaluate_mechanic(
        mechanic(), event(status="succeeded", duration_ms=1200)
    )
    assert [item["action_type"] for item in intents] == [
        "notify_owner", "tag_project"
    ]
    assert all(item["status"] == "pending_review" for item in intents)
    assert all(item["event_id"] == "evt-001" for item in intents)


def test_mechanic_does_not_match_wrong_trigger_or_condition():
    assert evaluate_mechanic(
        mechanic(),
        {"event_id": "evt-2", "trigger": "workspace.saved", "payload": {}},
    ) == []
    assert evaluate_mechanic(
        mechanic(), event(status="failed", duration_ms=1200)
    ) == []


def test_boolean_is_not_treated_as_number_or_integer():
    rule_manifest = mechanic()
    rule_manifest["payload"]["conditions"] = [
        {"field": "count", "operator": "greater_than", "value": 0}
    ]
    assert evaluate_mechanic(rule_manifest, event(count=True)) == []


def test_equality_is_type_sensitive():
    rule_manifest = mechanic()
    rule_manifest["payload"]["conditions"] = [
        {"field": "count", "operator": "equals", "value": 1}
    ]
    assert evaluate_mechanic(rule_manifest, event(count=True)) == []


@pytest.mark.parametrize("bad_event", [
    {"event_id": "x", "trigger": "unknown.trigger", "payload": {}},
    {"event_id": "x", "trigger": "workspace.saved", "payload": {"value": float("inf")}},
    {"event_id": "x", "trigger": "workspace.saved", "payload": {"bad-key": "x"}},
    {"event_id": "x", "trigger": "workspace.saved", "payload": {}, "owner_id": "alice"},
])
def test_invalid_event_envelopes_are_rejected(bad_event):
    with pytest.raises(ValueError):
        validate_event(bad_event)


def test_non_mechanic_manifest_never_produces_intents():
    assert evaluate_mechanic({"kind": "formula"}, event()) == []


def test_installed_mechanics_uses_persisted_manifest_envelope(monkeypatch):
    from app import extensions
    from app.mechanics import evaluate_installed_mechanics

    package = {
        "id": "stored-extension",
        "version": "1.0.0",
        "kind": "mechanic",
        "status": "published",
        "manifest": {
            "payload": {
                "trigger": "project.build.completed",
                "conditions": [
                    {"field": "status", "operator": "equals", "value": "succeeded"}
                ],
                "actions": [
                    {"type": "notify_owner", "value": "Build passed"}
                ],
            }
        },
    }
    monkeypatch.setattr(extensions, "list_installed", lambda owner_id: [package])
    intents = evaluate_installed_mechanics(
        "alice", event(status="succeeded")
    )
    assert len(intents) == 1
    assert intents[0]["extension_id"] == "stored-extension"
    assert intents[0]["extension_version"] == "1.0.0"
    assert intents[0]["status"] == "pending_review"
