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

- Native host locates its packaged local service executable.
- It allocates an ephemeral loopback port and starts one child process with a
  minimal environment and the user's private application-data directory.
- The service binds only to 127.0.0.1. The host waits for readiness before
  creating the main webview.
- The child process is terminated when the desktop host exits.
- The desktop UI talks to the same-origin local API. No public listener exists.
- Hosted inference, sign-in, cloud persistence and remote agent links remain
  optional; local workspace operations should work without them wherever the
  feature does not require a remote model/provider.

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

Phase 5 introduces the Tauri host, packaged Python service entrypoint and
PyInstaller specification. This is a desktop foundation, not a completed
installer release. Native packaging, sidecar resource resolution, process
shutdown, local data-path integration and clean-machine smoke tests remain
acceptance gates. Green web/backend CI does not prove these desktop gates.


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

## Phase 7 — crypto and smart-contract development

The trusted Build & Verify profile registry includes Rust 1.100.1, TypeScript
7.0.2 on Node.js 26 LTS, and Solidity 0.8.39 with Foundry 1.10.1. These run as
isolated worker containers, not as arbitrary commands in the desktop process.
Their initial dependency policies are intentionally offline and restrictive.

This gives UNFOLD an initial compiler/test foundation for systems code,
TypeScript web3 clients and EVM contracts. It does not certify cryptographic
algorithms, audit contracts, create wallets, hold keys, sign transactions,
connect to public RPC endpoints or deploy contracts. See
docs/PHASE_7_CRYPTO_TOOLCHAINS.md.

The native desktop still needs OS keychain integration, SQLite encryption,
signed/notarized platform installers, clean-machine install tests and an
authenticated interactive Ubuntu terminal before production distribution.

