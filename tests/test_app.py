from fastapi.testclient import TestClient

from app import storage
from app.main import app
from app.schema import AppBlock, AppDocument


def make_client(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "test.sqlite3")
    monkeypatch.delenv("HF_TOKEN", raising=False)
    return TestClient(app)


def test_health_and_demo_config(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    assert client.get("/api/health").json() == {"status": "ok", "service": "unfold"}
    config = client.get("/api/config").json()
    assert config["mode"] == "demo"
    assert config["huggingface_configured"] is False
    assert "token" not in str(config).lower()


def test_materialize_save_refine_and_delete(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    response = client.post(
        "/api/materialize",
        data={"prompt": "Create a weekly habit tracker"},
    )
    assert response.status_code == 200
    created = response.json()
    assert created["document"]["title"] == "Progress tracker"
    assert created["id"]

    listed = client.get("/api/apps").json()["items"]
    assert len(listed) == 1
    assert listed[0]["id"] == created["id"]

    assert client.get("/api/apps/" + created["id"]).status_code == 200
    refined = client.post(
        "/api/apps/" + created["id"] + "/refine",
        json={"prompt": "Add a section about weekly review"},
    )
    assert refined.status_code == 200
    assert any(block["kind"] == "callout" for block in refined.json()["document"]["blocks"])

    assert client.delete("/api/apps/" + created["id"]).status_code == 200
    assert client.get("/api/apps/" + created["id"]).status_code == 404


def test_csv_upload_creates_table(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    response = client.post(
        "/api/materialize",
        data={"prompt": "Explore this information"},
        files={"file": ("sales.csv", b"month,total\nJan,12\nFeb,18\n", "text/csv")},
    )
    assert response.status_code == 200
    blocks = response.json()["document"]["blocks"]
    table = next(block for block in blocks if block["kind"] == "table")
    assert table["columns"] == ["month", "total"]
    assert table["rows"][0] == ["Jan", "12"]


def test_rejects_unsupported_upload(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    response = client.post(
        "/api/materialize",
        data={"prompt": "Make a tool"},
        files={"file": ("payload.exe", b"not executable", "application/octet-stream")},
    )
    assert response.status_code == 400


def test_requires_prompt_or_file(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    response = client.post("/api/materialize", data={"prompt": ""})
    assert response.status_code == 422


def test_schema_rejects_unapproved_component_and_malformed_table():
    try:
        AppBlock.model_validate({"kind": "script", "text": "alert(1)"})
        assert False, "unapproved component should be rejected"
    except ValueError:
        pass

    try:
        AppBlock.model_validate(
            {"kind": "table", "columns": ["a", "b"], "rows": [["only one"]]}
        )
        assert False, "row width mismatch should be rejected"
    except ValueError:
        pass


def test_document_rejects_arbitrary_html_field():
    try:
        AppDocument.model_validate(
            {
                "title": "Bad app",
                "summary": "No arbitrary HTML",
                "blocks": [{"kind": "paragraph", "text": "hello", "html": "<script>"}],
            }
        )
        assert False, "unknown field should be rejected"
    except ValueError:
        pass


def test_home_page_and_static_assets_are_served(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    home = client.get("/")
    script = client.get("/static/app.js")
    styles = client.get("/static/styles.css")
    assert home.status_code == 200
    assert "UNFOLD" in home.text
    assert script.status_code == 200
    assert "textContent" in script.text
    assert "innerHTML" not in script.text
    assert styles.status_code == 200


def test_huggingface_configuration_never_returns_the_token(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    monkeypatch.setenv("HF_TOKEN", "hf_test_secret_do_not_expose")
    monkeypatch.setenv("HF_MODEL", "deepseek-ai/DeepSeek-V4.1-Flash:cheapest")
    config = client.get("/api/config").json()
    assert config["mode"] == "huggingface"
    assert config["huggingface_configured"] is True
    assert config["model"] == "deepseek-ai/DeepSeek-V4.1-Flash:cheapest"
    assert "hf_test_secret_do_not_expose" not in str(config)


def test_keyword_search_finds_saved_workspace(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    created = client.post(
        "/api/materialize", data={"prompt": "Create a weekly habit tracker"}
    ).json()
    result = client.get("/api/search", params={"q": "habit tracker"})
    assert result.status_code == 200
    assert result.json()["mode"] == "keyword"
    assert result.json()["items"][0]["id"] == created["id"]


def test_code_project_requires_huggingface_token(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    response = client.post(
        "/api/projects/generate",
        json={"prompt": "Build a small calculator with keyboard support"},
    )
    assert response.status_code == 503
    assert "HF_TOKEN" in response.json()["detail"]


def test_code_project_path_validation_rejects_traversal():
    from app.project_schema import ProjectFile
    try:
        ProjectFile(path="../escape.py", content="print('bad')")
        assert False, "path traversal must be rejected"
    except ValueError:
        pass


def test_generated_code_project_zip_download(tmp_path, monkeypatch):
    import io
    import zipfile

    from app import project_engine
    from app.project_schema import CodeProjectDocument, ProjectFile

    client = make_client(tmp_path, monkeypatch)

    async def fake_generate(prompt, stack):
        return CodeProjectDocument(
            name="Tiny Calculator",
            summary="A basic calculator project.",
            stack=stack,
            files=[
                ProjectFile(path="index.html", content="<h1>Calculator</h1>"),
                ProjectFile(path="app.js", content="console.log('ready');"),
            ],
        )

    monkeypatch.setattr(project_engine, "generate_project", fake_generate)
    created = client.post(
        "/api/projects/generate",
        json={"prompt": "Build a basic calculator", "stack": "Vanilla HTML, CSS and JavaScript"},
    )
    assert created.status_code == 200
    record = created.json()
    assert len(record["files"]) == 2
    downloaded = client.get("/api/projects/" + record["id"] + "/download")
    assert downloaded.status_code == 200
    with zipfile.ZipFile(io.BytesIO(downloaded.content)) as archive:
        assert set(archive.namelist()) == {"index.html", "app.js"}


def test_upload_picker_includes_vision_image_formats(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    home = client.get("/")
    assert home.status_code == 200
    assert '.png,.jpg,.jpeg,.webp' in home.text
