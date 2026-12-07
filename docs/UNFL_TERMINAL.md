# UNFL Terminal

UNFL Terminal is UNFOLD's native desktop terminal workspace. It is a real
pseudo-terminal connected to a separate Ubuntu 24.04 container; it is not a
browser-only terminal simulation and does not run shell commands in the
FastAPI server process.

## Host requirements

- UNFOLD's Tauri desktop application.
- Docker Engine on Linux, or Docker Desktop on Windows/macOS.
- Docker CLI available to the account running UNFOLD.
- At least 2 CPU cores and 2 GB memory available for the terminal container.
- Docker Buildx on ARM64 hosts, because the current trusted terminal image is
  built for linux/amd64.

Build and smoke-test the trusted image from the repository root:

```bash
bash scripts/build_unfl_terminal_image.sh
```

The script builds `unfl-terminal:1` and then runs a no-network smoke check of
the installed command-line tools. The image is not silently downloaded or
built by the desktop app. The Start Ubuntu action requires this image to exist.

## Included toolchain

The Ubuntu image includes Bash, Python 3, C/C++ build tools, Node.js 26,
TypeScript 7.0.2, Rust 1.100.1, Go 1.27, .NET 10, Solidity 0.8.39,
Foundry 1.10.1, Solana CLI 4.1.2 and Anchor CLI 1.2.2.

The tool binaries are installed when the trusted image is built. The running
container has no network access. This is intentional: users cannot use
`npm install`, `cargo add`, `pip install`, `dotnet restore` or other
commands to download arbitrary packages during a terminal session. Projects
must use standard-library features or dependencies that have been reviewed
and preloaded into an approved cache. Build & Verify has its own curated,
offline Rust cryptography cache; that cache is not automatically shared with
the interactive terminal.

The Anchor identity sample under `examples/anchor/unfl_identity` is a
starter source project, not a claim that its full Solana build/test workflow
has already been validated inside every terminal image. Its npm/Cargo
dependency cache and a reproducible Cargo.lock are outstanding follow-up
items.

## Isolation and limits

Every session runs with:

- `--network=none`; no external RPC, package download or internet access
- read-only container root filesystem; only explicit temporary mounts and
  the persistent workspace volume are writable
- non-root UID/GID 1000:1000
- all Linux capabilities dropped and `no-new-privileges`
- 2 GiB memory, 2 CPU cores, 128 PIDs and a bounded open-file limit
- a 16 MiB output budget per terminal session
- an 8 KiB maximum per terminal input message and validated resize dimensions

The Docker volume `unfl-terminal-workspace` persists files under
`/workspace` between sessions. The terminal does not currently mount the
user's host folders or automatically synchronize Code Studio project files.
That project-to-terminal bridge is a separate integration task.

The native desktop app starts and stops the container through fixed Docker
arguments. The web app does not expose the native PTY commands. No Docker
socket, host directory, provider secret, wallet key or seed phrase is mounted
into the container. No wallet signing, transaction broadcast or remote
deployment command is wired into UNFL Terminal.

## External UI assets

The terminal page currently uses version-pinned xterm.js assets from
jsDelivr and fonts from Google Fonts. Tauri's Content Security Policy allows
only the exact xterm/Supabase script locations used by the current UI and the
required style/font/API sources. Vendoring these UI assets into the desktop
bundle and removing third-party runtime asset requests remains a release
hardening task.

## Current boundaries

A successful terminal start proves that Docker launched the isolated Ubuntu
shell. It does not prove that a user contract is safe, that an Anchor program
is audited, or that a cryptographic implementation is correct. Use the
separate Solidity/Rust/TypeScript Build & Verify profiles for their documented
offline compilation and tests. Review smart contracts and crypto code before
any real deployment or funds are involved.
