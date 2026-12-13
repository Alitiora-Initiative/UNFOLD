import hashlib
import io
import json
import zipfile

import pytest

from fastapi.testclient import TestClient

from app import engine, project_engine, rate_limit, storage
from app.main import app
from app.project_schema import CodeProjectDocument, ProjectFile
from app.schema import AppBlock, AppDocument


def make_client(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "test.sqlite3")
    rate_limit.limiter.reset()
    monkeypatch.setenv("LLM_PROVIDER", "hf_router")
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_PUBLISHABLE_KEY", raising=False)
    monkeypatch.delenv("UNFOLD_MCP_RESOURCE_URL", raising=False)
    monkeypatch.delenv("HF_TOKEN", raising=False)
    return TestClient(app)


def sample_document(title="Verified test workspace"):
    return AppDocument(
        title=title,
        summary="A test fixture used only by the automated test suite.",
        category="Test fixture",
        blocks=[
            AppBlock(kind="heading", text="Test fixture"),
            AppBlock(kind="paragraph", text="Synthetic test data; never inserted into production."),
        ],
    )


def test_health_config_and_no_secret_leak(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    assert client.get("/api/health").json()["version"] == "0.7.0"
    config = client.get("/api/config").json()
    assert config["provider"] == "hf_router"
    assert config["configured"] is False
    assert config["fake_data_fallback"] is False
    assert "token" not in str(config).lower()


def test_readiness_reports_the_selected_database_backend(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    response = client.get("/api/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert response.json()["database_backend"] == "sqlite"


def test_model_health_reports_missing_token(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    assert client.get("/api/models/health").json()["status"] == "not_configured"


def test_materialize_fails_closed_without_model(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    response = client.post("/api/materialize", data={"prompt": "Create a real project planner"})
    assert response.status_code == 503
    assert "No model is configured" in response.json()["detail"]
    assert client.get("/api/apps").json()["items"] == []


def test_materialize_save_refine_and_delete_with_model_fixture(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)

    async def fake_materialize(**kwargs):
        assert kwargs["prompt"] == "Create a workspace from verified source"
        return sample_document()

    async def fake_refine(document, prompt):
        updated = document.model_copy(deep=True)
        updated.blocks.append(AppBlock(kind="callout", title="Review", text=prompt))
        return updated

    monkeypatch.setattr(engine, "materialize", fake_materialize)
    monkeypatch.setattr(engine, "refine", fake_refine)
    response = client.post("/api/materialize", data={"prompt": "Create a workspace from verified source"})
    assert response.status_code == 200
    created = response.json()
    assert created["document"]["title"] == "Verified test workspace"
    assert client.get("/api/apps").json()["items"][0]["id"] == created["id"]
    assert client.get("/api/apps/" + created["id"]).status_code == 200

    refined = client.post("/api/apps/" + created["id"] + "/refine", json={"prompt": "Add weekly review"})
    assert refined.status_code == 200
    assert refined.json()["document"]["blocks"][-1]["text"] == "Add weekly review"
    assert client.delete("/api/apps/" + created["id"]).status_code == 200
    assert client.get("/api/apps/" + created["id"]).status_code == 404


def test_csv_upload_passes_real_source_values_to_model(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    captured = {}

    async def fake_materialize(**kwargs):
        captured.update(kwargs)
        return sample_document("CSV source test")

    monkeypatch.setattr(engine, "materialize", fake_materialize)
    response = client.post(
        "/api/materialize",
        data={"prompt": "Create a tool from this dataset"},
        files={"file": ("sales.csv", b"month,total\nJan,12\nFeb,18\n", "text/csv")},
    )
    assert response.status_code == 200
    assert "Jan,12" in captured["source_text"]
    assert "Feb,18" in captured["source_text"]
    assert captured["source_type"] == "csv"


def test_image_upload_checks_file_signature(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    response = client.post(
        "/api/materialize",
        data={"prompt": "Inspect this image"},
        files={"file": ("image.png", b"not a png", "image/png")},
    )
    assert response.status_code == 400
    assert "extension and image content do not match" in response.json()["detail"]


def test_valid_png_signature_is_passed_to_model(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    captured = {}

    async def fake_materialize(**kwargs):
        captured.update(kwargs)
        return sample_document("Image source test")

    monkeypatch.setattr(engine, "materialize", fake_materialize)
    png_header = b"\x89PNG\r\n\x1a\n" + (b"\x00" * 24)
    response = client.post(
        "/api/materialize",
        data={"prompt": "Turn this screenshot into an app"},
        files={"file": ("screen.png", png_header, "image/png")},
    )
    assert response.status_code == 200
    assert captured["source_type"] == "image"
    assert captured["image_data_uri"].startswith("data:image/png;base64,")


def test_rejects_unsupported_upload(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    response = client.post(
        "/api/materialize",
        data={"prompt": "Make a tool"},
        files={"file": ("payload.exe", b"not executable", "application/octet-stream")},
    )
    assert response.status_code == 400


def test_schema_rejects_unapproved_component_and_malformed_table():
    for value in (
        {"kind": "script", "text": "alert(1)"},
        {"kind": "table", "columns": ["a", "b"], "rows": [["only one"]]},
    ):
        try:
            AppBlock.model_validate(value)
            assert False, "invalid component should be rejected"
        except ValueError:
            pass


def test_document_rejects_arbitrary_html_field():
    try:
        AppDocument.model_validate({
            "title": "Bad app",
            "summary": "No arbitrary HTML",
            "blocks": [{"kind": "paragraph", "text": "hello", "html": "<script>"}],
        })
        assert False, "unknown field should be rejected"
    except ValueError:
        pass


def test_huggingface_token_never_appears_in_public_config(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    monkeypatch.setenv("HF_TOKEN", "hf_test_secret_do_not_expose")
    config = client.get("/api/config").json()
    assert config["provider"] == "hf_router"
    assert config["configured"] is True
    assert config["model"] == "Qwen/Qwen4-35B-A3B:featherless-ai"
    assert "hf_test_secret_do_not_expose" not in str(config)


def test_huggingface_health_says_configured_not_probed(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    monkeypatch.setenv("HF_TOKEN", "hf_test_token")
    result = client.get("/api/models/health").json()
    assert result["status"] == "configured_not_probed"
    assert result["configured"] is True


def test_keyword_search_finds_saved_workspace_without_embeddings(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    created = storage.store_app(sample_document("Habit planning workspace"))
    result = client.get("/api/search", params={"q": "habit planning"})
    assert result.status_code == 200
    assert result.json()["mode"] == "keyword"
    assert result.json()["items"][0]["id"] == created["id"]


def test_code_project_fails_closed_without_model(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    response = client.post(
        "/api/projects/generate",
        json={"prompt": "Build a calculator with keyboard support"},
    )
    assert response.status_code == 503
    assert "no model configured" in response.json()["detail"].lower()


def test_project_path_validation_rejects_traversal_windows_and_secrets():
    unsafe_paths = (
        "../escape.py",
        "/absolute.py",
        "C:/absolute.py",
        "nested/C:/absolute.py",
        ".env",
        "keys/private.pem",
        "node_modules/pkg/index.js",
        "folder/name:stream.py",
        "bad?.py",
        "bad*.py",
        "trailing./main.py",
        "trailing /main.py",
        "CONIN$.txt",
        "cafe\u0301.py",
    )
    for path in unsafe_paths:
        try:
            ProjectFile(path=path, content="safe fixture")
            assert False, f"unsafe path should be rejected: {path}"
        except ValueError:
            pass
    try:
        ProjectFile(path="settings.py", content='TOKEN = "hf_12345678901234567890123456789012"')
        assert False, "credential-shaped data should be rejected"
    except ValueError:
        pass

    try:
        CodeProjectDocument(
            name="Case collision",
            summary="Portable files must not collide on Windows.",
            stack="Python",
            files=[
                ProjectFile(path="README.md", content="# test"),
                ProjectFile(path="main.py", content="print(1)"),
                ProjectFile(path="Main.py", content="print(2)"),
            ],
        )
        assert False, "case-insensitive file collisions should be rejected"
    except ValueError as exc:
        assert "case-insensitive" in str(exc)


def test_generated_code_project_zip_download(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)

    async def fake_generate(prompt, stack):
        return CodeProjectDocument(
            name="Tiny Calculator",
            summary="A basic calculator project used only as a ZIP fixture.",
            stack=stack,
            files=[
                ProjectFile(path="index.html", content="<h1>Calculator</h1>"),
                ProjectFile(path="app.js", content="console.log('fixture');"),
            ],
        )

    monkeypatch.setattr(project_engine, "generate_project", fake_generate)
    created = client.post(
        "/api/projects/generate",
        json={"prompt": "Build a basic calculator", "stack": "Vanilla HTML, CSS and JavaScript"},
    )
    assert created.status_code == 200
    record = created.json()
    downloaded = client.get("/api/projects/" + record["id"] + "/download")
    assert downloaded.status_code == 200
    with zipfile.ZipFile(io.BytesIO(downloaded.content)) as archive:
        names = set(archive.namelist())
        assert {"index.html", "app.js"} <= names
        assert {
            "UNFOLD_EXPORT_MANIFEST.json",
            "UNFOLD_EXPORT_SHA256SUMS.txt",
        } <= names


def test_security_headers_and_static_assets(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/styles.css").status_code == 200


def test_frontend_discloses_qwen4_and_no_demo_generator(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    home = client.get("/").text
    assert "configured Qwen4 engine" in home
    assert "Qwen3-Coder-Next" not in home
    assert '.png,.jpg,.jpeg,.webp' in home



def test_build_endpoints_require_postgres_and_do_not_run_in_sqlite(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    response = client.post("/api/projects/any-project/build")
    assert response.status_code == 503
    assert "requires PostgreSQL" in response.json()["detail"]

    status = client.get("/api/build-jobs/unknown-job")
    assert status.status_code == 503



def test_build_result_download_rejects_missing_or_active_jobs(tmp_path, monkeypatch):
    from app import build_jobs, database

    client = make_client(tmp_path, monkeypatch)
    monkeypatch.setattr(database, "is_postgres_configured", lambda: True)
    monkeypatch.setattr(build_jobs, "get_job_bundle_record", lambda job_id, owner_id: None)

    missing = client.get("/api/build-jobs/missing/download")
    assert missing.status_code == 404

    monkeypatch.setattr(
        build_jobs,
        "get_job_bundle_record",
        lambda job_id, owner_id: {
            "id": job_id,
            "project_name": "Active fixture",
            "status": "running",
        },
    )
    active = client.get("/api/build-jobs/active/download")
    assert active.status_code == 409
    assert "only after the job finishes" in active.json()["detail"]


def test_build_result_download_returns_owner_scoped_deterministic_bundle(tmp_path, monkeypatch):
    import hashlib
    import json
    from app import build_jobs, database

    client = make_client(tmp_path, monkeypatch)
    monkeypatch.setattr(database, "is_postgres_configured", lambda: True)
    source = json.dumps(
        {
            "name": "Tiny Calculator",
            "summary": "Build bundle route fixture.",
            "stack": "Python",
            "files": [
                {"path": "app.py", "content": "print('verified')\\n"},
                {"path": "README.md", "content": "# Tiny Calculator\\n"},
            ],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    record = {
        "id": "build-1234567890",
        "project_id": "project-bundle",
        "project_version": 2,
        "project_name": "Tiny Calculator",
        "stack": "Python",
        "status": "succeeded",
        "source_json": source,
        "source_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "build_manifest": {},
        "build_manifest_sha256": None,
        "runner_profile": None,
        "runner_image_reference": None,
        "build_evidence": {"schema_version": 1, "build_manifest_status": "legacy_unmanifested"},
        "queued_at": "2026-12-09T00:00:00+00:00",
        "started_at": "2026-12-09T00:00:01+00:00",
        "finished_at": "2026-12-09T00:00:02+00:00",
        "attempts": 1,
        "exit_code": 0,
        "duration_ms": 1000,
        "error_code": None,
        "logs": "PASS: source checks\\n",
    }
    calls = {}

    def get_record(job_id, owner_id):
        calls["job_id"] = job_id
        calls["owner_id"] = owner_id
        return record

    monkeypatch.setattr(build_jobs, "get_job_bundle_record", get_record)

    response = client.get("/api/build-jobs/build-1234567890/download")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["X-UNFOLD-Bundle-Format"] == "unfold.build-result.v1"
    assert response.headers["X-UNFOLD-Bundle-SHA256"] == hashlib.sha256(response.content).hexdigest()
    assert 'filename="tiny-calculator-build-1234567890-build.zip"' in response.headers["content-disposition"]
    assert calls["job_id"] == "build-1234567890"
    assert isinstance(calls["owner_id"], str) and calls["owner_id"]
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        assert {"source/app.py", "source/README.md"} <= names
        assert {
            "UNFOLD_BUILD_RESULT.json",
            "build-manifest.json",
            "build-evidence.json",
            "build.log",
            "SHA256SUMS.txt",
        } <= names
        result = json.loads(archive.read("UNFOLD_BUILD_RESULT.json"))
        assert result["source"]["snapshot_sha256"] == record["source_sha256"]
        assert result["build_manifest"]["status"] == "legacy_unmanifested"


def test_public_capabilities_and_extension_catalogue_are_safe(tmp_path, monkeypatch):
    monkeypatch.delenv("UNFOLD_EXTENSION_REVIEWER_IDS", raising=False)
    client = make_client(tmp_path, monkeypatch)
    capabilities_response = client.get("/api/capabilities")
    assert capabilities_response.status_code == 200
    capability_data = capabilities_response.json()
    assert [item["id"] for item in capability_data["runners"]] == ["default", "native", "go", "dotnet", "rust", "typescript", "solidity"]
    assert "Docker" not in str(capability_data.get("private_environment", {}))

    extension_response = client.get("/api/extensions")
    assert extension_response.status_code == 200
    extension_data = extension_response.json()
    assert extension_data["items"] == []
    assert extension_data["owned"] == []
    assert extension_data["installed"] == []
    assert extension_data["can_review"] is False



def test_agent_gateway_status_is_explicitly_disabled_without_auth_configuration(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    response = client.get("/api/agents/status")
    assert response.status_code == 200
    payload = response.json()
    assert payload["enabled"] is False
    assert payload["endpoint"] is None
    assert payload["capabilities"] == []


def test_agent_proposal_api_fails_closed_without_postgres(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    response = client.get("/api/agent-proposals")
    assert response.status_code == 503
    assert "PostgreSQL" in response.json()["detail"]


def test_project_environment_lock_download_is_owner_scoped_and_deterministic(
    tmp_path, monkeypatch
):
    from app import storage

    client = make_client(tmp_path, monkeypatch)
    record = {
        "id": "project-environment",
        "version_number": 4,
        "name": "Portable Rust project",
        "summary": "Owner-scoped environment lock fixture.",
        "stack": "Rust",
        "files": [
            {
                "path": "Cargo.toml",
                "content": '[package]\nname = "portable"\nversion = "0.1.0"\nedition = "2021"\n',
            },
            {"path": "src/lib.rs", "content": "pub fn ready() -> bool { true }\n"},
            {
                "path": "unfold.project.toml",
                "content": (
                    'format = "unfold.project"\n'
                    'format_version = 1\n'
                    '[project]\n'
                    'name = "Portable Rust project"\n'
                    'stack = "Rust"\n'
                    '[environment]\n'
                    'runner_profile = "rust"\n'
                    'target = "linux-x86_64"\n'
                    'dependency_policy = "registered-profile"\n'
                ),
            },
        ],
    }
    monkeypatch.setattr(storage, "get_code_project", lambda project_id, owner_id: record)

    response = client.get("/api/projects/project-environment/environment-lock")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.headers["content-disposition"] == 'attachment; filename="unfold.environment.lock.json"'
    lock = json.loads(response.content)
    assert lock["format"] == "unfold.environment-lock"
    assert lock["toolchain"]["runner_profile"] == "rust"
    assert lock["dependencies"]["network_access"] is False
    assert response.headers["X-UNFOLD-Environment-Lock-File-SHA256"] == hashlib.sha256(
        response.content
    ).hexdigest()
    assert len(response.headers["X-UNFOLD-Environment-Lock-SHA256"]) == 64


def test_project_environment_lock_download_requires_valid_descriptor(
    tmp_path, monkeypatch
):
    from app import storage

    client = make_client(tmp_path, monkeypatch)
    record = {
        "id": "project-no-environment",
        "version_number": 1,
        "name": "Default project",
        "summary": "No environment declaration.",
        "stack": "Python",
        "files": [{"path": "main.py", "content": "print('hello')\n"}],
    }
    monkeypatch.setattr(storage, "get_code_project", lambda project_id, owner_id: record)

    missing = client.get("/api/projects/project-no-environment/environment-lock")
    assert missing.status_code == 409

    invalid = dict(record)
    invalid["files"] = [
        *record["files"],
        {"path": "unfold.project.toml", "content": "format = invalid"},
    ]
    monkeypatch.setattr(storage, "get_code_project", lambda project_id, owner_id: invalid)
    rejected = client.get("/api/projects/project-no-environment/environment-lock")
    assert rejected.status_code == 422


def test_project_archive_import_creates_new_owner_scoped_saved_project(
    tmp_path, monkeypatch
):
    from app import auth, storage
    from app.project_export import build_project_archive

    client = make_client(tmp_path, monkeypatch)
    document = CodeProjectDocument(
        name="Imported Rust project",
        summary="A verified source archive fixture.",
        stack="Rust crypto project",
        files=[
            ProjectFile(path="README.md", content="# Imported project\\n"),
            ProjectFile(
                path="Cargo.toml",
                content='[package]\\nname = "imported"\\nversion = "0.1.0"\\nedition = "2021"\\n',
            ),
            ProjectFile(path="src/lib.rs", content="pub fn answer() -> u8 { 42 }\\n"),
        ],
    )
    archive = build_project_archive({
        "name": document.name,
        "summary": document.summary,
        "stack": document.stack,
        "version_number": 4,
        "files": [item.model_dump(mode="json") for item in document.files],
    })
    previous_override = app.dependency_overrides.get(auth.current_owner_id)
    app.dependency_overrides[auth.current_owner_id] = lambda: "import-owner"
    try:
        response = client.post(
            "/api/projects/import",
            files={"file": ("portable-project.zip", archive, "application/zip")},
        )
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(auth.current_owner_id, None)
        else:
            app.dependency_overrides[auth.current_owner_id] = previous_override

    assert response.status_code == 200
    created = response.json()
    assert created["name"] == document.name
    assert created["version_number"] == 1
    saved = storage.get_code_project(created["id"], owner_id="import-owner")
    assert saved is not None
    assert {item["path"] for item in saved["files"]} == {item.path for item in document.files}
    assert storage.get_code_project(created["id"], owner_id="different-owner") is None


def test_project_archive_import_rejects_invalid_format_and_tampering(tmp_path, monkeypatch):
    from app.project_export import build_project_archive

    client = make_client(tmp_path, monkeypatch)
    invalid = client.post(
        "/api/projects/import",
        files={"file": ("invalid.zip", b"not a zip", "application/zip")},
    )
    assert invalid.status_code == 422

    project = {
        "name": "Import fixture",
        "summary": "Tamper test",
        "stack": "Python CLI tool",
        "files": [
            {"path": "README.md", "content": "# Import fixture\\n"},
            {"path": "main.py", "content": "print('verified')\\n"},
        ],
    }
    archive = build_project_archive(project)
    with zipfile.ZipFile(io.BytesIO(archive)) as original:
        entries = {name: original.read(name) for name in original.namelist()}
    entries["main.py"] = b"print('tampered')\\n"
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as changed:
        for name, content in entries.items():
            changed.writestr(name, content)

    tampered = client.post(
        "/api/projects/import",
        files={"file": ("tampered.zip", output.getvalue(), "application/zip")},
    )
    assert tampered.status_code == 422
    assert "digest" in tampered.json()["detail"].lower()


def test_project_archive_import_rejects_wrong_extension_and_oversized_file(
    tmp_path, monkeypatch
):
    from app import project_import

    client = make_client(tmp_path, monkeypatch)
    wrong_extension = client.post(
        "/api/projects/import",
        files={"file": ("project.tar", b"content", "application/octet-stream")},
    )
    assert wrong_extension.status_code == 400

    monkeypatch.setattr(project_import, "MAX_ARCHIVE_BYTES", 32)
    oversized = client.post(
        "/api/projects/import",
        files={"file": ("project.zip", b"x" * 64, "application/zip")},
    )
    assert oversized.status_code == 413

@pytest.mark.parametrize(
    "paths",
    [
        ("src.py", "src.py/main.rs"),
        ("SRC.py", "src.py/main.rs"),
        ("src.txt", "src.txt/main.rs"),
    ],
)
def test_project_path_validation_rejects_file_directory_prefix_collisions(paths):
    with pytest.raises(ValueError, match="directory prefix"):
        CodeProjectDocument(
            name="Prefix collision",
            summary="A file cannot also be a parent directory.",
            stack="Rust",
            files=[
                ProjectFile(path=paths[0], content="file"),
                ProjectFile(path=paths[1], content="nested file"),
            ],
        )
