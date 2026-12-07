# UNFL Terminal — first-party Ubuntu workspace

## Product definition

UNFL Terminal is UNFOLD's own interactive terminal surface. It is not a link
or command that opens Windows Terminal, macOS Terminal, GNOME Terminal, or
another host terminal application.

The desktop interface is a native Tauri webview with an xterm terminal
renderer. The Rust desktop host allocates a PTY using `portable-pty` and
connects it to a fixed Docker command. The shell runs inside the dedicated
`unfl-terminal:1` Ubuntu image. The FastAPI service never executes the
user's terminal commands.

## Current implementation

- `static/terminal.html`, `terminal.css` and `terminal.js` provide the
  UNFL Terminal screen, input, output, resize and session controls.
- `desktop/src-tauri/src/terminal_runtime.rs` owns PTY creation, session
  lifecycle and the restricted native commands.
- Tauri exposes only start, input, resize and stop operations. No arbitrary
  Docker flags, image name or host shell command is supplied by the web UI.
- The Docker container starts `/usr/bin/bash --login` as UID/GID 1000.
- A named Docker volume, `unfl-terminal-workspace`, is mounted at
  `/workspace`; files there survive a terminal session stop/restart.
- The terminal session is stopped when the user stops it or the desktop app
  exits. The PTY reader stops sessions that exceed the 16 MiB output ceiling.

The terminal is a local desktop feature. A browser-only deployment displays
that the desktop runtime is required and does not pretend it can open a shell.

## Runtime prerequisites

The desktop host requires Docker Engine or Docker Desktop to be installed
and available to the desktop user's Docker CLI. Build the trusted image once
from a checkout of the UNFOLD repository:

```bash
bash scripts/build_unfl_terminal_image.sh
```

On Windows PowerShell, run:

```powershell
.\scripts\build_unfl_terminal_image.ps1
```

The script builds `unfl-terminal:1` and checks that the expected toolchains
are present. The desktop app starts containers with `--pull=never`; it does
not download or replace the runtime image when a user clicks Start.

The image is based on Ubuntu 24.04 and includes Bash, Python, Node.js and
TypeScript, Rust/Cargo, Solana CLI and Anchor, Solidity/Foundry, C/C++ tools,
Go and .NET. Tool versions are pinned in `Dockerfile.unfl-terminal`.

## Container boundary

Each interactive shell is started with fixed settings:

- `--network=none`; internet and package downloads are disabled in this
  first release
- read-only container root filesystem, with only `/workspace`, `/tmp` and
  the user's container home writable
- non-root UID/GID 1000, all Linux capabilities dropped and
  `no-new-privileges`
- 2 CPU cores, 2 GiB memory, 128 PIDs, 512 open-file limit and bounded tmpfs
- no host home directory, host root, host devices or Docker socket mounted
  inside the container
- only the dedicated persistent Docker volume is attached to the workspace

Docker Engine is a host prerequisite and therefore remains a trusted
component. The terminal does not grant the container access to the Docker
daemon. The desktop process itself uses the Docker CLI to manage its one
restricted container.

## Current limits and release gates

- The local runtime image must be built by the user/operator before the
  terminal can start. A signed, digest-pinned, automatically provisioned
  image is a later release gate.
- The named workspace volume is currently shared by this local UNFL Terminal
  image on the same Docker daemon; per-OS-user volume separation is required
  before multi-user desktop deployments.
- The xterm.js 5.5.0 renderer is currently loaded from the pinned jsDelivr
  release, so the first view needs network access to fetch that UI asset.
  Vendor it into the application before claiming a fully offline installer.
- The PTY stream stops a session after 16 MiB of emitted output. This protects
  the desktop event channel from unbounded output, but it is not a complete
  terminal disk quota or session-lifetime policy.
- The persistent Docker workspace volume has no enforced disk quota or
  automated cleanup/backup policy. An owner must manage its disk usage. Add a
  quota-aware workspace store before broad or multi-user release.
- The terminal image runs without internet access. It includes a persistent,
  per-workspace npm cache seeded with the exact Anchor TypeScript client
  packages used by the UNFL Identity example. The Anchor CLI is installed.
  The complete Anchor Rust/SBF dependency build still requires a successful
  terminal-image integration test before it is called fully verified.
- The initial terminal is local to the desktop host. There is no remote
  terminal broker, browser-to-cloud PTY service, multi-user session broker or
  agent raw-shell API.
- Windows/macOS/Linux runtime installation and clean-machine terminal
  integration tests are still release acceptance work.

Any future online package or dependency feature must use a separate,
reviewed egress service and pinned dependency policy. Do not simply remove
`--network=none` from interactive sessions.

## Agent and project integration

Agents may propose files and request Build & Verify checks. They do not
receive an unrestricted host shell or the Docker socket. Any future agent
terminal capability must be a separate authenticated operation set with
project ownership checks, session expiry, quotas, audit events and explicit
owner approval before changes are merged.
