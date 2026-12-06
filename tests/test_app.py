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
