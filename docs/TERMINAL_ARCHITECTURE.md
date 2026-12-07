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

The current UNFOLD Build & Verify worker already runs bounded offline checks in isolated containers. It is not an interactive terminal. The PTY/WebSocket broker, session persistence, Ubuntu terminal image, browser terminal UI, GitHub App integration, per-agent credentials and automated contribution orchestrator are not yet implemented.

The terminal may be enabled for public users only after isolation tests, cross-tenant tests, resource exhaustion tests, container escape review, session cancellation tests, backup/version recovery and independent security review pass.

## Phase 7 — offline crypto toolchains

The Build & Verify worker has separate operator-owned images for Rust,
TypeScript and Solidity. This expands the language toolchains available to
projects without turning the worker into an interactive shell. Containers
remain unprivileged, network-disabled, read-only at the root and bounded by
resource/time/output limits.

The Solidity profile runs local Forge tests with a hash-verified solc and
Foundry release. Rust uses Cargo offline/locked with no third-party crates;
TypeScript uses a pinned compiler and no downloaded project packages. These
profiles do not expose a host terminal, external RPC, deployment, wallets or
private keys. See docs/PHASE_7_CRYPTO_TOOLCHAINS.md.

The interactive Ubuntu PTY/WebSocket terminal described above remains a
separate delivery phase and is not represented as complete by these build
containers.

