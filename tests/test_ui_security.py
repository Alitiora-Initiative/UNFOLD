from fastapi.testclient import TestClient

from app.main import app


def test_auth_and_restricted_preview_controls_are_present():
    client = TestClient(app)
    html = client.get("/").text
    javascript = client.get("/static/app.js").text

    assert 'id="auth-signin"' in html
    assert 'id="auth-signup"' in html
    assert 'id="auth-google"' in html
    assert 'id="auth-forgot"' in html
    assert 'id="auth-update-password"' in html
    assert 'sandbox="allow-scripts"' in html
    assert "allow-same-origin" not in html
    assert "resetPasswordForEmail" in javascript
    assert "PASSWORD_RECOVERY" in javascript
    assert "updateUser({ password })" in javascript
    assert "refreshSession()" in javascript


def test_code_studio_version_history_and_preview_are_present():
    client = TestClient(app)
    html = client.get("/").text
    javascript = client.get("/static/app.js").text

    assert 'id="code-refine-form"' in html
    assert 'id="code-versions"' in html
    assert 'id="preview-project-button"' in html
    assert "createSandboxPreview" in javascript
    assert "connect-src 'none'" in javascript
    assert "restoreCodeProjectVersion" in javascript


def test_saved_code_projects_have_a_persistent_sidebar_and_reopen_flow():
    client = TestClient(app)
    html = client.get("/").text
    javascript = client.get("/static/app.js").text

    assert 'id="code-project-list"' in html
    assert 'id="code-project-count"' in html
    assert 'id="code-project-count"' in html
    assert 'api("/api/projects")' in javascript
    assert '"/api/projects/" + encodeURIComponent(id)' in javascript
    assert "renderSavedProjects" in javascript


def test_saved_project_list_and_delete_controls_exist():
    client = TestClient(app)
    html = client.get("/").text
    javascript = client.get("/static/app.js").text
    assert 'id="code-project-list"' in html
    assert 'id="delete-project-button"' in html
    assert 'id="preview-project-button"' in html
    assert "openCodeProject" in javascript
    assert "loadSaved" in javascript
    assert 'method: "DELETE"' in javascript


def test_interactive_workspace_version_history_and_restore_ui_are_present():
    client = TestClient(app)
    html = client.get("/").text
    javascript = client.get("/static/app.js").text
    assert 'id="workspace-version-panel"' in html
    assert 'id="workspace-versions"' in html
    assert "loadWorkspaceVersions" in javascript
    assert "restoreWorkspaceVersion" in javascript
    assert '"/versions"' in javascript


def test_learn_and_build_catalogue_uses_supported_code_studio_starters():
    client = TestClient(app)
    page = client.get("/static/learn.html")
    assert page.status_code == 200
    html = page.text
    javascript = client.get("/static/learn.js").text
    app_javascript = client.get("/static/app.js").text

    assert "Your first web project" in html
    assert "A small task planner" in html
    assert "Cryptographic hash explorer" in html
    assert 'data-stack="Rust crypto project"' in html
    assert "Game-maker starter catalogue" in html
    assert "no game assets are being distributed" in html
    assert "new URLSearchParams()" in javascript
    assert "applyStarterFromQuery" in app_javascript
    assert 'href="/static/learn.css"' in html


def test_workspace_exposes_learn_and_build_navigation():
    client = TestClient(app)
    html = client.get("/").text
    assert 'href="/static/learn.html"' in html
    assert "New to coding? Start with a guided project" in html


def test_problem_to_project_studio_serves_non_developer_workflows():
    client = TestClient(app)
    html = client.get("/static/learn.html").text
    javascript = client.get("/static/learn.js").text

    assert 'id="problem-builder"' in html
    assert 'id="problem-audience"' in html
    assert 'id="problem-description"' in html
    assert 'id="problem-output"' in html
    assert 'data-example="inventory"' in html
    assert 'data-example="teaching"' in html
    assert 'data-example="creator"' in html
    assert 'data-example="volunteers"' in html
    assert 'data-example="farm"' in html
    assert 'data-example="study"' in html
    assert "problemExamples" in javascript
    assert "localStorage" in javascript
    assert "new URLSearchParams()" in javascript
    assert "problem-studio" in html
    assert "not cloud-synced" in javascript


def test_problem_studio_routes_only_to_registered_project_stacks():
    client = TestClient(app)
    javascript = client.get("/static/learn.js").text
    assert 'stack = "Vanilla HTML, CSS and JavaScript"' in javascript
    assert 'stack = "Python CLI tool"' in javascript
    assert 'window.location.href = "/?" + params.toString()' in javascript
