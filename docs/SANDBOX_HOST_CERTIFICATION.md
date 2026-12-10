# Native sandbox host certification

This document distinguishes three different kinds of evidence:

1. **Cross-platform compile:** the Rust and Tauri code compiles for the target OS.
2. **Real-host smoke test:** a real Linux, macOS or Windows machine starts the native daemon and executes a harmless command through that OS's sandbox implementation. Linux leaves the empty, prevalidated `/.oldroot` directory in the read-only runner image after detaching the old-root mount; removing it after `pivot_root` would require writing to the immutable rootfs.
3. **Security certification:** adversarial escape testing, resource-exhaustion testing, cross-user isolation, policy review and independent assessment. A smoke test is not certification.

## Automated real-host smoke test

The `UNFOLD native Batch 1` workflow now exercises:

- Ubuntu 24.04: provisions the default offline runner rootfs, configures a delegated cgroup-v2 subtree, starts the daemon, executes a write/read command inside the Linux namespace/seccomp/cgroup path and confirms the output and workspace artifact; it then opens an interactive PTY, claims the controlling terminal, checks terminal descriptors and exchanges a line of input/output.
- macOS 15: starts the daemon and runs the harmless sandbox probe and interactive PTY handshake through the Seatbelt and POSIX resource-limit path.
- Windows Server 2022: starts the daemon and runs the sandbox probe and ConPTY input/output handshake through the AppContainer package-SID launch and Job Object path. The process is created with `CreateProcessW` and `PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES`; the launcher resolves the AppContainer LocalAppData folder, stages the workspace beneath the profile-owned `AC` directory and copies the resulting ordinary files back after the child exits. Reparse points/special files are refused and transfer is bounded to 50,000 files, 75,000 total entries, 64 directory levels and 1 GiB. A temporary Low-integrity mandatory label is applied to the staged workspace and restored before cleanup. The launcher does not grant additional ACEs on the contributor's shared TEMP directory. `PROC_THREAD_ATTRIBUTE_HANDLE_LIST` limits inherited handles to the selected standard streams; unrelated daemon handles are excluded.

The jobs use GitHub-hosted OS virtual machines, not the contributor's personal desktop. The desktop packaging workflow repeats the same native sandbox/PTY smoke before collecting an installer, so a release artifact is not packaged from a host whose smoke probe failed. Their results are real-host smoke evidence for those runner images and that commit; they do not certify every supported host configuration or substitute for adversarial security testing.

## What the smoke test verifies

The helper `scripts/sandbox_host_smoke.py` builds no production deployment and performs no network request. It checks that:

- the daemon starts and answers a versioned local IPC ping;
- the host-selected sandbox launcher exists;
- the default registered runner profile accepts a bounded command;
- the command can write and read a marker inside the supplied workspace; Windows additionally proves that the process working directory is under the AppContainer's profile-owned `Packages/.../AC` path and that the marker is copied back to the caller's workspace;
- a native PTY probe verifies controlling-terminal setup, standard descriptors, `/dev/tty` and `/dev/ptmx` on Unix, and a two-way shell input/output handshake;
- the daemon shuts down cleanly after the test.

Linux tmpfs mount data must contain only tmpfs options such as `size` and `mode`; `nosuid`, `nodev` and `noexec` are enforced through the `mount(2)` flag argument. The host smoke suite verifies these mounts on a real Ubuntu kernel. Linux additionally requires a provisioned default rootfs with `/dev/tty` as a character device (major 5, minor 0), a `/dev/pts` mountpoint, a `pts/ptmx` symlink and cgroup v2 with `cpu`, `memory` and `pids` controllers delegated to the configured cgroup directory. The cgroup implementation verifies the delegated controllers and enables them in the empty UNFOLD subtree; it fails closed when the host cannot provide them.

## Reproduce on a Linux host

Use a dedicated test machine or disposable VM. The rootfs provisioning script must run as root and exports the reviewed runner image. To provision only the default profile:

```sh
sudo env UNFOLD_ROOTFS_DIR=/var/lib/unfold-core/rootfs bash scripts/provision_core_rootfs.sh default
```

Create an empty delegated cgroup directory and ensure the kernel exposes cgroup v2 with the required controllers. The rootfs provisioning script creates a real `/dev/tty` character device (major 5, minor 0), a private `/dev/pts` mountpoint and the `/dev/ptmx -> pts/ptmx` symlink. Set the runtime variables:

```sh
export UNFOLD_CGROUP_ROOT=/sys/fs/cgroup/unfold-core
export UNFOLD_SANDBOX_ROOTFS_DEFAULT=/var/lib/unfold-core/rootfs/default
export UNFOLD_SANDBOX_UID=65534
export UNFOLD_SANDBOX_GID=65534
```

Build and run:

```sh
cargo build --manifest-path native/rust/Cargo.toml \
  --bin unfold-core-daemon --bin unfold-corectl --bin unfold-sandbox-exec --bin unfold-pty-host-smoke
sudo -E python3 scripts/sandbox_host_smoke.py native/rust/target/debug
```

The runner process needs permission to create a cgroup beneath the delegated directory. Do not point `UNFOLD_CGROUP_ROOT` at the host cgroup root or an arbitrary directory containing other services.

## Reproduce on macOS or Windows

Build the daemon, control client, sandbox launcher and PTY host-smoke binary natively for the current operating system, then run:

```sh
python scripts/sandbox_host_smoke.py native/rust/target/debug
```

On Windows, run from PowerShell and use the `.exe` binaries in `native/rust/target/debug`. The smoke helper uses `cmd.exe` batch built-ins for the probe so the test does not depend on PowerShell/.NET initialization inside the AppContainer. It creates `unfold-pty-smoke.cmd` in the source workspace and passes only that relative filename to `cmd.exe`; the AppContainer backend stages the workspace below its package-owned `AC` directory before launch, so an absolute path into the caller's temporary directory would be inaccessible from the child. The helper chooses the matching executable suffix.

## Release gates that remain

The smoke test does not yet prove:

- that a hostile process cannot escape the namespace, Seatbelt profile or AppContainer;
- that network access is denied under all syscall/API paths;
- that memory, CPU, process, file-descriptor, disk and output budgets resist adversarial pressure; macOS currently has no per-job memory or process-count ceiling, so that platform is not memory-quota isolated;
- that cancellation reliably kills every descendant and that all cgroups, ACLs, temporary profiles and workspaces are cleaned after abnormal exits;
- that separate OS users or concurrent tenants cannot access one another's workspaces;
- that the PTY's xterm/VT behavior is compatible with every full-screen terminal program.

Those tests need a dedicated threat model, hostile fixtures, fault injection, target-host review and an independent security assessment. The PTY host probe is a functional smoke test for TTY setup and input/output; it does not establish complete xterm/VT compatibility or prove resistance to malicious terminal programs. Docker remains the default Build & Verify backend; the desktop PTY smoke test does not switch queued builds to the native daemon.
