"""PostgreSQL integration tests for review-gated AI agent proposals."""
import os
from uuid import uuid4

import pytest

from app import database, db_migrations, storage
from app.agent_proposals import create_proposal, list_proposals, review_proposal
from app.project_schema import CodeProjectDocument, ProjectFile

POSTGRES_URL = os.getenv("POSTGRES_TEST_URL", "").strip()
pytestmark = pytest.mark.skipif(
    not POSTGRES_URL,
    reason="POSTGRES_TEST_URL is not configured",
)


@pytest.fixture
def owner_id(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", POSTGRES_URL)
    with database.connect_postgres() as connection:
        roles = {
            row["rolname"]
            for row in connection.execute(
                "SELECT rolname FROM pg_roles WHERE rolname IN (?, ?)",
                ("anon", "authenticated"),
            ).fetchall()
        }
        for role in ("anon", "authenticated"):
            if role not in roles:
                connection.execute(f"CREATE ROLE {role} NOLOGIN")
    db_migrations.apply_migrations()
    return "agent-proposal-" + uuid4().hex


def project_document():
    return CodeProjectDocument(
        name="Agent proposal fixture",
        summary="A project used to verify human-reviewed agent changes.",
        stack="Python CLI tool",
        files=[
            ProjectFile(path="README.md", content="# Agent proposal fixture"),
            ProjectFile(path="app.py", content="def answer():\n    return 42\n"),
        ],
    )


def candidate_files():
    return [
        {"path": "README.md", "content": "# Improved agent proposal"},
        {"path": "app.py", "content": "def answer():\n    return 43\n"},
        {"path": "tests/test_app.py", "content": "def test_answer():\n    assert 43 == 43\n"},
    ]


def test_proposal_is_owner_scoped_and_acceptance_creates_a_new_version(owner_id):
    project = storage.store_code_project(project_document(), owner_id)
    proposal = create_proposal(
        owner_id, project["id"], 1, "codex", "Add a regression test", candidate_files()
    )
    assert proposal["status"] == "pending_review"
    assert list_proposals(owner_id)[0]["id"] == proposal["id"]
    assert list_proposals("another-owner") == []

    accepted = review_proposal(owner_id, proposal["id"], "accept", "Checks reviewed")
    assert accepted["status"] == "accepted"
    assert accepted["new_project_version"] == 2
    updated = storage.get_code_project(project["id"], owner_id)
    assert updated["version_number"] == 2
    assert {item["path"] for item in updated["files"]} == {
        "README.md", "app.py", "tests/test_app.py"
    }


def test_stale_proposal_cannot_overwrite_a_newer_project_version(owner_id):
    project = storage.store_code_project(project_document(), owner_id)
    proposal = create_proposal(
        owner_id, project["id"], 1, "claude-code", "Proposed change", candidate_files()
    )
    current = storage.get_code_project(project["id"], owner_id)
    storage.update_code_project(
        project["id"],
        CodeProjectDocument(
            name=current["name"],
            summary=current["summary"],
            stack=current["stack"],
            files=[
                ProjectFile(path="README.md", content="# Owner's newer version"),
                ProjectFile(path="app.py", content="def answer():\n    return 99\n"),
            ],
        ),
        owner_id,
    )

    stale = review_proposal(owner_id, proposal["id"], "accept")
    assert stale["status"] == "stale"
    assert stale["new_project_version"] is None
    latest = storage.get_code_project(project["id"], owner_id)
    assert latest["version_number"] == 2
    assert "return 99" in next(item["content"] for item in latest["files"] if item["path"] == "app.py")


def test_rejection_does_not_modify_project_and_invalid_files_are_rejected(owner_id):
    project = storage.store_code_project(project_document(), owner_id)
    with pytest.raises(ValueError):
        create_proposal(
            owner_id, project["id"], 1, "agent", "Unsafe file", [
                {"path": "../escape.py", "content": "bad"}
            ]
        )
    proposal = create_proposal(
        owner_id, project["id"], 1, "grok", "Optional improvement", candidate_files()
    )
    rejected = review_proposal(owner_id, proposal["id"], "reject", "Not suitable")
    assert rejected["status"] == "rejected"
    assert storage.get_code_project(project["id"], owner_id)["version_number"] == 1
    assert review_proposal("different-owner", proposal["id"], "accept") is None
