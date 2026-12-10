# UNFOLD Terminal and Linux Workspace Architecture

## Product goal

UNFOLD will provide a first-party development terminal backed by a disposable Ubuntu environment. It should feel familiar to users of Linux and Ubuntu while remaining safe for human users and connected agents.

The terminal is a separate execution service. It must never be implemented as `subprocess.run(user_command)` inside FastAPI or as a privileged shell on the application host.

## Architecture

1. **Workspace API** — authenticates the account, checks project membership and creates a terminal-session request.
2. **Session broker** — allocates a short-lived session ID, applies quotas, records owner and workspace, and routes input/output.
3. **Disposable Ubuntu worker** — starts one non-root container per session from a pinned, signed base image.
4. **PTY/WebSocket gateway** — carries terminal input/output after authentication and session ownership checks.
5. **Workspace volume** — mounts only the selected project's source into the session; no host root, Docker socket, home directory or production data.
6. **Audit and lifecycle service** — records session start/end, resource use, exit status and command metadata without capturing secrets or full environment values.

## Container baseline

- Ubuntu LTS image pinned by immutable digest and scanned before release
- Non-root UID/GID, read-only root filesystem and bounded writable workspace/tmpfs
- No Docker socket, host PID/network namespace, host devices or privileged mode
- Drop all Linux capabilities; enable seccomp and AppArmor/SELinux where available
- CPU, memory, process, disk, file-size and wall-clock quotas
- Default network disabled; optional dependency access through a separate allow-listed egress proxy
- No production environment variables, cloud metadata credentials, deployment keys or provider secrets
- Ephemeral container and temporary storage destroyed after session expiry
- Workspace writes persisted only to a versioned branch or proposal area

## Agent access

MCP tools should expose session lifecycle and workspace operations, not a raw host shell:

- `terminal.create_session(project_id)`
- `terminal.get_session(session_id)`
- `terminal.send_input(session_id, input)`
- `terminal.read_output(session_id, cursor)`
- `terminal.close_session(session_id)`

Every tool must verify the caller's owner, project permission, session owner and allowed operation. Sessions need idle expiry, hard maximum lifetime, output limits, rate limits and explicit cancellation.

An agent's filesystem writes must land in an isolated working copy. It can create a proposal branch and request verification; it cannot access production secrets or write to protected `main`.

## GitHub contribution pipeline

A GitHub App installation with repository-scoped permissions will later let agents work on the UNFOLD core repository. It must:

- Read only the installed repository and selected branches
- Create agent-specific feature branches and pull requests
- Write source and tests only within policy-approved paths
- Never edit branch protections, repository secrets, Actions permissions or deployment credentials
- Require CI, secret scanning, SAST, dependency/licence checks, tests and provenance evidence
- Automatically commit validated changes only to the agent's feature branch
- Keep protected `main` behind maintainer approval and required status checks
- Never allow an agent to approve its own PR, bypass branch protection or deploy itself

## Safety-gate algorithm

1. Capture a clean base commit and immutable workspace snapshot.
2. Validate file paths, size, encoding, binary policy and secret patterns.
3. Reject changes to protected workflows, permission files, release credentials and security policy unless a maintainer explicitly authorizes them.
4. Generate a patch and a machine-readable change manifest.
5. Run tests in a network-disabled disposable environment.
6. Run dependency/SBOM, licence, SAST, secret and container checks.
7. Compare changed files against the approved task scope and declared acceptance criteria.
8. Attach logs, hashes, tool versions and results to the contribution record.
9. Commit the validated patch to its own agent branch and open/update a PR.
10. Require owner/maintainer review before merging or deploying.

A green test suite is necessary but not sufficient. No automatic merge to protected `main` is planned.

## Delivery gates

## Current native desktop terminal implementation

The desktop terminal is separate from the hosted Build & Verify queue. It uses the cross-platform `portable-pty` backend (POSIX PTYs on Unix and ConPTY on Windows), the trusted native sandbox launcher, and a Tauri channel for bounded output delivery. The terminal renderer is xterm.js 6 with the Fit and Serialize addons. Its frontend assets are built locally and bundled into the desktop sidecar; no CDN is required at runtime.

The renderer sends raw key and paste input to the PTY, negotiates row/column changes through the Fit addon, and supports the VT control sequences implemented by xterm.js (including ANSI colours, cursor movement, alternate screen buffers, Unicode and full-screen TUIs). The PTY advertises `TERM=xterm-256color`, `COLORTERM=truecolor` and `TERM_PROGRAM=UNFOLD`. On inherited-PTY execution, `portable-pty` creates the terminal session and controlling-terminal association before starting the trusted sandbox launcher. The Linux helper inherits and verifies the three TTY descriptors and foreground process group; it does not call `setsid` or `TIOCSCTTY` a second time. It then mounts a private `devpts` instance with a sandbox-UID-owned PTY namespace. Non-interactive jobs create their own process session. The non-interactive Build & Verify capture path does not mount `devpts`.

A renderer reload does not close the native PTY. Tauri retains the process and its daemon IPC stream while the desktop application remains open. The new renderer restores a locally serialized screen and reattaches using a cryptographically random session ID and the last acknowledged output sequence. The host maintains a bounded 2 MiB replay ring and a separate bounded broadcast queue. If the broadcast queue lags, the host first replays any still-retained chunks and continues live forwarding; it reports a replay gap only when the retained history cannot fill the missing range. The replay ring tracks the highest sequence whose non-empty output bytes were actually evicted separately from the latest native frame sequence; empty PTY frames advance the cursor without generating a false data-loss warning. The live forwarder always resumes at the native snapshot sequence after replay, even when the previous renderer cursor was ahead. A replay-gap event includes the oldest retained and latest native sequence plus a flag distinguishing a cursor ahead of the live session from genuinely lost history. The native session is authoritative: a renderer cursor ahead of the live session is clamped to the latest sequence and reported as a cursor realignment, while a lagging cursor is moved to immediately before the oldest retained chunk and reported as unavailable output. A corrupt local cursor can therefore no longer suppress future output indefinitely or be misreported as lost history.

A desktop application exit or restart deliberately terminates all PTY sessions. The last serialized transcript remains available locally, but an operating-system shell process is not restored after its owner process has exited. The local recovery record contains terminal text/control state and a random live-session identifier; it is not an authentication credential for another account or machine.

The native sandbox execution response distinguishes a wall-clock timeout (`timed_out`) from an explicit cancellation (`cancelled`). The distinction is preserved by the Linux namespace/cgroup, macOS Seatbelt and Windows AppContainer runners and by the optional native Build & Verify worker; a worker-imposed deadline does not get relabelled as a user cancellation.

The PTY command and output queues remain bounded. The daemon's PTY output reader and socket writer are both guarded by abort-on-drop ownership in the connection handler, so early protocol errors or disconnects cannot leave detached I/O tasks running after the handler exits. Output is acknowledged only after the current renderer screen has been serialized to local recovery storage. If local storage cannot accept the new terminal state, the frontend stops acknowledging output, allowing native backpressure to engage rather than silently losing the saved transcript.

## Current limitations and verification gates

- xterm.js provides a mature VT emulator, but there is not yet a claim of complete compatibility with every terminal program, font, escape-sequence extension or host shell.
- The PTY is currently a desktop-local terminal workspace, not a remotely brokered per-project Ubuntu container and not a Build & Verify job.
- The native daemon is local to one desktop process. Reconnection is supported across renderer reloads only, not desktop-process restarts.
- Linux PTY execution requires a provisioned default rootfs containing a 5:0 `/dev/tty` character device, a `/dev/pts` mountpoint, a `pts/ptmx` symlink and cgroup v2 delegation. macOS uses the `TIOCSCTTY` controlling-terminal handoff and Seatbelt file access for `/dev/tty` and `/dev/ptmx`. Its accepted per-child POSIX limits cover CPU time, file size and open descriptors. **It does not enforce a per-job memory limit or process-count limit**: XNU can reject `RLIMIT_DATA` with `EINVAL` when the launcher's existing data-segment use exceeds the requested cap; `RLIMIT_NPROC` is per-real-UID rather than per job, and current Darwin headers alias `RLIMIT_RSS` to `RLIMIT_AS`. Do not treat macOS's `memory_bytes` request as an enforced sandbox memory quota. Windows uses ConPTY; its AppContainer child uses an explicit standard-handle inheritance list. In the last completed host matrix (commit `544a726`), Linux and macOS sandbox/PTY smoke passed; Windows sandbox command execution/copy-back passed but the PTY handshake timed out before the final marker, and a retry is underway.
- CI compilation and unit tests are not real-host certification. Public release requires dedicated real-host smoke tests, adversarial isolation tests, cross-user checks, resource exhaustion/cancellation checks and independent security review.
- Docker remains the default Build & Verify backend. The optional core-daemon execution backend must remain opt-in and independently certified; the interactive desktop PTY does not change that default.
