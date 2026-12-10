# UNFOLD native core and systems components

UNFOLD's native layer provides headless operating-system services used by the desktop direction and the optional Build & Verify execution backend. It complements the FastAPI application; it does not replace the application API, database ownership checks, or the default Docker worker.

## Shared Rust execution core

The main shared runtime is in [rust/](rust/README.md). It contains:

- `unfold-core-daemon`: owner-local IPC service for execution, PTY sessions, shell operations and snapshots
- `unfold-corectl`: headless client for daemon health, commands, snapshots and execution requests
- `unfold-sandbox-exec`: restricted child launcher used by interactive terminal sessions
- A versioned, bounded MessagePack IPC protocol with a 15-byte header, CRC-32/IEEE validation and permission-restricted local transports
- PTY management, bounded output, cancellation, process-tree termination and a typed process-table query pipeline
- Content-addressed snapshot storage, SHA-256 blob verification, Merkle-root checks and staged restore
- Platform sandbox implementations: Linux namespaces/seccomp/cgroup v2, macOS Seatbelt and Windows AppContainer/Job Object controls

The shell is intentionally not marketed as a complete Bash/Zsh compatibility layer. Structured process-table pipelines are implemented; other commands use the configured sandboxed native command path. The desktop Tauri host now bundles the shared daemon and sandbox launcher and exposes the xterm.js native PTY terminal with webview-reload recovery. In the last completed host matrix (commit `544a726`), Linux and macOS sandbox/PTY smoke passed; Windows sandbox write/read/copy-back passed but its PTY handshake timed out. The latest branch retry is running. Desktop installers, signing/notarization and clean-machine upgrade/uninstall are still release gates.

## Native Batch 1 algorithms

| Language | Source | Responsibility |
|---|---|---|
| Rust | `rust/src/` | Shared execution daemon, IPC, PTY, snapshots, sandbox orchestration and a separately configured authenticated gateway |
| C++20 | `cpp/gguf_mmap_loader.cpp` | Read-only POSIX mmap GGUF v3 metadata and tensor-descriptor validation |
| C11 | `c/sandbox_seccomp_runner.c` | Linux namespace setup, inherited-FD closure, privilege drop, rlimits and seccomp restrictions for a dedicated runner |
| Zig 0.13 | `zig/path_secret_scanner.zig` | Root-relative path validation with `openat(O_NOFOLLOW)` and credential-pattern scanning |
| x86-64 assembly | `x86_64/avx2_cosine_sim.s` | AVX2/FMA cosine-similarity kernel with scalar tail handling |

The C launcher is a separate Linux helper; it is not a substitute for the shared Rust daemon's platform runner. The GGUF parser and cosine kernel are tested components, not proof that the production model-loading or embedding path calls them today. The gateway has its own deployment and key-management requirements.

## Build and verify

On a supported development host with the toolchains installed:

```sh
make c
make cpp
make asm
cargo test --manifest-path rust/Cargo.toml --all-targets
cargo build --manifest-path rust/Cargo.toml --release --bins
zig test zig/path_secret_scanner.zig
zig build-exe -O ReleaseSafe zig/path_secret_scanner.zig
```

Run the AVX2 executable only on x86-64 hardware with AVX2 and FMA support. The native Batch 1 GitHub Actions workflow verifies Linux native algorithms and Rust tests, and compiles shared Rust targets on Windows and macOS. A compile check is not a real-host sandbox smoke test.

## Build & Verify integration status

The existing Docker runner remains the default. The Python worker also supports an explicit `UNFOLD_BUILD_EXECUTION_BACKEND=core-daemon` path. Enabling it requires a dedicated Linux execution host, matching daemon and worker versions, cgroup v2 delegation, and a provisioned root filesystem for each registered runner profile. Use `scripts/provision_core_rootfs.sh` to prepare the runner rootfs directories, then configure the service and worker as described in [the Rust core guide](rust/README.md).

The core-daemon path must fail closed when the daemon, cgroup or registered rootfs is missing. Do not switch production jobs to it merely because the binaries compile. First run real sandbox escape, cancellation, resource-limit and cross-tenant tests on the target host. Keep Docker as the operational fallback until that evidence exists.

## Release truth

- Source and cross-platform compile checks exist. Real-host tests are wired, but a successful compile or a TTY smoke test is not full sandbox certification.
- Linux namespace and cgroup behavior requires a privileged, deliberately provisioned runner host. Private tmpfs mounts keep filesystem options (size/mode) in the mount data string and enforce nosuid/nodev/noexec through mount flags; unsupported VFS tokens in tmpfs data cause EINVAL.
- Linux and macOS sandbox/PTY host smoke passed in the last completed matrix (commit `544a726`). Windows AppContainer command execution and workspace copy-back passed, but Windows PTY input/output did not complete its smoke handshake and is being re-tested. These are functional smoke tests, not adversarial certification. The current macOS adapter does not enforce a per-job memory or process-count ceiling; the Windows adapter uses `CreateProcessW` with `PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES` and a package SID rather than applying `DISABLE_MAX_PRIVILEGE` to a separate restricted token.
- The desktop host now bundles and manages the shared core daemon and sandbox launcher, with a Tauri xterm.js terminal and webview-reload recovery. The installer is not yet a verified release.
- The Rust gateway uses configured static key material; automated JWKS discovery and key rotation are not part of this batch.

See [the project README](../README.md), [Learn & Build](../static/learn.html), [Build Worker](../docs/BUILD_WORKER.md), [Security Audit](../docs/SECURITY_AUDIT.md), [Terminal Architecture](../docs/TERMINAL_ARCHITECTURE.md) and [Roadmap](../docs/ROADMAP.md) before operating this layer.
