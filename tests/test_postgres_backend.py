"""Real PostgreSQL integration tests. Skipped unless POSTGRES_TEST_URL is provided."""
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


def test_postgres_migrations_storage_versions_and_monthly_usage(monkeypatch, tmp_path):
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
            "'public.build_jobs'::regclass, 'public.extension_packages'::regclass, "
            "'public.extension_installs'::regclass, 'public.domain_events'::regclass, 'public.event_outbox'::regclass, 'public.agent_proposals'::regclass, 'public.build_artifacts'::regclass)"
        ).fetchall()
    assert {row["relname"] for row in rls_rows} == {"applications", "code_projects", "build_jobs", "extension_packages", "extension_installs", "domain_events", "event_outbox", "agent_proposals", "build_artifacts"}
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
            "TRUNCATE agent_proposals, event_outbox, domain_events, extension_installs, extension_packages, build_artifacts, build_jobs, usage_events, embedding_cache, project_versions, code_projects, "
            "application_versions, applications, schema_migrations RESTART IDENTITY CASCADE"
        )
    assert db_migrations.apply_migrations() == list(range(1, 11))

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
    assert queued["build_manifest"]["format"] == "unfold.build-manifest"
    assert queued["runner_profile"] == "default"
    assert len(queued["build_manifest_sha256"]) == 64
    assert build_jobs.get_job(queued["id"], "bob") is None
    claimed = build_jobs.claim_next_job("postgres-ci-worker")
    assert claimed["id"] == queued["id"]
    assert claimed["status"] == "running"
    assert claimed["build_manifest_json"]
    assert claimed["build_manifest_sha256"] == queued["build_manifest_sha256"]
    assert build_jobs.heartbeat_job(queued["id"], "postgres-ci-worker") is True
    from app.build_artifacts import package_artifacts
    artifact_root = tmp_path / "postgres-build-artifacts"
    artifact_root.mkdir()
    (artifact_root / "program").write_bytes(b"verified compiled output")
    packed_artifacts = package_artifacts(artifact_root)
    assert packed_artifacts is not None
    assert build_jobs.finish_job(
        queued["id"],
        "postgres-ci-worker",
        status="succeeded",
        exit_code=0,
        duration_ms=12,
        logs="PASS: source checks",
        evidence={
            "schema_version": 1,
            "build_manifest_status": "verified",
            "runner_image_id": "sha256:" + ("a" * 64),
        },
        artifact_archive=packed_artifacts["archive"],
        artifact_sha256=packed_artifacts["sha256"],
        artifact_file_count=packed_artifacts["file_count"],
    ) is True
    completed = build_jobs.get_job(queued["id"], "alice")
    assert completed["status"] == "succeeded"
    assert completed["logs"] == "PASS: source checks"
    assert completed["exit_code"] == 0
    assert completed["build_evidence"]["build_manifest_status"] == "verified"
    assert completed["build_manifest_sha256"] == queued["build_manifest_sha256"]
    assert "artifact_archive" not in completed
    assert build_jobs.get_job(queued["id"], "bob") is None
    artifact_record = build_jobs.get_job_bundle_record(queued["id"], "alice")
    assert artifact_record is not None
    assert artifact_record["artifact_archive"] == packed_artifacts["archive"]
    assert artifact_record["artifact_sha256"] == packed_artifacts["sha256"]
    assert artifact_record["artifact_file_count"] == 1
    assert build_jobs.get_job_bundle_record(queued["id"], "bob") is None
    with database.connect_postgres() as connection:
        assert connection.execute(
            "SELECT owner_id FROM build_artifacts WHERE job_id = ?",
            (queued["id"],),
        ).fetchone()["owner_id"] == "alice"
    assert storage.delete_code_project(saved_project["id"], owner_id="alice") is True
    with database.connect_postgres() as connection:
        assert connection.execute(
            "SELECT 1 FROM build_artifacts WHERE job_id = ?",
            (queued["id"],),
        ).fetchone() is None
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
