# UNFOLD desktop application

UNFOLD is being delivered as a standalone desktop product. The native host is
Tauri 2 (Rust); it starts the existing Python/FastAPI engine as a bundled local
sidecar and opens the product UI from a loopback-only HTTP origin.

## Current Phase 5 scope

- Native desktop host source for Windows, macOS and Linux.
- Local API binds only to 127.0.0.1 on an ephemeral port.
- The desktop host allocates a per-user application-data directory for SQLite.
- The host waits for the backend before opening the product window.
- Closing the desktop application terminates its child backend process.
- No cloud account is required for the local single-user desktop mode.
- Remote MCP/agent connections remain optional integrations.

## Build prerequisites

Install Rust stable, platform Tauri system dependencies, Python 3.11.18,
and requirements.txt. Install Tauri CLI 2 and PyInstaller.

From the repository root:

    python -m pip install -r requirements.txt
    python -m pip install pyinstaller
    pyinstaller --clean --noconfirm desktop/pyinstaller/unfold-server.spec

Stage the generated dist/unfold-server executable in
desktop/src-tauri/resources/unfold-server/ (use unfold-server.exe on Windows),
then run:

    cargo install tauri-cli --version "^2"
    cargo tauri build --manifest-path desktop/src-tauri/Cargo.toml

The desktop release workflow automates platform-specific sidecar builds,
native packaging and artifact collection. Installers are not declared
available until that workflow has produced and smoke-tested artifacts.

## Security model

The desktop API is a local single-user service. It must bind only to loopback.
The app-data directory contains private local workspace/project data and must
inherit operating-system user permissions. The native host owns the backend
process and terminates it on application exit. Remote MCP is not required.

The first desktop build does not yet provide a PTY terminal, sandboxed arbitrary
project execution, auto-updates, code signing or notarization. These are
separate release gates, not assumed capabilities.
