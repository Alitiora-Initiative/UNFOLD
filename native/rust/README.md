# UNFOLD shared core engine

This Rust crate is the shared headless execution core for UNFOLD's native execution architecture. One framed IPC protocol connects the daemon, terminal client, snapshots and job execution. The Python worker has an opt-in `core-daemon` transport; Docker remains the default backend until a dedicated host has passed operational sandbox tests. The Tauri desktop host bundles the matching daemon and sandbox launcher, starts the daemon on a per-launch local IPC endpoint, verifies a protocol Ping, and requests acknowledged shutdown on application exit. It exposes PTY open/input/resize/close commands to a managed desktop console through per-session typed Tauri Channels. The renderer is xterm.js 6 with Fit and Serialize addons: it supports ANSI colour, cursor control, alternate screens, Unicode and full-screen programs supported by the emulator. Webview reload recovery reattaches to a live PTY using sequenced replay; restarting the desktop terminates the PTY and preserves only the local transcript. This is VT emulation, not a guarantee of compatibility with every TTY application or a real-host sandbox certification. For the overall component map, see [the native core guide](../README.md).

## Build

From this directory:

```sh
cargo test --all-targets
cargo build --release --bins
```

The binaries are:

- `unfold-core-daemon`: local IPC control bus, snapshot database, shell VM and PTY session manager.
- `unfold-corectl`: headless local client for ping, snapshots, shell commands and sandboxed process execution.
- `unfold-sandbox-exec`: restricted child-process launcher used by PTY sessions.
- `gateway-auth-limiter`: separately configured FastAPI reverse-proxy gateway from Batch 1.

## Cross-platform engine

- Linux/macOS PTY allocation and terminal sizing use the platform implementation selected by `portable-pty`; Windows uses ConPTY.
- Linux sandbox execution is fail-closed and requires cgroup v2 delegation plus a registered rootfs. Build & Verify jobs select the rootfs for their registered runner profile; interactive shell commands and PTY sessions use the `default` rootfs profile. The rootfs must be a dedicated runner-image directory containing real `/workspace`, `/tmp`, `/build-tmp`, `/sandbox-tmp`, `/.oldroot`, and `/dev` mountpoints plus the requested executable/toolchain. At job start, the daemon bind-mounts that root read-only, mounts only the job workspace read-write, mounts private tmpfs filesystems for temporary and compiler output, binds required null/zero/random devices, pivots away from the host root, applies CPU/address-space/file-size/open-file limits, drops to the configured UID/GID, then installs a network-denying seccomp filter. Configure the absolute `UNFOLD_CGROUP_ROOT` path to the delegated v2 cgroup subtree (the daemon reads this variable, defaulting to `/sys/fs/cgroup/unfold-core`) and set `UNFOLD_SANDBOX_ROOTFS_DEFAULT`, `UNFOLD_SANDBOX_ROOTFS_NATIVE`, `UNFOLD_SANDBOX_ROOTFS_GO`, `UNFOLD_SANDBOX_ROOTFS_DOTNET`, `UNFOLD_SANDBOX_ROOTFS_RUST`, `UNFOLD_SANDBOX_ROOTFS_TYPESCRIPT` and `UNFOLD_SANDBOX_ROOTFS_SOLIDITY`. The script `scripts/provision_core_rootfs.sh` builds reviewed runner images and exports their filesystems to those directories. Optionally set `UNFOLD_SANDBOX_UID` and `UNFOLD_SANDBOX_GID`. A missing rootfs or cgroup delegation is a hard error, not a host-execution fallback.
- macOS writes its deny-by-default Seatbelt profile into the job's private `.unfold-tmp` directory (which the profile explicitly permits), with command writes limited to the workspace/private temp and network denied. The launcher applies Darwin CPU-time, file-size and open-file limits that the host accepts, plus daemon-enforced wall-clock timeout, output bounds and process-group cancellation. **A per-job memory ceiling and per-job process-count ceiling are not currently enforced on macOS**: lowering `RLIMIT_DATA` returns `EINVAL` when existing data-segment use exceeds the requested value, `RLIMIT_RSS` aliases `RLIMIT_AS`, and `RLIMIT_NPROC` is per-real-UID. The launcher therefore does not attempt the unsupported `RLIMIT_DATA` request. Do not describe macOS jobs as memory-quota isolated until a separate reliable mechanism is implemented and host-tested. Systems without `sandbox-exec` fail closed.
- Windows creates the child with `CreateProcessW` and `PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES`, with no declared network capabilities, a temporary Low-integrity label on the workspace and a Job Object enforcing memory, active-process and CPU-time limits. The launcher resolves the package's LocalAppData path with `GetAppContainerFolderPath`, stages the workspace under that profile-owned `AC` directory, then copies ordinary files back after the child exits. Transfer rejects reparse points and special files and is bounded to 50,000 files, 75,000 total file/directory entries, 64 directory levels and 1 GiB; copy-back stages the complete output and original tree and attempts rollback if applying the result fails. It does not add package-SID ACEs to the user's shared TEMP ancestry or use `DISABLE_MAX_PRIVILEGE` on a separate restricted token. This implementation still requires successful real-host smoke and hostile filesystem/network tests before certification. The host service account must be allowed to create AppContainer profiles and Job Objects.

On Windows, `CreateProcessW` uses `PROC_THREAD_ATTRIBUTE_HANDLE_LIST` so the AppContainer child inherits only explicitly selected standard-stream handles; unrelated inheritable daemon handles are not passed across the boundary. Captured builds receive a pipe-backed stdin/stdout/stderr set, while interactive sessions receive duplicated standard handles.

The sandbox does not silently switch to an unsandboxed subprocess when a platform feature is unavailable. A passing Linux compile does not certify execution on a Windows or macOS host; cross-platform CI jobs compile the platform implementations separately.

## Shared IPC

See [the binary frame contract](../protocol/BINARY_FRAME.md) for the 15-byte big-endian frame header, CRC-32, message registry and socket/pipe endpoints. The Rust library exposes typed MessagePack helpers and bounded async frame readers/writers. Message type 14 is the owner-local `Shutdown` request; the daemon flushes its acknowledgement before signalling its accept loop to exit. `SandboxExecute` and `ShellExecute` requests are registered under a shared execution lock and carry unique request IDs; a second connection can send `CancelExecution`, and shutdown sets the cancellation tokens before the platform runner terminates the process. `SandboxExecution` includes separate `timed_out` and `cancelled` booleans; all three platform runners preserve the cancellation result, and the new field defaults to `false` when older IPC result payloads are decoded. A worker deadline remains `timed_out` even though the daemon acknowledges the cancellation used to enforce that deadline. New execution requests are rejected after the shutdown barrier is set. A bounded connection-task drain prevents ordinary IPC and PTY handlers from being abandoned immediately. Unix sockets are owner-only; the Windows named pipe rejects remote clients.

## Snapshots

The SQLite database runs in WAL mode with FULL synchronous durability and foreign keys enabled. Each file is stored once by SHA-256. Snapshot leaves commit to normalized relative path, mode, size and blob hash; parent IDs form append-only history. Restore re-verifies every blob and the Merkle root, materializes a staging tree, then swaps it into place. Symlinks and special files are rejected.

## Shell and PTY

The shell parser creates a bounded token stream and supports typed process-table operations such as `ps | where cpu > 10 | sort rss`, `select` and `to-json`. Other commands are invoked through the platform shell fallback or a resolved absolute binary, but still go through the same sandbox runner. Structured table generation is a daemon-side read-only process query; it is not a command execution escape hatch.

PTY sessions are always launched through `unfold-sandbox-exec`. The daemon streams input/output and resizes the native terminal through the shared IPC session types. Each PTY handler subscribes to daemon shutdown, terminates and reaps its child, and is supervised by the daemon's connection-task set. Dropping a PTY session also kills/reaps its child as a final cleanup guard. The Tauri host exposes these sessions through a managed workspace and per-session typed Channels; output is acknowledged by the renderer with a maximum of 32 in-flight events through a separate 32-entry acknowledgement queue, while input/resize/close commands use a separate 64-command queue. The daemon PTY reader and socket writer each use bounded 64-item queues so slow output does not block the PTY input reader. The xterm.js renderer supports full-screen terminal interfaces within its VT feature set. Slow-renderer/disconnect stress testing, resize storms, replay-gap fault injection and application-specific compatibility testing remain required.

## Build & Verify worker integration

Docker remains the default Build & Verify backend. On a dedicated Linux execution host, after provisioning every rootfs and configuring the core daemon's cgroup delegation and rootfs paths, the worker can be switched explicitly with `UNFOLD_BUILD_EXECUTION_BACKEND=core-daemon` and `UNFOLD_CORE_SOCKET=/tmp/unfold.sock`. The worker keeps its PostgreSQL lease heartbeat and polls owner cancellation while the SandboxExecute request is active; cancellation is sent over a second Unix socket. The daemon and worker must run under the same dedicated service account because the socket is owner-only. A missing daemon or runner rootfs fails the job closed; no fallback to Docker or host execution is performed.

## Product integration boundary

The learner-facing entry point is [Learn & Build](../../static/learn.html). Its starter briefs use registered project types and the existing Build & Verify queue; they do not start a PTY or select an arbitrary runner image. The Tauri host supervises the daemon process and Python sidecar, exposes an IPC health command and provides an xterm.js VT terminal with webview-reload recovery. Desktop Build & Verify jobs are not yet bridged into the daemon; Docker remains the default execution backend.
