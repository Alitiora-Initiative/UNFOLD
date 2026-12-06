import os
from uuid import uuid4

import pytest

from app import database, db_migrations
from app.core.domain_event_bus import DomainEvent
from app.core.outbox import (
    list_owner_intents,
    persist_event_and_intents,
    review_intent,
)


POSTGRES_URL = os.getenv("POSTGRES_TEST_URL", "").strip()
pytestmark = pytest.mark.skipif(
    not POSTGRES_URL,
    reason="POSTGRES_TEST_URL is not configured",
)


@pytest.fixture
def owner_id(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", POSTGRES_URL)
    # Match the disposable Supabase-role setup used by the PostgreSQL integration suite.
    with database.connect_postgres() as connection:
        existing_roles = {
            row["rolname"]
            for row in connection.execute(
                "SELECT rolname FROM pg_roles WHERE rolname IN (?, ?)",
                ("anon", "authenticated"),
            ).fetchall()
        }
        for role in ("anon", "authenticated"):
            if role not in existing_roles:
                connection.execute(f"CREATE ROLE {role} NOLOGIN")
    db_migrations.apply_migrations()
    return "outbox-test-" + uuid4().hex


def make_event():
    result = DomainEvent.create(
        "project.build.completed",
        "project-" + uuid4().hex,
        {"status": "succeeded", "duration_ms": 1200},
    )
    assert result.__class__.__name__ == "Success"
    return result.value


def make_intents(event):
    return [
        {
            "event_id": event.event_id,
            "extension_id": "build-notifier",
            "extension_version": "1.0.0",
            "action_type": "notify_owner",
            "value": "Build completed",
            "status": "pending_review",
        },
        {
            "event_id": event.event_id,
            "extension_id": "build-labeler",
            "extension_version": "1.1.0",
            "action_type": "tag_project",
            "value": "verified",
            "status": "pending_review",
        },
    ]


def test_event_and_intents_are_persisted_atomically_and_idempotently(owner_id):
    event = make_event()
    intents = make_intents(event)

    first = persist_event_and_intents(owner_id, event, intents)
    replay = persist_event_and_intents(owner_id, event, intents)

    assert first == {
        "event_id": event.event_id,
        "duplicate": False,
        "persisted_intents": 2,
    }
    assert replay == {
        "event_id": event.event_id,
        "duplicate": True,
        "persisted_intents": 0,
    }
    pending = list_owner_intents(owner_id)
    assert len(pending) == 2
    assert {item["action_type"] for item in pending} == {
        "notify_owner", "tag_project"
    }
    assert all(item["status"] == "pending_review" for item in pending)


def test_outbox_is_owner_scoped_and_review_requires_owner(owner_id):
    event = make_event()
    persist_event_and_intents(owner_id, event, make_intents(event))
    intent = list_owner_intents(owner_id)[0]

    assert list_owner_intents("different-owner") == []
    assert review_intent("different-owner", intent["id"], "approve") is None

    approved = review_intent(owner_id, intent["id"], "approve", "Reviewed by owner")
    assert approved is not None
    assert approved["status"] == "approved"
    assert list_owner_intents(owner_id, status="approved")[0]["id"] == intent["id"]
    assert len(list_owner_intents(owner_id, status="pending_review")) == 1


def test_outbox_rejects_unapproved_actions_and_invalid_owner(owner_id):
    event = make_event()
    invalid = make_intents(event)
    invalid[0]["action_type"] = "run_shell"
    with pytest.raises(ValueError, match="not approved"):
        persist_event_and_intents(owner_id, event, invalid)

    with pytest.raises(ValueError, match="authenticated owner"):
        persist_event_and_intents("", event, [])
    with pytest.raises(ValueError, match="Decision"):
        review_intent(owner_id, uuid4().hex, "execute")


def test_evaluate_and_persist_uses_owner_mechanics_and_event_idempotency(owner_id, monkeypatch):
    from app import mechanics
    from app.core.outbox import evaluate_and_persist

    event = make_event()

    def fake_evaluator(owner, envelope):
        assert owner == owner_id
        assert envelope["event_id"] == event.event_id
        assert envelope["trigger"] == event.name
        return make_intents(event)

    monkeypatch.setattr(mechanics, "evaluate_installed_mechanics", fake_evaluator)
    result = evaluate_and_persist(owner_id, event)
    assert result["persisted_intents"] == 2
    assert len(list_owner_intents(owner_id)) == 2
