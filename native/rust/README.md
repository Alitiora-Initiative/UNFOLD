# UNFOLD shared core engine

This Rust crate is the shared headless execution core for the UNFOLD desktop terminal runtime and the remote Build & Verify worker. It contains one protocol implementation and one sandbox interface rather than a separate execution path for interactive shell and background jobs.

## Build

From this directory:

```sh
cargo test --all-targets
cargo build --release --bins
```

The binaries are:

- `unfold-core-daemon`: local IPC control bus, snapshot database, shell VM and PTY session manager.
- `unfold-sandbox-exec`: restricted child-process launcher used by PTY sessions.
- `gateway-auth-limiter`: the separately configured FastAPI reverse-proxy gateway from Batch 1.

## Cross-platform engine

- Linux/macOS PTY allocation and terminal sizing use the platform implementation selected by `portable-pty`; on Windows it selects ConPTY.
- Linux sandbox execution is fail-closed and requires cgroup v2 delegation plus `UNFOLD_SANDBOX_ROOTFS`. The rootfs must be a dedicated image directory containing real `/workspace`, `/tmp`, and `/.oldroot` mountpoints and the requested executable/toolchain. At job start, the daemon bind-mounts that root read-only, mounts only the job workspace read-write, mounts a private 128 MiB tmpfs at `/tmp`, pivots away from the host root, applies CPU/address-space/file-size/open-file limits, drops to the configured UID/GID, then installs the network-denying seccomp filter. Configure `UNFOLD_CGROUP_ROOT` to a delegated v2 cgroup subtree and optionally set `UNFOLD_SANDBOX_UID` and `UNFOLD_SANDBOX_GID`. A missing rootfs or cgroup delegation is a hard error, not a host-execution fallback.
- macOS uses a deny-by-default Seatbelt profile through `sandbox-exec`, with writes limited to the job workspace and private temp directory, network denied, and POSIX resource limits. Systems without `sandbox-exec` fail closed.
- Windows uses an AppContainer with no network capabilities, a temporary restricted token, a workspace DACL ACE that is revoked after the job, and a Job Object enforcing memory, active-process and CPU-time limits. The host service account must be allowed to create AppContainer profiles and Job Objects.

The sandbox does not silently switch to an unsandboxed subprocess when a platform feature is unavailable. Linux and macOS filesystem isolation and Windows AppContainer ACL setup are separate OS implementations; a passing Linux compile does not certify execution on a Windows or macOS host.

## Shared IPC

See `../protocol/BINARY_FRAME.md` for the 15-byte big-endian frame header, CRC-32, message registry and socket/pipe endpoints. The Rust library exposes typed MessagePack encode/decode helpers and bounded async frame readers/writers.

## Snapshots

The SQLite database runs in WAL mode with FULL synchronous durability and foreign keys enabled. Each file is stored once by SHA-256. Snapshot leaves commit to normalized relative path, mode, size and blob hash; parent IDs form an append-only history. Restore re-verifies every blob and the Merkle root, materializes a staging tree, then swaps it into place. Symlinks and special files are rejected.

## Shell and PTY

The shell parser creates a bounded token stream and supports typed process-table operations such as `ps | where cpu > 10 | sort rss`, `select` and `to-json`. Other commands are invoked through the platform shell fallback or a resolved absolute binary, but still go through the same sandbox runner. Structured table generation is a daemon-side read-only process query; it is not a command execution escape hatch.

PTY sessions are always launched through `unfold-sandbox-exec`. The daemon streams input/output and resizes the native terminal through the shared IPC session types.
