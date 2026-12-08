# UNFOLD standalone desktop product architecture

## Product definition

UNFOLD is a downloadable, locally installed software environment. It is not a
chatbot and must not be architected as a chat interface with tools attached.
The primary product is a modular engineering workspace with its own project
system, local runtime, source editor/workspace, build and verification
orchestration, extension mechanics, agent bridges and eventually a controlled
Ubuntu-like terminal.

Supported distribution targets are Windows 10/11 x64, macOS (Apple Silicon and
Intel where build infrastructure permits), and Linux x64. Support claims must
match tested artifacts, not merely Rust cross-compilation.

## Product layers

1. Native desktop host: Tauri/Rust owns lifecycle, windowing, local service
   startup, filesystem grants, IPC boundaries and future updater.
2. Local UNFOLD engine: the existing Python domain/application engine runs as
   a bundled sidecar. It owns materialization, Code Studio, project/version
   persistence, capabilities, model routing and extension services.
3. Local data plane: SQLite is the default single-user store under the OS
   application-data directory. Cloud sync is opt-in and cannot silently move
   or overwrite local records.
4. Execution plane: builds and arbitrary project execution run only in
   disposable, resource-limited sandboxes. The API process never executes
   generated source. Local execution must use a separately hardened runner.
5. Agent bridge: MCP and future native connectors are optional adapters.
   Agents contribute to the software workspace; they are not the product shell
   and cannot bypass owner approval or security policy.
6. Terminal subsystem: future Ubuntu LTS container/VM with PTY sessions,
   quotas, filesystem isolation, audit and controlled networking. It is not
   equivalent to launching the host's unrestricted shell.
7. Distribution and updates: reproducible per-platform builds, SBOM,
   dependency/license/security scans, signed artifacts, staged updates,
   rollback and release notes.

## Desktop lifecycle

- The Tauri host locates the bundled Python/FastAPI service, Rust core daemon
  and sandbox launcher. The binaries must match the host OS and architecture.
- It reserves the fixed loopback origin `http://127.0.0.1:43829`, starts
  the Python service with the user's application-data directory and a per-launch
  local API credential, and verifies a fresh HMAC-SHA256 challenge-response at
  `/api/desktop/handshake` before creating the main webview. The launch
  credential is never sent in the readiness probe. The generic read-only
  `/api/ready` endpoint remains a health check, not an identity proof.
- The host separately creates a per-launch local IPC endpoint for the Rust
  daemon. Unix uses a private runtime directory and owner-only socket; Windows
  uses a unique local named pipe that rejects remote clients.
- Both local child processes start with cleared environments. The Python
  sidecar receives only the desktop mode, loopback port, generated local API
  token, per-user SQLite path and explicit model-provider configuration
  allowlist. The Rust daemon receives its database/launcher/IPC settings,
  logging level and allowlisted runner configuration (rootfs, cgroup, UID and
  GID). Database URLs, Supabase service credentials and unrelated GitHub/cloud
  credentials are not inherited. Windows also receives `SystemRoot` for
  runtime compatibility.
- The daemon stores immutable snapshots in its own SQLite database under the
  application-data directory. The host waits for a version-1 Ping with a
  matching random nonce before it considers daemon IPC ready.
- The external main webview receives a Tauri remote capability only
  for `http://127.0.0.1:43829/static/terminal.html`. The workspace and
  Engineering Lab routes do not match this capability. Its permission file
  allows the six PTY/core-status commands only; `build.rs` also registers
  only that custom command allowlist. The backend child is monitored and an unexpected exit
  closes the desktop process rather than leaving a trusted-origin takeover
  window.
- A Tauri diagnostic command reports IPC readiness only. It does not claim
  that the OS sandbox can run on the current machine or that a terminal UI is
  present.
- On normal exit, the host requests an acknowledged daemon shutdown and
  allows up to 12 seconds for bounded cleanup before terminating the daemon.
  The daemon closes its admission gate under the same lock used to register
  SandboxExecute/ShellExecute work, cancels registered process operations,
  notifies PTY handlers to terminate and reap children, and joins IPC handlers
  before removing the Unix socket.
- The Python service is also terminated on desktop exit. The desktop UI uses
  the same-origin local API; neither local service is exposed as a public
  network listener.
- Hosted inference, sign-in, cloud persistence and remote agent links remain
  optional; local workspace operations should work without them wherever the
  feature does not require a remote model/provider.

The desktop now exposes a managed native PTY console through a typed
Tauri-to-daemon bridge and a least-privilege remote capability for the fixed
loopback origin. The first UI supports ordinary shell input/output,
resize, interrupt and close; it is not a full VT/xterm emulator and does not
support colour/cursor control, alternate screens or full-screen terminal
applications. Output delivery is windowed to 32 unacknowledged Tauri events
per session, backed by its own 32-entry acknowledgement queue. The daemon
uses a bounded 64-frame socket-writer queue and a bounded 64-chunk PTY-reader
queue; the desktop session manager uses a separate bounded 64-command
input/resize/close queue. Saturated input and resize requests return a busy
error. The daemon keeps accepting input while
socket output is congested. Stress testing under slow-renderer and disconnect
conditions remains required. Desktop Build & Verify jobs are still not routed
through the daemon; the existing web worker remains Docker-first. Linux PTY
execution still requires dedicated cgroup-v2 delegation and a provisioned
default runner rootfs containing the requested shell. macOS and Windows
require real-host sandbox tests.

## Installer and release gates

- Windows: signed MSI or NSIS installer; test install, upgrade, uninstall,
  app-data retention and Defender/SmartScreen reputation.
- macOS: signed and notarized DMG/PKG; test Gatekeeper and supported CPUs.
- Linux: signed package metadata and AppImage or deb; test clean install,
  desktop entry, permissions and removal.
- Every artifact needs SHA-256 checksums, SBOM, source revision, provenance,
  license inventory, dependency scan and smoke-test report.
- Update manifests must be signed; rollback must be possible.
- No release may claim signing, notarization, auto-update or terminal isolation
  until the implementation and external credentials are verified.

## Current implementation boundary

The Tauri host now supervises both the packaged Python service and the Rust
core daemon, including local IPC health verification and bounded shutdown.
The desktop has an early native PTY console but still lacks a full VT
terminal emulator and a desktop Build & Verify bridge to the daemon. Native
packaging and clean-machine install/upgrade/uninstall testing remain release
gates. Cross-platform compilation
does not prove sandbox behavior on actual Windows or macOS hosts; dedicated
Linux sandbox execution also needs a configured cgroup-v2 subtree and runner
rootfs provisioning. Green CI does not certify these host-level gates.


## Phase 6 — local API trust boundary

The desktop host generates a random 256-bit token per process launch and
passes it to the sidecar without using command-line arguments or URLs. The
webview receives it before first-party scripts run; browser API helpers attach
it to requests. The local API requires this token and exact loopback Host
validation, and rejects an Origin mismatch. The unauthenticated readiness
route exposes only service readiness metadata.

The credential is not exposed as a window property, but a compromised same-origin
script can still issue authenticated requests through the bridge. This does not
yet encrypt the SQLite database or protect against malware running as the same OS user. Those remain
explicit hardening requirements before public distribution.
