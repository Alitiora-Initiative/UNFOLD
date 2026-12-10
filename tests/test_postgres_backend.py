"""Real PostgreSQL integration tests. Skipped unless POSTGRES_TEST_URL is provided."""
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import build_jobs, database, db_migrations, storage, usage
from app.schema import AppBlock, AppDocument
from app.project_schema import CodeProjectDocument, ProjectFile


POSTGRES_URL = os.getenv("POSTGRES_TEST_URL", "").strip()
pytestmark = pytest.mark.skipif(
    not POSTGRES_URL,
    reason="POSTGRES_TEST_URL is not configured",
)


def test_postgres_migrations_storage_versions_and_monthly_usage(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", POSTGRES_URL)
    # Supabase roles are simulated in the isolated CI database so public grants
    # and the no-direct-client-access migration can be tested on PostgreSQL.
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
                # The identifiers are fixed constants, never caller input.
                connection.execute(f"CREATE ROLE {role} NOLOGIN")
    first_application = db_migrations.apply_migrations()
    assert all(version >= 1 for version in first_application)
    assert db_migrations.apply_migrations() == []
    with database.connect_postgres() as connection:
        rls_rows = connection.execute(
            "SELECT relname, relrowsecurity FROM pg_class "
            "WHERE oid IN ('public.applications'::regclass, 'public.code_projects'::regclass, "
            "'public.build_jobs'::regclass, 'public.embedding_cache'::regclass, 'public.extension_packages'::regclass, "
            "'public.extension_installs'::regclass, 'public.domain_events'::regclass, 'public.event_outbox'::regclass, 'public.agent_proposals'::regclass)"
        ).fetchall()
    assert {row["relname"] for row in rls_rows} == {"applications", "code_projects", "build_jobs", "embedding_cache", "extension_packages", "extension_installs", "domain_events", "event_outbox", "agent_proposals"}
    assert all(row["relrowsecurity"] for row in rls_rows)
    with database.connect_postgres() as connection:
        public_table_grants = connection.execute(
            "SELECT grantee, table_name, privilege_type "
            "FROM information_schema.role_table_grants "
            "WHERE table_schema = 'public' "
            "AND grantee IN ('anon', 'authenticated', 'PUBLIC')"
        ).fetchall()
        assert public_table_grants == []
        assert connection.execute(
            "SELECT has_schema_privilege('anon', 'public', 'CREATE') AS can_create"
        ).fetchone()["can_create"] is False
        assert connection.execute(
            "SELECT has_schema_privilege('authenticated', 'public', 'USAGE') AS can_use"
        ).fetchone()["can_use"] is False
        connection.execute("CREATE TABLE public.unfold_privilege_probe (id INTEGER)")
        assert connection.execute(
            "SELECT has_table_privilege('anon', 'public.unfold_privilege_probe', 'TRUNCATE') AS can_truncate"
        ).fetchone()["can_truncate"] is False
        connection.execute("DROP TABLE public.unfold_privilege_probe")
    with database.connect_postgres() as connection:
        index_exists = connection.execute(
            "SELECT 1 FROM pg_indexes WHERE schemaname = 'public' AND indexname = 'idx_build_jobs_project_id'"
        ).fetchone()
    assert index_exists is not None

    # This CI database is disposable. Reset it so the test can be rerun as a
    # separate integration step after the main pytest suite.
    with database.connect_postgres() as connection:
        connection.execute(
            "TRUNCATE agent_proposals, event_outbox, domain_events, extension_installs, extension_packages, build_jobs, usage_events, embedding_cache, project_versions, code_projects, "
            "application_versions, applications, schema_migrations RESTART IDENTITY CASCADE"
        )
    assert db_migrations.apply_migrations() == [1, 2, 3, 4, 5, 6, 7, 8, 9]

    document = AppDocument(
        title="PostgreSQL tenant fixture",
        summary="An integration fixture stored in the PostgreSQL test service.",
        category="Test",
        blocks=[AppBlock(kind="paragraph", text="PostgreSQL storage test.")],
    )
    alice = storage.store_app(document, owner_id="alice")
    bob = storage.store_app(
        document.model_copy(update={"title": "Bob workspace"}),
        owner_id="bob",
    )
    assert storage.get_app(alice["id"], owner_id="alice")["title"] == "PostgreSQL tenant fixture"
    assert storage.get_app(alice["id"], owner_id="bob") is None
    assert [item["id"] for item in storage.list_apps("alice")] == [alice["id"]]

    # Semantic embedding cache rows are private to their tenant even when
    # the source text happens to produce the same content digest.
    cache_key = "a" * 64
    storage.set_cached_embedding("alice", cache_key, [0.1, 0.2, 0.3])
    assert storage.get_cached_embedding("alice", cache_key) == [0.1, 0.2, 0.3]
    assert storage.get_cached_embedding("bob", cache_key) is None
    storage.set_cached_embedding("bob", cache_key, [0.9, 0.8, 0.7])
    assert storage.get_cached_embedding("bob", cache_key) == [0.9, 0.8, 0.7]
    assert storage.get_cached_embedding("alice", cache_key) == [0.1, 0.2, 0.3]

    updated = storage.update_app(
        alice["id"], document.model_copy(update={"title": "Alice v2"}), owner_id="alice"
    )
    assert updated["version_number"] == 2
    assert len(storage.list_app_versions(alice["id"], "alice")) == 2
    restored = storage.restore_app_version(alice["id"], 1, owner_id="alice")
    assert restored["version_number"] == 3
    assert storage.get_app(bob["id"], owner_id="alice") is None

    project = CodeProjectDocument(
        name="PostgreSQL source fixture",
        summary="Integration fixture",
        stack="Python",
        files=[
            ProjectFile(path="README.md", content="# Fixture"),
            ProjectFile(path="tests/test_fixture.py", content="def test_fixture():\n    assert True\n"),
            ProjectFile(path="app.py", content="def answer():\n    return 42\n"),
        ],
    )
    saved_project = storage.store_code_project(project, owner_id="alice")
    assert storage.get_code_project(saved_project["id"], "bob") is None
    assert storage.get_code_project(saved_project["id"], "alice")["name"] == project.name

    # Build jobs retain immutable source snapshots and enforce owner isolation.
    source_record = storage.get_code_project(saved_project["id"], "alice")
    queued = build_jobs.create_job(
        owner_id="alice",
        project_id=saved_project["id"],
        project=source_record,
    )
    assert queued["status"] == "queued"
    assert queued["contract_version"] == 1
    assert len(queued["snapshot_digest"]) == 64
    assert queued["runner_profile"] == "default"
    assert build_jobs.get_job(queued["id"], "bob") is None
    claimed = build_jobs.claim_next_job("postgres-ci-worker")
    assert claimed["id"] == queued["id"]
    assert claimed["status"] == "running"
    assert build_jobs.heartbeat_job(queued["id"], "postgres-ci-worker") is True
    assert build_jobs.finish_job(
        queued["id"],
        "postgres-ci-worker",
        status="succeeded",
        exit_code=0,
        duration_ms=12,
        logs="PASS: source checks",
    ) is True
    completed = build_jobs.get_job(queued["id"], "alice")
    assert completed["status"] == "succeeded"
    assert completed["logs"] == "PASS: source checks"
    assert completed["exit_code"] == 0
    assert len(completed["result_digest"]) == 64
    result_record = {
        "contract_version": completed["contract_version"],
        "job_id": queued["id"],
        "owner_id": "alice",
        "project_id": saved_project["id"],
        "project_version": queued["project_version"],
        "snapshot_digest": queued["snapshot_digest"],
        "runner_profile": queued["runner_profile"],
        "status": "succeeded",
        "exit_code": 0,
        "duration_ms": 12,
        "logs": "PASS: source checks",
        "error_code": None,
    }
    expected_result_digest = hashlib.sha256(
        json.dumps(
            result_record, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    ).hexdigest()
    assert completed["result_digest"] == expected_result_digest
    assert build_jobs.get_job(queued["id"], "bob") is None
    assert storage.delete_code_project(saved_project["id"], owner_id="alice") is True
    assert build_jobs.get_job(queued["id"], "alice") is None

    request_id, _ = usage.reserve_usage(
        owner_id="alice",
        action="code",
        provider="test",
        model="fake",
        messages=[{"role": "user", "content": "private test prompt"}],
        max_tokens=64,
    )
    usage.finish_usage(
        request_id,
        status="succeeded",
        completion_tokens=9,
        provider_prompt_tokens=11,
        provider_completion_tokens=9,
    )
    assert usage.summary("alice")["tokens_used"] == 20
    assert usage.summary("alice")["provider_reported_requests"] == 1
    assert usage.summary("bob")["tokens_used"] == 0
    assert "private test prompt" not in str(usage.summary("alice"))

    monkeypatch.setenv("UNFOLD_MONTHLY_MAX_REQUESTS", "1")
    monkeypatch.setenv("UNFOLD_MONTHLY_MAX_TOKENS", "10000")

    def reserve_limit_slot():
        try:
            return usage.reserve_usage(
                owner_id="concurrent-owner",
                action="materialize",
                provider="test",
                model="fake",
                messages=[{"role": "user", "content": "concurrent"}],
                max_tokens=50,
            )
        except usage.UsageLimitExceeded:
            return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        reservations = list(executor.map(lambda _: reserve_limit_slot(), range(2)))
    accepted = [entry for entry in reservations if entry is not None]
    assert len(accepted) == 1
    usage.finish_usage(accepted[0][0], status="succeeded", completion_tokens=5)
    assert usage.summary("concurrent-owner")["requests_used"] == 1

    # Concurrent writes lock the owner record before incrementing version_number.
    race_document = AppDocument(
        title="Race fixture",
        summary="Version lock concurrency test.",
        category="Test",
        blocks=[AppBlock(kind="paragraph", text="Concurrent write test.")],
    )
    race_app = storage.store_app(race_document, owner_id="version-race")

    def update_race(index):
        return storage.update_app(
            race_app["id"],
            race_document.model_copy(update={"title": f"Version {index}"}),
            owner_id="version-race",
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        updated_versions = list(executor.map(update_race, (1, 2)))
    assert sorted(item["version_number"] for item in updated_versions) == [2, 3]
    assert len(storage.list_app_versions(race_app["id"], "version-race")) == 3

    assert storage.delete_app(alice["id"], owner_id="alice")
    assert storage.get_app(alice["id"], owner_id="alice") is None
    database.close_postgres_pool()
