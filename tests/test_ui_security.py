import json
from pathlib import Path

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


def test_engineering_lab_catalogue_targets_systems_software():
    client = TestClient(app)
    page = client.get("/static/learn.html")
    assert page.status_code == 200
    html = page.text
    javascript = client.get("/static/learn.js").text
    app_javascript = client.get("/static/app.js").text

    assert "SYSTEMS ENGINEERING ENVIRONMENT" in html
    assert "Build software." in html
    assert "C17" in html
    assert "C++20" in html
    assert "Rust" in html
    assert "Go 1.27" in html
    assert ".NET 10" in html
    assert "TypeScript" in html
    assert "Solidity" in html
    assert "Ubuntu" in html
    assert "Windows" in html and "macOS" in html and "Linux" in html
    assert 'data-stack="C (C17) native project"' in html
    assert 'data-stack="C++ (C++20) native project"' in html
    assert 'data-stack="Rust crypto project"' in html
    assert "new URLSearchParams()" in javascript
    assert "applyStarterFromQuery" in app_javascript
    assert 'href="/static/learn.css"' in html
    assert 'id="problem-builder"' not in html


def test_workspace_exposes_engineering_lab_navigation():
    client = TestClient(app)
    html = client.get("/").text
    assert 'href="/static/learn.html"' in html
    assert "Build systems software across language toolchains" in html


def test_native_terminal_is_wired_to_tauri_pty_channels_and_not_browser_process_access():
    root = Path(__file__).resolve().parents[1]
    client = TestClient(app)
    page = client.get("/static/terminal.html")
    javascript = client.get("/static/terminal.js").text
    workspace = client.get("/").text
    native_bridge = (root / "desktop/src-tauri/src/pty_bridge.rs").read_text()
    replay_buffer = (root / "desktop/src-tauri/src/pty_replay.rs").read_text()

    assert page.status_code == 200
    assert 'href="/static/terminal.html"' in workspace
    assert "window.__TAURI__" in javascript
    assert "new core.Channel()" in javascript
    assert 'invoke("pty_open"' in javascript
    assert 'invoke("pty_attach"' in javascript
    assert 'invoke("pty_input"' in javascript
    assert 'invoke("pty_resize"' in javascript
    assert 'invoke("pty_close"' in javascript
    assert 'invoke("pty_ack_output"' in javascript
    assert "loadTerminalRecovery" in javascript
    assert "persistTerminalRecovery" in javascript
    assert "serializeAddon.serialize" in javascript
    assert "afterSequence: lastOutputSequence" in javascript
    assert "pagehide" in javascript
    assert "event.sequence" in javascript
    assert "onEvent: streamChannel" in javascript
    assert "cannot open a shell in a normal browser" in javascript
    assert "window.__TAURI_INTERNALS__" not in javascript
    assert "WebSocket" not in javascript
    assert "MAX_PENDING_OUTPUT_EVENTS" in native_bridge
    assert "output_window_available" in native_bridge
    assert "broadcast::channel" in native_bridge
    assert "snapshot_after" in native_bridge
    assert "MAX_REPLAY_BYTES" in replay_buffer
    assert 'id="terminal-emulator"' in page.text
    assert 'id="terminal-start"' in page.text
    assert 'id="terminal-input"' not in page.text

def test_tauri_terminal_remote_capability_is_pinned_and_least_privileged():
    root = Path(__file__).resolve().parents[1]
    capability = json.loads(
        (root / "desktop/src-tauri/capabilities/desktop-local-terminal.json").read_text()
    )
    tauri_config = json.loads(
        (root / "desktop/src-tauri/tauri.conf.json").read_text()
    )
    permission_text = (root / "desktop/src-tauri/permissions/terminal.toml").read_text()
    build_manifest = (root / "desktop/src-tauri/build.rs").read_text()
    desktop_host = (root / "desktop/src-tauri/src/main.rs").read_text()

    assert capability["identifier"] == "desktop-local-terminal"
    assert capability["windows"] == ["main"]
    assert capability["local"] is False
    assert capability["remote"]["urls"] == ["http://127.0.0.1:43829/static/terminal.html"]
    assert capability["permissions"] == ["core:default", "terminal"]
    assert "shell:allow-open" not in permission_text
    assert "http://*:*/" not in permission_text
    for command in [
        "core_engine_status",
        "pty_open",
        "pty_attach",
        "pty_input",
        "pty_resize",
        "pty_close",
        "pty_ack_output",
    ]:
        assert f'"{command}"' in permission_text
        assert f'"{command}"' in build_manifest
    assert tauri_config["app"]["security"]["capabilities"] == [
        "desktop-local-terminal"
    ]
    assert "const DESKTOP_BACKEND_PORT: u16 = 43829;" in desktop_host
    assert "service_ready(&address, &local_token)" in desktop_host
    assert "mac.verify_slice(&proof).is_ok()" in desktop_host
    assert "monitor_backend(app.handle().clone(), stop_monitor)" in desktop_host
    desktop_server = (root / "scripts/desktop_server.py").read_text()
    assert 'uvicorn.run(app, host="127.0.0.1", port=port' in desktop_server


def test_native_terminal_has_no_generic_remote_ipc_capability():
    root = Path(__file__).resolve().parents[1]
    capability = json.loads(
        (root / "desktop/src-tauri/capabilities/desktop-local-terminal.json").read_text()
    )
    urls = capability["remote"]["urls"]
    assert len(urls) == 1
    assert "*" not in urls[0]
    assert "localhost" not in urls[0]
    assert urls[0] == "http://127.0.0.1:43829/static/terminal.html"

