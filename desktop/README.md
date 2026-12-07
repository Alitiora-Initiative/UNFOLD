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
    cd desktop/src-tauri
    cargo tauri build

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


## Phase 6 local API security

The native host now creates a cryptographically random 256-bit credential for
each launch. It passes the value to the local engine through the child-process
environment and injects it into the webview as a non-writable property. The
first-party API clients send it using X-UNFOLD-Local-Token. Desktop API
requests are rejected unless the credential, exact loopback Host and optional
Origin checks pass. Only the read-only /api/ready probe is exempt so the native
host can wait for startup.

This credential is ephemeral and is not an OS keychain replacement. It is kept inside a native fetch-wrapper closure and is not exposed as a window property. A compromised same-origin script could still invoke authenticated requests through that wrapper. Persistent credential storage,
database encryption and native IPC hardening remain future release gates.


The hosted MCP HTTP gateway is deliberately disabled when
UNFOLD_DESKTOP_MODE is active. The desktop's future local agent integration
will use a separately authenticated local bridge; it must not expose the hosted
remote-agent transport on the loopback desktop service.

## UNFL Terminal

The desktop host registers the `unfl_terminal_start`,
`unfl_terminal_input`, `unfl_terminal_resize` and `unfl_terminal_stop`
commands. They connect the terminal UI to a native PTY whose child process is
a Docker container named from a generated session identifier. Before starting
a session, build and smoke-test the trusted image:

```bash
bash scripts/build_unfl_terminal_image.sh
```

Docker Engine/Desktop must already be installed and accessible to the desktop
user. Sessions use a persistent `unfl-terminal-workspace` volume and run
without network access, as non-root, with a read-only root, dropped Linux
capabilities, no-new-privileges and bounded CPU/memory/PIDs/output. The UI
currently loads pinned xterm.js and font assets from their configured external
origins; the Tauri CSP restricts those sources, but bundling them locally is
still a release-hardening task.

See [UNFL Terminal requirements and limits](../docs/UNFL_TERMINAL.md).

