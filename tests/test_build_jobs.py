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
    assert created["contract_version"] == 1
    assert len(created["snapshot_digest"]) == 64
    assert created["runner_profile"] == "default"
    assert created["result_digest"] is None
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


def test_build_runner_profile_is_bound_when_the_snapshot_is_queued(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "build-contract.sqlite3")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    project = project_fixture()
    project["files"] = [
        {"path": "Cargo.toml", "content": '[package]\\nname = "x"\\nversion = "0.1.0"\\nedition = "2024"\\n'},
        {"path": "src/lib.rs", "content": "pub fn ready() -> bool { true }"},
    ]
    queued = build_jobs.create_job(
        owner_id="alice",
        project_id="project-rust",
        project=project,
    )
    assert queued["runner_profile"] == "rust"
    assert len(queued["snapshot_digest"]) == 64


def test_mixed_language_snapshot_is_rejected_before_queueing(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "build-mixed.sqlite3")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    project = project_fixture()
    project["files"] = [
        {"path": "Cargo.toml", "content": '[package]\\nname = "x"\\nversion = "0.1.0"\\nedition = "2024"\\n'},
        {"path": "src/lib.rs", "content": "pub fn ready() -> bool { true }"},
        {"path": "foundry.toml", "content": "[profile.default]"},
        {"path": "src/Vault.sol", "content": "contract Vault {}"},
    ]
    with pytest.raises(ValueError, match="multiple language toolchain families"):
        build_jobs.create_job(
            owner_id="alice",
            project_id="project-mixed",
            project=project,
        )
