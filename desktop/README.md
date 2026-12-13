# UNFOLD desktop application

UNFOLD is being delivered as a standalone desktop product. The native host is
Tauri 2.13.0 (Rust), with tauri-build 2.8.0. The Rust crate versions are pinned
to keep Tauri's runtime, macros, build code and Wry adapter on a compatible
release family. It starts the bundled Python/FastAPI engine on a loopback-only
HTTP origin and separately supervises the bundled Rust shared-core daemon
through local IPC.

## Desktop capabilities and current scope

- Native desktop host source for Windows, macOS and Linux.
- Local API binds only to 127.0.0.1 on the pinned desktop port 43829; a fresh HMAC challenge-response verifies that the expected sidecar owns the port before its webview is opened.
- The host allocates a per-user application-data directory for the Python engine and native snapshot database.
- The Python service is ready-checked over loopback before the webview opens.
- The Rust core daemon is ready-checked over versioned local IPC before the Python/UI setup completes.
- Closing the desktop application requests a bounded graceful shutdown of the daemon and terminates the Python sidecar.
- No cloud account is required for the local single-user desktop mode.
- Remote MCP/agent connections remain optional integrations.

## Build prerequisites

Install Rust stable, Node.js 22+, platform Tauri system dependencies, Python 3.12.x (the version pinned in `.python-version`),
and requirements.txt. Install Tauri CLI 2.13.0 and PyInstaller. Terminal frontend dependencies are pinned in both `package.json` and the committed root `package-lock.json`; clean builds use `npm ci` and do not resolve fresh transitive versions.

From the repository root:

    npm ci --no-audit --no-fund
    npm run test:terminal
    npm run build:terminal
    python -m pip install -r requirements.txt
    python -m pip install pyinstaller
    pyinstaller --clean --noconfirm desktop/pyinstaller/unfold-server.spec
    cargo build --manifest-path native/rust/Cargo.toml --release --bin unfold-core-daemon --bin unfold-sandbox-exec

From the repository root, stage the files with:

    # Linux / macOS
    mkdir -p desktop/src-tauri/resources/unfold-server desktop/src-tauri/resources/unfold-core
    cp dist/unfold-server desktop/src-tauri/resources/unfold-server/unfold-server
    cp native/rust/target/release/unfold-core-daemon desktop/src-tauri/resources/unfold-core/unfold-core-daemon
    cp native/rust/target/release/unfold-sandbox-exec desktop/src-tauri/resources/unfold-core/unfold-sandbox-exec
    chmod 755 desktop/src-tauri/resources/unfold-server/unfold-server desktop/src-tauri/resources/unfold-core/unfold-core-daemon desktop/src-tauri/resources/unfold-core/unfold-sandbox-exec

    # Windows PowerShell (after the same PyInstaller and Cargo build steps)
    New-Item -ItemType Directory -Force desktop/src-tauri/resources/unfold-server,desktop/src-tauri/resources/unfold-core
    Copy-Item dist/unfold-server.exe desktop/src-tauri/resources/unfold-server/unfold-server.exe
    Copy-Item native/rust/target/release/unfold-core-daemon.exe desktop/src-tauri/resources/unfold-core/unfold-core-daemon.exe
    Copy-Item native/rust/target/release/unfold-sandbox-exec.exe desktop/src-tauri/resources/unfold-core/unfold-sandbox-exec.exe

The native daemon and sandbox launcher must be built for the same OS and CPU
architecture as the Tauri host. Then run:

    cargo install tauri-cli --version "=2.13.0" --locked
    cd desktop/src-tauri
    cargo tauri build

The desktop release workflow automates platform-specific sidecar builds,
native packaging, unsigned artifact collection and integrity metadata. Before
packaging, each Ubuntu, Windows and macOS job also builds the core daemon,
control client, sandbox launcher and PTY smoke tool, then runs the real-host
sandbox write/read probe and terminal handshake. The Ubuntu job provisions the
default runner rootfs and delegated cgroup-v2 subtree; Windows verifies that
its process runs from the AppContainer profile-owned `Packages/.../AC`
workspace and that files are copied back; macOS exercises the Seatbelt policy.
These are host smoke tests, not adversarial security certification. Each
platform bundle receives `UNFOLD_DESKTOP_RELEASE.json` and `SHA256SUMS.txt`.
The release manifest records the Tauri version, source commit/ref, host
OS/architecture and each installer file's size and SHA-256 digest. The checksum
file covers the installer artifacts and the release manifest. These checksums
detect accidental or post-build modification; they do not authenticate the
publisher. Artifacts remain explicitly unsigned until platform signing keys,
notarization credentials and signed update metadata are configured.

For a local package build, generate metadata after `cargo tauri build`:

    python scripts/desktop_release_manifest.py --directory desktop/src-tauri/target/release/bundle

The generated Tauri build manifest and remote capability both include the
seven-command PTY/core-status allowlist, including `pty_attach` for
renderer-reload recovery. Installers are not declared released until the
platform artifacts have been installed and smoke-tested on clean target
machines.

## Security model

The desktop API is a local single-user service. It must bind only to loopback.
The app-data directory contains private local workspace/project data and must
inherit operating-system user permissions. The PTY manager rejects a symlinked
or non-directory app-data leaf before creating its private terminal workspace
root; both the terminal root and workspace leaf are also checked with
`symlink_metadata` and kept owner-only on Unix. The native host owns the backend
process and terminates it on application exit. Remote MCP is not required.

The shared native execution core has PTY, shell, snapshot and sandbox implementations under [`../native/rust/`](../native/rust/README.md). The desktop host bundles the matching `unfold-core-daemon` and `unfold-sandbox-exec` binaries, creates a per-launch local IPC endpoint, verifies a matching version-1 Ping response, and sends acknowledged Shutdown before terminating the daemon. Unix socket files and the runtime directory are owner-only; Windows uses a unique per-launch named pipe that rejects remote clients. Native Windows sandbox children inherit only their explicitly allowlisted standard handles through `PROC_THREAD_ATTRIBUTE_HANDLE_LIST`; arbitrary daemon handles are not inherited.

The desktop now exposes a managed xterm.js native PTY terminal at [`/static/terminal.html`](../static/terminal.html), linked from the main workspace. Tauri commands open, reattach to, send input to, resize and close sessions. Webview reload preserves a locally serialized terminal screen and reattaches to the still-running PTY by its random per-session identifier. A bounded 2 MiB output replay buffer fills any recent output gap; when older output has been evicted the UI displays an explicit gap notice. Closing or restarting the desktop intentionally terminates the PTY and leaves the saved transcript available. Output is delivered over a per-session typed Tauri Channel with an acknowledgement window capped at 32 unacknowledged events, a separate 32-entry acknowledgement queue and a 32 MiB cumulative PTY output budget. The native daemon also uses a 64-frame socket-writer queue and a 64-chunk PTY reader queue, while each desktop PTY session has a separate 64-command input/resize/close queue; overloaded input/resize calls return a busy error instead of accumulating indefinitely. The renderer cannot select an executable or a host filesystem path: the native host selects the platform shell and a managed per-user workspace, and the daemon launches it through `unfold-sandbox-exec`. Linux workspace ownership is aligned to the configured sandbox UID/GID when the desktop is launched as root.

The remote Tauri capability matches only `http://127.0.0.1:43829/static/terminal.html` in the `main` window; the workspace and Engineering Lab pages do not receive PTY IPC access. It exposes only the PTY lifecycle and core IPC status commands; a build-time app manifest restricts the registered custom-command allowlist to those same seven commands. The backend does not receive the launch token in its readiness probe: the host sends a fresh 256-bit challenge, verifies a returned HMAC-SHA256 proof with its launch secret, and only then opens the webview. The backend sidecar is monitored and the desktop exits if it dies, preventing a replacement process from silently inheriting the trusted origin. This narrows the IPC origin and command surface, but a compromised script already running in the trusted main webview can still invoke its permitted commands.

The renderer now uses the MIT-licensed xterm.js VT emulator with its Fit and Serialize addons. It supports ANSI colour, cursor addressing, alternate-screen buffers, Unicode input and full-screen terminal applications supported by the emulator. The host PTY advertises `xterm-256color` and true-colour capabilities. This is terminal emulation compatibility, not a claim that every TTY feature or every application's terminal quirks have been certified. The visible console also does not route Build & Verify jobs through the daemon. A successful Ping proves only that the daemon is responding over IPC; it does not prove that the current host can execute a sandboxed job. Linux PTY execution still requires cgroup-v2 delegation and a provisioned `default` rootfs profile containing the requested shell. In the last completed host run (commit `544a726`), macOS Seatbelt sandbox plus PTY smoke passed; Windows AppContainer sandbox write/read/copy-back passed, but its ConPTY handshake timed out before the final marker. The current branch re-runs Windows PTY after correcting the cmd.exe input comparison. These smoke tests are not adversarial security certification. The UI must not fall back to unsandboxed host execution. Auto-updates, code signing, notarization, clean-machine install/upgrade/uninstall tests and signed update metadata remain separate release gates.


## Phase 6 local API security

The native host now creates a cryptographically random 256-bit credential for
each launch. It passes the value to the local engine through the child-process
environment and injects it into the webview as a non-writable property. The
first-party API clients send it using X-UNFOLD-Local-Token. Desktop API
requests are rejected unless the credential, exact loopback Host and optional
Origin checks pass. The read-only `/api/ready` route is a generic health probe.
Before opening the webview, the native host instead calls
`/api/desktop/handshake` with a fresh 256-bit challenge and verifies the
HMAC-SHA256 proof using its in-memory launch secret. The challenge endpoint
checks the configured Host and optional Origin and never returns the launch
secret itself.

This credential is ephemeral and is not an OS keychain replacement. It is kept inside a native fetch-wrapper closure and is not exposed as a window property. A compromised same-origin script could still invoke authenticated requests through that wrapper. Persistent credential storage,
database encryption and native IPC hardening remain future release gates.


## Shared-core integration status

The Tauri host now owns the daemon process lifecycle. The daemon database and log
are stored under the per-user application-data directory. Both child processes
start with cleared environments. The daemon receives only its database path,
sandbox-launcher path, logging level, per-launch IPC endpoint and allowlisted
cgroup/rootfs/UID/GID configuration (plus `SystemRoot` on Windows). The Python
service receives only desktop mode, the loopback port, a generated local API
token, its SQLite path and the explicit model-provider settings allowlist
(`LLM_PROVIDER`, Hugging Face model/token settings and local Qwen endpoint
settings). Database URLs, Supabase service credentials, GitHub/cloud
credentials and unrelated developer variables are not inherited. On Unix, the
host creates a fresh private runtime directory and a mode-0600 socket; on
Windows, it uses a per-launch named pipe that rejects remote clients. Startup
fails if the daemon or adjacent sandbox launcher is missing, if the daemon
exits during startup, or if the versioned Ping handshake does not return the
matching nonce.
On normal application exit, the host requests Shutdown and allows up to
12 seconds for the daemon to finish its bounded cleanup before force-terminating
it. The daemon rejects new work after shutdown begins, cancels registered
SandboxExecute and ShellExecute processes, notifies PTY handlers to terminate
and reap their child process, and joins active IPC connection handlers for a
bounded period. The daemon removes the Unix socket only after that handler
drain.

The native endpoint is local IPC, not a network API or a cross-user security
boundary. A process running as the same OS user may be able to access that
user's local IPC resources. Do not put long-lived secrets in IPC payloads.
The shutdown deadline is a process-cleanup bound, not a guarantee that an
uncooperative or kernel-stuck child can be safely reaped before the host timeout.

The remaining terminal milestone is real-host sandbox certification and
compatibility testing of full-screen applications across the supported shells.
The implementation now has VT emulation, bounded output, session replay and
webview-reload reattachment. The IPC status command remains diagnostic only;
this does not certify arbitrary project code as safe on a desktop host.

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
