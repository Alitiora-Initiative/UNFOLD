import pytest

from app import build_jobs, database, storage


def project_fixture():
    return {
        "name": "Tiny calculator",
        "summary": "A source fixture used only for tests.",
        "stack": "Vanilla HTML, CSS and JavaScript",
        "version_number": 3,
        "files": [
            {"path": "index.html", "content": "<h1>Calculator</h1>"},
            {"path": "app.js", "content": "console.log('ok');"},
        ],
    }


def test_build_job_is_an_immutable_owner_scoped_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "build-jobs.sqlite3")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    created = build_jobs.create_job(
        owner_id="alice",
        project_id="project-1",
        project=project_fixture(),
    )

    assert created["status"] == "queued"
    assert created["project_version"] == 3
    assert build_jobs.get_job(created["id"], "bob") is None
    assert build_jobs.get_job(created["id"], "alice")["id"] == created["id"]
    assert build_jobs.list_project_jobs("project-1", "alice")[0]["id"] == created["id"]
    assert build_jobs.list_project_jobs("project-1", "bob") == []


def test_queued_build_can_be_cancelled_before_worker_claims_it(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "build-cancel.sqlite3")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    created = build_jobs.create_job(
        owner_id="alice",
        project_id="project-2",
        project=project_fixture(),
    )

    cancelled = build_jobs.cancel_job(created["id"], "alice")
    assert cancelled["status"] == "cancelled"
    assert cancelled["finished_at"] is not None
    assert build_jobs.get_job(created["id"], "bob") is None


def test_active_build_limit_is_enforced_per_owner(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "build-limit.sqlite3")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    for index in range(build_jobs.MAX_ACTIVE_PER_OWNER):
        build_jobs.create_job(
            owner_id="alice",
            project_id=f"project-{index}",
            project=project_fixture(),
        )

    with pytest.raises(ValueError, match="five queued or running"):
        build_jobs.create_job(
            owner_id="alice",
            project_id="project-over-limit",
            project=project_fixture(),
        )

    # A different account has an independent queue allowance.
    assert build_jobs.create_job(
        owner_id="bob",
        project_id="project-bob",
        project=project_fixture(),
    )["status"] == "queued"


def test_build_queue_rejects_invalid_project_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "build-invalid.sqlite3")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    project = project_fixture()
    project["files"] = [{"path": "../escape.py", "content": "bad"}]

    with pytest.raises(ValueError):
        build_jobs.create_job(
            owner_id="alice",
            project_id="project-unsafe",
            project=project,
        )


def test_worker_refuses_sqlite_queue(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="require DATABASE_URL"):
        build_jobs.claim_next_job("test-worker")



def test_build_job_exposes_stable_hash_for_immutable_source_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "build-evidence.sqlite3")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    import hashlib
    import json

    project = project_fixture()
    created = build_jobs.create_job(
        owner_id="alice",
        project_id="project-evidence",
        project=project,
    )
    with build_jobs._connect() as connection:
        row = connection.execute(
            "SELECT source_json FROM build_jobs WHERE id = ?",
            (created["id"],),
        ).fetchone()
    expected = hashlib.sha256(row["source_json"].encode("utf-8")).hexdigest()
    assert created["source_sha256"] == expected
    assert len(created["source_sha256"]) == 64
    assert "source_json" not in created
    assert created["build_evidence"] == {}


def test_existing_sqlite_build_queue_gets_evidence_column_without_losing_jobs(tmp_path, monkeypatch):
    import sqlite3

    database_path = tmp_path / "legacy-build-jobs.sqlite3"
    monkeypatch.setattr(storage, "DB_PATH", database_path)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """
            CREATE TABLE build_jobs (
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
                cancel_requested INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        connection.execute(
            """
            INSERT INTO build_jobs
            (id, owner_id, project_id, project_version, project_name, stack,
             source_json, status, queued_at, logs)
            VALUES ('legacy-job', 'alice', 'legacy-project', 1, 'Legacy',
                    'Python', '{}', 'queued', '2026-12-09T00:00:00+00:00', '')
            """
        )
    record = build_jobs.get_job("legacy-job", "alice")
    assert record is not None
    assert record["id"] == "legacy-job"
    assert record["status"] == "queued"
    assert record["project_version"] == 1
    assert record["build_evidence"] == {}
    assert record["build_manifest"] == {}
    assert record["build_manifest_sha256"] is None
    assert record["runner_profile"] is None
    assert record["runner_image_reference"] is None
    with build_jobs._connect() as connection:
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(build_jobs)")}
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert {
        "evidence_json",
        "build_manifest_json",
        "build_manifest_sha256",
        "runner_profile",
        "runner_image_reference",
    } <= columns
    assert "build_artifacts" in tables


def test_build_evidence_is_bounded_and_strictly_json_serializable():
    assert build_jobs._serialize_build_evidence({"runner": "docker"}) == (
        '{"runner":"docker"}'
    )
    with pytest.raises(ValueError, match="finite"):
        build_jobs._serialize_build_evidence({"duration": float("nan")})
    with pytest.raises(ValueError, match="16 KiB"):
        build_jobs._serialize_build_evidence({"report": "x" * (16 * 1024)})

@pytest.mark.parametrize(
    ("column", "stored_value", "expected_label"),
    [
        ("evidence_json", "{", "execution evidence"),
        ("evidence_json", "[]", "execution evidence"),
        ("build_manifest_json", "{", "manifest"),
        ("build_manifest_json", "[]", "manifest"),
    ],
)
def test_build_job_rejects_corrupted_stored_json_objects(
    tmp_path, monkeypatch, column, stored_value, expected_label
):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "build-corrupt-record.sqlite3")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    created = build_jobs.create_job(
        owner_id="alice",
        project_id="project-corrupt-record",
        project=project_fixture(),
    )
    with build_jobs._connect() as connection:
        connection.execute(
            f"UPDATE build_jobs SET {column} = ? WHERE id = ? AND owner_id = ?",
            (stored_value, created["id"], "alice"),
        )

    with pytest.raises(ValueError, match=f"Stored build {expected_label}"):
        build_jobs.get_job(created["id"], "alice")


@pytest.mark.parametrize("version", [True, 0, -1, 1.5, "3", None])
def test_build_queue_rejects_non_positive_integer_project_versions(
    tmp_path, monkeypatch, version
):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "build-invalid-version.sqlite3")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    project = project_fixture()
    project["version_number"] = version

    with pytest.raises(ValueError, match="positive integer"):
        build_jobs.create_job(
            owner_id="alice",
            project_id="project-invalid-version",
            project=project,
        )


@pytest.mark.parametrize(
    ("owner_id", "project_id"),
    [("", "project-1"), ("alice", ""), (" " * 2, "project-1"), ("alice", " " * 2)],
)
def test_build_queue_rejects_blank_owner_or_project_ids(
    tmp_path, monkeypatch, owner_id, project_id
):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "build-invalid-identity.sqlite3")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(ValueError, match="identifier is invalid"):
        build_jobs.create_job(
            owner_id=owner_id,
            project_id=project_id,
            project=project_fixture(),
        )
