# UNFOLD delivery roadmap

This roadmap distinguishes shipped code from work that still depends on external infrastructure or real service credentials.

## M0 — Reliable materialization foundation

**Status: implemented in repository**

- Structured workspace generation and safe allow-listed renderer.
- Supported upload extraction and image signature checks.
- Hugging Face/local llama.cpp model gateway.
- Fail-closed behaviour when inference is unavailable.
- Automated tests and push/PR CI.

**Acceptance:** model output is validated before persistence; unavailable inference does not create fake saved results; CI passes.

## M1 — Accounts and data isolation

**Status: code implemented; live provider setup pending**

- Supabase JWT verification against project JWKS.
- Production forces authentication and HTTPS Supabase URLs.
- User-owned workspace/project reads and writes.
- Email/password registration and login, Google OAuth UI, password reset and token refresh.
- Legacy SQLite data remains under owner local until an intentional migration.

**External prerequisites:** the dedicated UNFOLD Supabase project is created and healthy, and Email provider enablement has been reported. CI read-only verification is pending. Still configure/verify email confirmation, production Site URL and redirect allow-list, custom SMTP, Google only if desired, and SUPABASE_URL plus SUPABASE_PUBLISHABLE_KEY on the deployed API host.

**Acceptance:** two real accounts cannot read, modify, download, restore, refine or search each other's records; real email confirmation, SMTP delivery, password recovery, refresh and any enabled OAuth provider are tested on the deployed domain.

## M2 — Code Studio iteration

**Status: source generation, versioning, static preview, durable queue, seven offline runner profiles, portable project/environment lock schema and bounded Docker build-artifact exports implemented; production worker activation pending**

- Source generation with path, size and secret checks.
- Non-executing Python AST, JSON and TOML checks.
- Required README and test/verification file.
- AI refinement and immutable project versions.
- Owner-scoped version listing and restore-as-new-version.
- Deterministic ZIP export with a versioned manifest and per-file SHA-256, plus a matching safe import endpoint that validates archive structure, paths, source hashes and checksum coverage before creating a new owner-scoped project version.
- Restricted browser preview for static HTML projects with classic local JS/CSS.
- Separate default, native C/C++, Go 1.27, .NET 10, Rust, TypeScript and Solidity runner images with source-driven profile selection.
- Rust offline tests/build/format/Clippy using a pinned, vendored cryptography allowlist (SHA-2, Keccak/SHA-3, Ed25519 verification and zeroize).
- Strict TypeScript compilation and Web Crypto hashing/signature tests on Node.js.
- Solidity 0.8.39 compilation and Foundry local-EVM tests with RPC, FFI, deployment and broadcasts disabled.
- Bash syntax validation and isolated execution of small C/C++ and package-free .NET console programs.
- Code Studio automatically attaches a backend-generated `unfold.project.toml` to build-ready tracks after static source validation; model output cannot set runner policy. Refinements hide server-owned metadata from the model and restore it after validation.
- Offline CMake/Ninja/Make and .NET build paths, including CTest/Make test targets where declared.
- Optional `unfold.project.toml` v1 descriptor with a closed schema for saved project identity, registered runner profile, Linux x86-64 target and fixed offline dependency policy; arbitrary commands, images, mounts and network settings are rejected.
- Derived `unfold.environment.lock` embedded in queue-time build manifests, optional committed `unfold.environment.lock.json` validation, owner-scoped lock download and inclusion in completed result bundles.
- Successful Docker-backed builds can publish registered compiler outputs to a dedicated 40 MiB `noexec` tmpfs, collected only after the container stops. A separate owner-scoped PostgreSQL artifact table stores a validated deterministic archive; build-result ZIPs include its nested archive and checksums.
- Artifact capture is limited to selected native, Go, .NET, Rust, TypeScript and Solidity build outputs; files, paths, archive entries and total sizes are checked before persistence. The native core-daemon backend does not yet export compiled outputs.

**Remaining:** activate the separate production worker; add reviewed, pinned dependency profiles for Python, general npm/React and NuGet packages; bring the native core-daemon execution backend up to the same artifact export contract; preserve/import full version-history bundles through a separately reviewed migration path; add browser-based application tests, approved runtime profiles and deployment approvals. Never run generated source inside FastAPI.

**Acceptance:** a real deployed API queues a saved project, a dedicated worker claims it, checks execute under the isolation profile, logs/status return to the owning user, and cancelled or failed jobs stop safely. Exported source projects can be imported as new owner-scoped projects only after all manifest and checksum checks pass; import never executes source or claims to restore historical jobs.

## M3 — Abuse and cost controls

**Status: application controls implemented; production shared services pending**

- Per-owner/per-IP sliding-window limits for materialization, code generation, refinement and search.
- Optional atomic Redis sliding-window enforcement across API workers; configured Redis outages fail closed.
- Per-owner UTC-monthly request and token reservations before all four model generation/refinement operations.
- Provider-reported token counts and latency are recorded when available; estimated or mixed totals are explicitly identified.
- Authenticated GET /api/usage/me and a sidebar allowance meter.
- Usage events contain safe metadata only; prompts, generated source, files, raw provider payloads and credentials are not stored.

**Remaining:** configure the optional PostgreSQL backend against a dedicated managed database; provision production Redis; explicitly import existing SQLite records where needed; add invoice-reconciled provider cost accounting, global spending ceilings, abuse detection and operational alerts.

**Acceptance:** quota reservations remain correct across multiple instances and database failover; provider usage is reconciled against invoices; global emergency limits prevent runaway paid inference.

## M4 — Production persistence

**Status: optional PostgreSQL backend implemented; dedicated Supabase Postgres schema provisioned; runtime connection/import/backup pending**

- SQLite remains the simple local default.
- DATABASE_URL activates a pooled Psycopg 3 PostgreSQL backend for workspaces, projects, versions and usage events.
- Versioned SQL migration 001 creates the core schema, owner-scoped indexes, usage ledger, and backfills snapshots from existing PostgreSQL records.
- Startup migration uses a transaction-scoped advisory lock; a release command is also available.
- PostgreSQL version updates use row-level locks, and monthly quota reservations use per-owner/per-month advisory locks.
- Readiness endpoint checks the selected database; Docker health check uses readiness rather than process liveness.
- CI provisions PostgreSQL 16 and exercises migrations, CRUD, tenant isolation, version restore, build queue and usage metering against the real database engine.
- The dedicated UNFOLD Supabase project has the core workspace/project schema, Build & Verify queue and community extension tables provisioned with RLS enabled on every public table; migration 004 adds the Build & Verify project lookup index.

**Remaining:** configure the server-side DATABASE_URL on the API/worker hosts, verify the application migration ledger against the already-provisioned schema, perform an explicit SQLite-to-PostgreSQL import if needed, configure backups and restore rehearsal, set retention/deletion policy, tune the pool and test multiple production instances.

**Acceptance:** a controlled import preserves all records and snapshots; restore from managed backup is rehearsed; two independent API replicas can safely update the same project and reserve the same account's budget.

## M5 — Rich source ingestion

**Status: partial**

Text, Markdown, CSV, JSON, selectable-text PDFs and image source are supported.

**Remaining:** OCR for scanned PDFs, safe public-web URL ingestion with SSRF protection, audio/video transcription and extraction, larger uploads and document provenance.

**Acceptance:** each source type records extraction method and uncertainty; malformed or unavailable sources fail clearly without invented contents.

## M6 — Observability and model evaluation

**Status: partial**

The usage ledger records request outcome, provider/model, token measurement source and latency. Full structured request traces, redacted logs, service dashboards, provider-cost reconciliation, model/version evaluation, regression datasets, per-role smoke checks and alerts remain.

**Acceptance:** every model call can be diagnosed without logging prompt secrets, uploaded private content, tokens or authorization headers.

## M7 — Public release and security review

**Status: blocked pending real production service activation, full model/auth tests, backup restore, shared abuse/cost controls, worker deployment and security review**

- Independent threat model and penetration test.
- Dependency scanning and SAST.
- Shared storage and rate limits.
- Isolated code execution worker.
- Real authentication, cost limits, observability and backup restore drills.
- Deployment environment variables and redirect URLs verified.
- Privacy, retention and service terms reviewed.

Do not market the service as production-ready until the blocking acceptance criteria have passed.


## Further product and engineering design

See [EXPANSION_BLUEPRINT.md](EXPANSION_BLUEPRINT.md) for the 10,000+ word future product and technical plan, and [OPERATIONS.md](OPERATIONS.md) for the deployment and operations runbook.


## M8 — Community extension ecosystem

**Status: declarative extension catalogue, review/install workflow, deterministic mechanic evaluation and PostgreSQL event inbox/review outbox implemented; side-effect dispatcher and automatic lifecycle hooks pending**

- Versioned command, formula, code-project template and system-mechanic packages.
- Validated manifests, canonical SHA-256 package digests and immutable package identity per owner/slug/version.
- Owner-scoped drafts, submission queue, reviewer-only publication, install/uninstall and installed extension listing.
- Safe formula evaluator with a strict Python AST allow-list; no Python eval, imports, attribute access, loops or arbitrary plugin code.
- Initial runnable command is limited to the existing isolated project Build & Verify operation.
- Templates instantiate as normal owner-scoped Code Studio projects.
- System mechanics are stored as declarative event/condition/action definitions; arbitrary event hooks and side effects are not enabled.

**Remaining:** community moderation tools, package signature/provenance verification, version upgrades/deprecation, ratings/discussions, event-engine execution for reviewed mechanics, extension compatibility tests and publisher security review.


## M9 — Capability Improvement Engine

**Status: architecture and governance documented; proposal automation and release integration pending**

- Central trusted capability registry for runner profiles, commands and extension types.
- Public capability API lets the planner understand supported operations and limitations.
- Controlled design for evidence capture, provenance, opportunity ranking, generated patch branches, isolated testing, security review, human approval, staged rollout and rollback.
- Community packages provide a separately reviewed path for extending reusable commands, formulas, templates and mechanics.

**Remaining:** implement the evidence and improvement-proposal ledger, connect approved repository sources and release feeds, generate pull requests from isolated branches, attach test/SBOM/provenance attestations, add maintainer approval policy, staging/canary orchestration, health thresholds and automated rollback. The proposal engine must never self-approve or directly rewrite production.

**Acceptance:** every improvement has attributable evidence, a measurable test, a reviewable patch, a signed build record, explicit maintainer approval, staged health checks and a rehearsed rollback.


## M10 — Universal AI-agent gateway

**Status: authenticated MCP Streamable HTTP gateway and owner-reviewed source proposals implemented on the Phase 4 branch; production configuration and multi-agent hardening pending**

- Official MCP Python SDK v2 mounted into the FastAPI application.
- Supabase JWT verification is reused; MCP is disabled unless the exact public HTTPS resource URL and Supabase settings are configured.
- Owner-scoped tools list/read Code Studio projects and installed declarative mechanics.
- Agents can create/submit non-executable mechanic drafts.
- Agents can submit complete candidate project snapshots as proposals, never overwrite saved source directly.
- Proposal acceptance locks the source row, checks the base version and creates a new immutable project version atomically.
- Agents can queue isolated offline Build & Verify and read only their own job status.

**Remaining:** per-agent revocable credentials/scopes and cryptographic client attribution; live Claude/Cursor/Codex/Grok connection tests; GitHub App integration for the UNFOLD core repository; signed agent branches/commits; PR automation; full contribution policy and supply-chain attestations.

**Acceptance:** two agent identities cannot cross-read accounts; expired/revoked credentials fail; every source write creates a reviewable proposal; stale proposals cannot overwrite owner changes; each contribution has test and security evidence.

## M11 — First-party Ubuntu terminal

**Status: native desktop PTY, xterm.js renderer and webview-reload recovery implemented; macOS Seatbelt-policy placement and Windows profile-owned AppContainer workspace staging are implemented. Last completed host matrix on commit `544a726`: Linux and macOS sandbox/PTY smoke passed; Windows sandbox command/write-copyback passed but the PTY handshake timed out before its final marker. A retry after the PTY and formatting fixes is running; adversarial sandbox testing and security certification remain pending.**

- The delivered terminal is a desktop-local PTY launched by the Rust daemon through the registered sandbox adapter; the renderer uses xterm.js with bounded output, a 32 MiB session output budget, a 2 MiB reconnect replay window and webview-reload recovery.
- A separate future hosted terminal remains a disposable Ubuntu LTS container per user session with PTY/WebSocket I/O, resource limits, non-root identity, network isolation, no host mounts or production secrets, and owner-scoped session controls.
- Agent terminal tools will create/read/write/close sessions through the same permission model as human users.
- Terminal filesystem writes will land in a versioned workspace or agent proposal branch.

**Remaining:** close the Windows PTY handshake failure and re-run the three-host smoke matrix on the latest commit; run adversarial namespace/Seatbelt/AppContainer escape and resource-limit tests; test VT compatibility and resize behavior on target shells; fault-inject crash/reload/reconnect and output-overflow cases; add operator-facing sandbox readiness diagnostics; then, separately, a hosted Ubuntu terminal broker, WebSocket gateway, per-user containers, agent MCP terminal tools, cross-tenant/escape tests and independent security review.

**Acceptance:** a user can open an Ubuntu shell, edit and test only their own workspace, preserve work as a new version, and close/expire the session without leaving a running container or leaking resources.


## M12 — Standalone cross-platform desktop product

**Status: desktop packaging workflow, per-platform release manifest and standalone SHA-256 verifier implemented; unsigned artifact validation runs before upload; native package verification and signed public release remain pending**

- Tauri 2/Rust native host source for Windows, macOS and Linux.
- Packaged local FastAPI engine entrypoint and PyInstaller specification.
- Loopback-only ephemeral API port, per-user SQLite data directory, readiness
  gate and child-process shutdown handling.
- Cross-platform desktop package workflow for Windows MSI/NSIS, macOS DMG and
  Linux deb/AppImage artifacts.
- Per-platform `UNFOLD_DESKTOP_RELEASE.json` manifests and `SHA256SUMS.txt`
  covering installer files and the manifest, including source commit, Tauri
  version, OS/architecture, file sizes and SHA-256 digests. These are unsigned
  integrity checks, not publisher signatures.
- A consumer-side verifier validates the release schema, source Git commit, complete installer inventory, safe paths, sizes and SHA-256 digests; the desktop packaging workflow runs it before uploading artifacts. The verifier does not execute installers or claim a publisher signature.

**Remaining release blockers:** verify PyInstaller collection on all target
platforms; compile and bundle each native target; test resource lookup and
local data path; add authenticated local IPC against other processes; run
clean-machine install/upgrade/uninstall tests; sign Windows/macOS/Linux
artifacts; notarize macOS; produce SBOM and signed provenance; implement
signed, rollback-capable updates. The current SHA-256 verifier establishes
integrity only and cannot authenticate the publisher. No installer is
considered a signed public release until these pass.

**Acceptance:** a clean machine can install, launch, use the local workspace
without a cloud account, preserve local data through an upgrade, uninstall
without deleting user data unless explicitly requested, and verify signed
release/update metadata.


## M13 — Desktop local runtime security boundary

**Status: launch-scoped loopback API authentication implemented; POSIX desktop data directory and SQLite/WAL/SHM permissions hardened; Windows reparse-point checks and a protected owner/SYSTEM/Administrators data-directory DACL implemented; encryption and OS keyring integration remain pending**

- Cryptographically random 256-bit per-launch API credential generated by the
  native desktop host.
- Credential passed to the local engine through its process environment, not
  a URL or command-line argument.
- First-party webview API clients attach the credential to local API requests.
- Desktop API middleware checks credential, exact loopback Host and Origin.
- Readiness probe remains available before the native webview starts.
- Unix desktop AppData directory is restricted to mode 0700; the local SQLite database and WAL/SHM sidecars are restricted to mode 0600, and symlink/non-regular database paths fail closed.
- Windows rejects reparse-point data-directory components and applies a protected explicit DACL retaining access for Local System, built-in Administrators and the current directory owner, without broad Everyone/Users/Authenticated Users grants.
- Unit and HTTP middleware tests cover missing/wrong credentials, invalid
  hosts, cross-origin requests and readiness; storage tests cover local file permissions and symlink rejection.

**Remaining:** native OS credential-manager support, encrypted local database (the current SQLite file is permission-restricted but not encrypted), hardened native IPC, hostile local-process testing, CSP review and Windows / macOS / Linux security testing.

**Acceptance:** local API access is unavailable to unrelated local browser
origins and processes without the launch credential; persistent sensitive data
is protected at rest; all supported OS builds pass security tests.


## M14 — Cryptography and smart-contract development workspace

**Status: seven registered offline runner profiles and worker image definitions implemented; source-hash and bounded build-evidence records added; production worker operation and signed release provenance remain pending**

- Default Python/JavaScript, native C17/C++20, Go 1.27 and package-free .NET 10 profiles.
- Rust 1.100 offline Cargo profile with exact allowlisted, vendored RustCrypto crates: SHA-2, Keccak/SHA-3, Ed25519 verification and zeroize.
- TypeScript 7 on Node.js 26 with strict compilation, built-in Web Crypto and offline test execution.
- Solidity 0.8.39 and Foundry 1.10.1 with local compilation and local-EVM tests.
- Source-driven profiles registered in the trusted capability catalogue; users cannot select arbitrary Docker arguments or images.
- Queue-time `unfold.build-manifest` format version 1 records the project/version, exact source-snapshot digest, per-file hashes and sizes, trusted runner profile, configured image reference and declared offline limitations. The canonical JSON manifest has its own SHA-256 digest.
- Projects may include a validated `unfold.project.toml`; the build manifest embeds the descriptor digest and deterministic `unfold.environment.lock` document for the registered Linux x86-64 runner profile. A committed lock must exactly match the descriptor and trusted registry, and owners can download the lock without running a build.
- Immutable job snapshots expose a SHA-256 source digest. The worker verifies new-format manifests against the source snapshot and trusted runner configuration before execution; older jobs are explicitly marked legacy.
- Docker builds resolve the configured local runner tag to a content-addressed image ID and execute that ID with `--pull=never`; unavailable images fail closed rather than being pulled during a customer job.
- Completion stores bounded owner-scoped evidence with project version, profile, backend, attempt and available runner identity/limits. Finished jobs can be downloaded as deterministic owner-only ZIP bundles containing source, manifest, evidence, bounded logs, result summary and SHA-256 checksums; compiled binaries and signed attestations are not claimed.
- Per-profile CPU, memory, process, file-descriptor and temporary-build storage ceilings; project Docker containers retain network isolation, read-only source mounts, non-root identity, dropped capabilities and no application credentials.

**Remaining:** run all seven actual images through a clean dedicated worker VM, add known-answer and adversarial verifier fixtures across the full profiles, publish SBOMs and signed dependency manifests, extend environment locks to resolved OCI digests, full OS/package dependency graphs and approved package mirrors beyond the current registered-profile lock, support reviewed package caches and safe dependency updates, and add clean-host operational rehearsals. Build evidence and the queue-time manifest are not signed; the native-daemon path does not yet expose a rootfs content digest. Keep these limitations visible. Windows/macOS desktop toolchain parity and any wallet/key-signing workflow remain separate engineering/security projects.

**Security boundary:** this phase supports source development, cryptographic primitives, contract compilation and local tests only. It does not create or custody wallet keys, connect to RPC endpoints, deploy contracts, sign transactions or broadcast to a blockchain. Those operations need explicit owner approval, OS credential-manager storage, a separately reviewed signing process and network-enabled policy distinct from this offline runner.


## M15 — Systems Engineering Lab and guided technical learning

**Status: registered engineering tracks available through Code Studio; full curriculum and native desktop packaging remain in progress**

- Engineering Lab exposes real project starters for C17, C++20, Rust, Go, C#/.NET 10, Python 3.12, TypeScript, Solidity, Ubuntu/Linux Bash and static web interfaces.
- Each card maps to a registered project type and a concrete, reviewable engineering brief.
- The catalogue explains the division between application orchestration, native runtime, language runners and desktop packaging.
- Beginner-friendly instructions lead into genuine programming and systems-engineering workflows; they do not turn UNFOLD into a no-code application builder.
- Build-ready starters receive trusted project/environment descriptors and an owner-downloadable registered-profile lock; generation-only tracks do not receive a false build-ready declaration.
- Reviewed community extensions remain the first contribution path.

**Remaining:** add project architecture manifests, language-specific starter repositories, clean-environment reproducibility checks, cross-OS toolchain matrices, progressive lessons, code review exercises and guided debugging labs.

**Acceptance:** a learner or experienced developer can select a supported profile, inspect the toolchain constraints, create a real source project, run the available verification steps and export a portable project without confusing generation with a successful build.



The proposed next-step ordering, native execution release gates, reproducible environment work and acceptance criteria are maintained in [Technical Recommendations and Engineering Priorities](TECHNICAL_RECOMMENDATIONS.md).
## M16 — Private Space and confidential work

**Status: product design only; no encrypted vault or hide-secret feature shipped**

- Preserve current owner-scoped project and workspace access.
- Design local-private, account-private, invite-only and public visibility as distinct server-enforced states.
- Keep credentials out of prompts, source files, ordinary logs and build containers.

**Remaining:** OS credential-manager integration, encrypted local data-at-rest strategy, managed cloud key lifecycle, explicit visibility permissions, share-link expiry/revocation, lock-on-idle, access audit history, retention/deletion policy and independent security review.

**Acceptance:** access tests cover read, search, preview, build, export, restore and delete paths; a hidden UI panel is never treated as access control.

## M17 — Community, collaboration and hackathons

**Status: product research and policy design only; no public social network or hackathon host shipped**

- Centre participation on useful projects, documentation, reproducible issues and peer review.
- Publish project pages only after explicit owner action.
- Plan supervised, moderated group activities before mixed-age public interaction.

**Remaining:** role-based collaboration, report/block/mute, moderation queue, appeals, age-appropriate defaults, mentor controls, event rules, judging rubric, conflict-of-interest handling, submission consent, anti-spam controls and region-specific safeguarding/privacy review.

**Acceptance:** no unrestricted direct messages or public location sharing for minors; reports reach a staffed moderation process; project visibility and event consent are explicit and reversible.

## M18 — Game-development and downloadable starter catalogue

**Status: planned; no game assets or game-engine runner is distributed from Learn & Build**

- Start with one small Godot starter project after its engine version and export workflow are reproducible.
- Record each asset's source, creator, licence, attribution, modification and redistribution rights, and checksum.
- Make downloadable bundles include a manifest, licence notices and file checksums.

**Remaining:** verify asset permissions, import/export on supported desktops, archive scanning, source provenance, project-size handling and a safe update/deprecation process. Unity and Unreal should wait until licensing and toolchain costs are understood.

**Acceptance:** every downloadable asset has a traceable redistribution grant; no third-party asset is included merely because it is publicly viewable.
