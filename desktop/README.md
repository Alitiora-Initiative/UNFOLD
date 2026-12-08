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

Install Rust stable, platform Tauri system dependencies, Python 3.12.x (the version pinned in `.python-version`),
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

The shared native execution core now has PTY, shell, snapshot and sandbox implementations under [`../../native/rust/`](../native/rust/README.md). However, the Tauri host does not yet bundle, start, authenticate and shut down that daemon as part of the desktop application. Therefore, those core capabilities must not be described as a working desktop terminal until the host bridge and clean-machine tests are complete. Auto-updates, code signing and notarization are also separate release gates.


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


## Shared-core integration gate

The Tauri application currently packages the Python/FastAPI engine as its local sidecar. The Rust daemon is a separate native subsystem at this stage. Before enabling it in desktop builds, the host must provision its per-user socket or named-pipe path, start the matching daemon, authenticate local IPC, coordinate graceful shutdown, handle stale processes, and verify per-platform sandbox behavior. The UI must report an unavailable capability rather than silently execute a project without the sandbox.

The hosted MCP HTTP gateway is deliberately disabled when
UNFOLD_DESKTOP_MODE is active. The desktop's future local agent integration
will use a separately authenticated local bridge; it must not expose the hosted
remote-agent transport on the loopback desktop service.


## Learn & Build entry point

The browser workspace includes a guided starter catalogue at
[`/static/learn.html`](../static/learn.html). It opens supported briefs in
Code Studio; it does not bypass the configured model, project ownership,
Build & Verify worker, or download controls. The same route is available
when the browser UI is hosted locally by the desktop sidecar.

The desktop installer remains a development artifact until the release gates
above pass. A Learn & Build page being present does not mean a signed desktop
installer is available.
