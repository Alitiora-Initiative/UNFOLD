# UNFOLD technical recommendations and engineering priorities

**Status:** engineering recommendations, not a statement that these features have shipped  
**Last reviewed:** 8 December 2026  
**Product boundary:** UNFOLD remains a cross-platform systems engineering workbench.

This document translates the current architecture, known release gates and external developer research into a practical sequence of engineering work. The order deliberately favours reliable native systems infrastructure over feature count.

## 1. Product position

UNFOLD should help developers understand, assemble, build, execute, inspect, verify and export real software systems across Windows, macOS and Linux. Its differentiator should be the connection between:

1. a versioned project and environment description;
2. language toolchains and operating-system capabilities;
3. a shared native process/terminal/runtime layer;
4. isolated, policy-controlled execution;
5. repeatable verification and auditable outputs; and
6. portable project history and release artifacts.

Do not position UNFOLD as a replacement for every editor, IDE, cloud platform, game engine, terminal, CI provider or AI coding assistant. Interoperate with those tools. Build the systems workbench underneath and around them.

### Evidence informing the priorities

- The [Stack Overflow 2025 Developer Survey](https://survey.stackoverflow.co/2025/) ranks security/privacy concerns first, pricing second, better alternatives third, and poor usability fourth among reasons developers reject a technology. The survey also reports that 66% are frustrated by AI output that is almost right and 45% by debugging AI-generated code. This supports a privacy-first, verifiable product rather than an AI-first wrapper. The survey is broad but self-selected; it is a directional signal, not a perfect census.
- The [2025 Go Developer Survey](https://go.dev/blog/survey2025) reports that respondents most often develop on macOS (60%) or Linux (58%) and deploy to Linux-based systems, including containers (96%). This supports a credible Unix/Linux toolchain and cross-platform parity while retaining Windows as a first-class desktop target. These are Go-ecosystem respondents, not all developers.
- [Coder's current documentation](https://coder.com/docs/) describes a self-hosted workspace platform with Terraform templates, approved images and resource policies, Windows/Linux/macOS, multiple IDEs and automatic idle shutdown. UNFOLD should not copy a cloud workspace control plane prematurely. It should provide a complementary local-first engineering workflow and exchange standard project/environment definitions with other tools.
- [Docker's reproducible-build guidance](https://docs.docker.com/build/building/reproducible-builds/) calls for pinned inputs and deterministic commands. Docker also explains that tags can move and that digest pinning gives an immutable image reference in its [build best practices](https://docs.docker.com/build/building/best-practices/).
- The [Nix reproducible-build documentation](https://reproducible.nixos.org/) explicitly warns that deterministic dependency references and sandboxing are not sufficient on their own: timestamps and other nondeterminism can still affect outputs. UNFOLD must distinguish an isolated build, a repeatable build and a verified bit-for-bit reproducible build.

## 2. Priority roadmap

### Platform research review — 10 December 2026

This review compares the current native execution design with current first-party OS/runtime documentation. It informs implementation and test priorities; it is not a security certification.

- **macOS Seatbelt:** Apple's shipped `sandbox-exec` command is deprecated and the Sandbox Profile Language is not publicly documented as a stable third-party API. The current engineering reference from OpenAI's Codex sandbox implementation (18 November 2026) still uses Seatbelt through `sandbox-exec`, which confirms that it remains a practical compatibility layer, not that Apple guarantees it as a stable public interface. Keep Seatbelt behind the platform adapter, test the exact policy on each supported macOS runner, and isolate policy generation from PTY/process lifecycle code. Do not silently substitute an unsandboxed process. Current Darwin limits cover CPU time, file size and open descriptors; they do **not** provide a reliable per-job memory or process-count ceiling. References: [Inside the Codex sandbox](https://openai.com/index/inside-the-codex-sandbox/) and [Apple Containerization discussion of sandbox-exec deprecation](https://github.com/apple/containerization/issues/737).

- **Windows AppContainer:** Windows checks the normal user/group permissions and the AppContainer package/capability SID permissions together. Mandatory Integrity Control is a second, separate check: a Low-integrity child cannot write to a Medium-integrity object even where its DACL appears to allow the write. Microsoft documents the profile-specific `LocalAppData` path under `...\\Packages\\<profile>\\AC`, and exposes it through `GetAppContainerFolderPath`. The new host probe now reports `whoami /all`, environment paths and the ACLs on the staged workspace and its parent when a write fails. Use those real-host results to determine which ancestor/ACE or integrity label is missing; do not grant broad access to the host TEMP tree, enable extra token privileges or lower the integrity of the contributor's original workspace. References: [Launch an AppContainer](https://learn.microsoft.com/windows/win32/secauthz/implementing-an-appcontainer), [GetAppContainerFolderPath](https://learn.microsoft.com/windows/win32/api/userenv/nf-userenv-getappcontainerfolderpath), and [Mandatory Integrity Control](https://learn.microsoft.com/windows/win32/secauthz/mandatory-integrity-control).

- **Linux cgroup v2:** A child controller is available only when supported and exposed in the parent's `cgroup.controllers`; it must be enabled through `cgroup.subtree_control` and delegated top-down. A non-root parent cannot both contain processes and distribute domain resources to child cgroups (the no-internal-process rule). Keep the current dedicated empty delegated subtree design, and make readiness prove the required controllers are actually available and enabled before creating jobs. A directory that merely exists is not evidence of resource enforcement. Reference: [Linux kernel cgroup v2 documentation](https://docs.kernel.org/admin-guide/cgroup-v2.html).

- **PTY streaming and recovery:** Tauri recommends Channels for ordered, high-volume Rust-to-frontend streams such as process output. Keep terminal output on bounded channels and explicit acknowledgements rather than switching it to an unbounded event queue. xterm.js's Serialize addon captures terminal-buffer content for restoration; it does not preserve a live operating-system process. UNFOLD's current reload-only reconnection and process termination on desktop exit is the honest lifecycle contract. References: [Tauri Channels](https://v2.tauri.app/develop/calling-frontend/) and [xterm.js](https://github.com/xtermjs/xterm.js/).

**Current host evidence on the last completed matrix (commit `544a726`):** Linux native algorithm/core tests and the real Linux sandbox/PTY smoke passed. macOS shared-core compilation and the real Seatbelt sandbox/PTY smoke passed. Windows shared-core compilation passed and the AppContainer command probe successfully wrote/read its marker and copied it back from the profile-owned workspace; the subsequent ConPTY handshake timed out before the final `UNFOLD_PTY_OK` marker. The current branch quotes the delayed-expansion input comparison and corrects the macOS desktop Rust formatting. General Linux/desktop CI and packaging workflows are now pinned to Ubuntu 24.04, macOS 15 and Windows Server 2022 (as applicable), after a moving `ubuntu-latest` image advanced to Ubuntu 26.04 and no longer supplied the required Tauri WebKit development packages. Fresh CI is re-running the host tests on the pinned images. A host smoke pass is not adversarial security certification, and the Windows PTY issue remains open until a complete handshake passes.

### P0 — prove and finish the native execution foundation

**Goal:** desktop lifecycle and execution safety should be dependable before expanding the desktop feature surface.

1. **Harden and certify the delivered Tauri-to-daemon PTY terminal.**
   - **Implemented:** xterm.js 6 with Fit and Serialize addons renders VT control sequences locally; the committed `package-lock.json` pins the complete npm dependency graph, and CI plus release packaging use `npm ci` to build the bundle and stylesheet without a runtime CDN. The PTY advertises `xterm-256color` and true-colour environment settings.
   - **Implemented:** the host chooses the platform shell and managed workspace; the renderer cannot choose an executable or host path. PTY input, paste, resize, interrupt, close and output use bounded Tauri channels and queues. Each session has a 32 MiB cumulative output cap; exceeding it terminates the child.
   - **Implemented:** a 2 MiB native output replay ring, monotonically sequenced output acknowledgements and a serialized local screen allow a renderer reload to reattach to the still-running desktop PTY. Broadcast-queue lag first recovers chunks still present in the replay ring; only genuinely evicted non-empty output creates a lost-history notice. Empty frames advance the authoritative sequence without creating a false gap, and a corrupt renderer cursor ahead of the native session is clamped to the latest native sequence. A desktop process restart deliberately terminates the PTY and preserves only the last local transcript; it does not pretend the shell process survived.
   - **Implemented:** inherited PTY children create a session and claim the PTY as their controlling terminal. Linux provisions a 5:0 `/dev/tty` character device and mounts a private `devpts` instance for interactive sessions. The non-interactive Build & Verify capture path does not receive a PTY device namespace.
   - **Verification wired:** the native CI workflow invokes the sandbox/PTY host probe on Ubuntu 24.04, macOS 15 and Windows Server 2022. On the last completed matrix (commit `544a726`), Linux sandbox/PTY smoke passed; macOS sandbox/PTY smoke passed; Windows AppContainer write/read/copy-back passed, but the subsequent ConPTY input/output handshake timed out before `UNFOLD_PTY_OK`. The current branch is re-running the Windows PTY after fixing the delayed-expansion comparison and re-running the macOS formatter after formatting its Windows data-directory ACL code. Windows uses the profile-owned LocalAppData `AC` directory and `CreateProcessW`/`PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES`; file transfer rejects reparse points/special files and is bounded with rollback on copy-back failure. The child receives only explicit standard-stream handles through `PROC_THREAD_ATTRIBUTE_HANDLE_LIST`. macOS stores its Seatbelt profile inside `.unfold-tmp` and does not attempt the unsupported `RLIMIT_DATA` request. It explicitly does not enforce a per-job memory or process-count ceiling. Do not claim full sandbox security certification from host smoke tests; do not describe macOS execution as memory-quota isolated.
   - Stress-test slow renderers, dropped acknowledgements, replay gaps, disconnects, resize storms, noisy child processes, cancellation and forced shutdown. The bounded queues and output limit need adversarial fault-injection coverage.
   - Keep executable paths, workspace roots and resource limits validated by the native service. The UI must never bypass the sandbox launcher.

2. **Make runtime readiness explicit and multi-dimensional.**
   - Keep **ipc_ready** separate from **sandbox_ready**, **pty_ready**, **rootfs_ready** and **cgroup_ready**.
   - A successful Ping proves only that the daemon is alive and speaking the expected protocol.
   - The Python sidecar startup proof now uses a fresh challenge and HMAC-SHA256 response; the launch secret is not sent to the candidate listener. The Tauri remote capability matches only `http://127.0.0.1:43829/static/terminal.html`, is attached to the main window, and exposes seven PTY/core-status commands; other webview routes do not match it.
   - Monitor the sidecar after launch and terminate the desktop if the trusted backend exits; do not leave the fixed origin available for a replacement process.
   - Return structured diagnostic codes with remediation steps. A missing runner rootfs, delegated cgroup, platform policy or sidecar must be visible and fail closed.
   - Never silently substitute an unsandboxed host subprocess.

3. **Complete native execution certification on real hosts.**
   - Linux: test in a dedicated VM/host with cgroup v2 delegation, real profile rootfs images, namespace isolation, mount restrictions, seccomp, UID/GID drop, network denial and process-tree cleanup.
   - Windows: test AppContainer package-SID creation, `CreateProcessW` security-capability attributes, explicit inherited-handle lists, Job Object limits, pipe ACLs, child-process cleanup, profile-owned workspace staging/copy-back and filesystem/network boundaries on supported Windows versions.
   - macOS: test Seatbelt policy behaviour, filesystem/network denial, process termination and supported OS releases.
   - Create adversarial test cases for path traversal, symlinks, environment leakage, inherited descriptors/handles, process forks, resource exhaustion and shutdown races.
   - Publish the host, OS version, kernel/runtime, tested profile, test suite version and limitations for every certification result.

4. **Complete packaged desktop lifecycle testing.**
   - Exercise clean install, first launch, missing/corrupt sidecar, upgrade, rollback, uninstall, interrupted shutdown and stale socket/pipe recovery.
   - **Local data permission increment implemented:** Unix AppData is mode 0700 and SQLite/WAL/SHM files are mode 0600; desktop mode rejects symlinked database and sidecar paths. Windows checks reparse-point components but still relies on the inherited user-profile DACL. This is file-permission hardening, not encryption.
   - **Integrity increment implemented:** desktop packaging generates a source-commit-bound release manifest and complete SHA-256 checksum file; a standalone verifier validates schema, package inventory, paths, sizes and hashes, and CI runs it before uploading artifacts. This proves integrity only, not publisher identity.
   - Sign installers and binaries; add macOS notarization; publish SBOMs and signed update metadata.
   - Test update signature verification before replacing any executable. Do not allow an update channel to change the daemon independently of its IPC protocol compatibility contract.

**Exit criteria:** general/native CI and offline terminal-asset tests pass; the three host PTY smoke jobs pass on their named runner images; adversarial sandbox suites pass for each claimed platform/profile; no silent host-execution fallback; signed installers install and uninstall cleanly; VT compatibility and terminal session/flow-control tests pass. A smoke pass is not a security certification. A working console or compile-only job is not a sandbox certification.

### P1 — make project environments portable and reproducible

**Goal:** a project checked out on another supported machine should resolve to the same declared toolchain and inputs, with clear evidence when it cannot.

1. **First increment implemented:** optional versioned `unfold.project.toml` v1 validates saved project identity, registered runner profile, the current `linux-x86_64` target and the fixed registered-profile dependency policy. Unknown fields, user commands, arbitrary images, mounts, secrets and network settings are rejected. Extend this contract later with explicit source roots, OS/architecture matrix and policy-version references only when those fields are enforced end to end.
2. **First increment implemented:** `unfold.environment.lock` is derived from the descriptor and trusted runner registry, can be downloaded by the project owner, may be committed as `unfold.environment.lock.json` and is revalidated against the registry at build time. It currently locks the profile/reference and offline policy; the worker resolves the local image ID at execution time. Full compiler/package versions, OCI digest resolution at queue time, package lockfiles and system dependency checksums remain future work.
3. Build adapters rather than invent a closed ecosystem:
   - import/export Dev Container configuration (**devcontainer.json**);
   - understand Dockerfile and Compose references;
   - recognise existing ecosystem lockfiles (**Cargo.lock**, **go.sum**, **packages.lock.json**, **uv.lock**/**poetry.lock**, npm/pnpm/yarn lockfiles and Foundry/Solidity configuration);
   - support Nix **flake.nix** / **flake.lock** as an optional advanced environment path.
4. Resolve mutable tags to immutable digests at lock time. Keep update workflows that propose refreshed dependencies instead of silently changing locked environments.
5. **Partially implemented:** queue-time build manifests now bind the exact source snapshot and optional environment-lock digest/document to the project version and trusted runner reference. Worker evidence records the local Docker image ID when available. Add explicit policy versions, toolchain version inventory, output/artifact digests and signed provenance at the publishing boundary.
6. Make claims precise:
   - **isolated:** the build ran within the named execution boundary;
   - **locked:** declared dependencies/toolchain references resolved from the committed lock data;
   - **repeatable:** repeated builds produced equivalent declared outputs under documented conditions;
   - **reproducible:** independent builds produced byte-identical outputs and this was checked.
7. Start with C/C++, Rust, Go, Python, .NET, TypeScript and Solidity because these are already named in the current product. Do not add another catalogue language until its build profile, fixtures, offline dependencies and tests exist.

**Exit criteria:** a project can be opened on a second machine or clean CI runner and show the exact resolved environment; unpinned or unavailable dependencies are explicit; output provenance is retained with each build.

### P1 — turn Build & Verify into a trustworthy evidence system

**Goal:** every completed run should explain what was built, how, under which policy, and what was produced.

- Use one validated build-plan model across Code Studio, the worker and the native daemon. User source must not choose arbitrary images, shell launchers, mounts, credentials, networks or host paths.
- Add machine-readable run records: queued/started/completed state, immutable input version, toolchain identity, profile, resource policy, exit status, bounded logs, artifact list, source digest and environment digest.
- Sign or attest artifacts and their provenance at the publishing boundary. Keep build logs and artifacts separate from the mutable project workspace.
- Add offline profile tests for dependency availability and ensure that a build does not pull images or packages at job time unless an explicit, policy-controlled network phase is configured.
- Add cache keys based on source + lockfile + toolchain/image digest + policy version. Never reuse a cache entry across owners or policy boundaries.
- Add explicit resource and storage controls: CPU, memory, process count, open files, wall time, disk quota, output/log size and artifact retention.
- Treat cancellation, lease expiry, daemon restart and worker crash as normal states with a documented recovery path.

**Exit criteria:** users can reproduce the reason a build passed or failed from its recorded inputs and logs; a cache cannot cross owner or policy boundaries; every artifact has source and environment provenance.

### P1 — security, secrets and update supply chain

**Goal:** prevent an engineering workstation from leaking developer credentials or turning user code into host-level control.

- Keep process environments allowlisted per service; do not inherit all desktop/API process variables into runners.
- Introduce a secret broker with per-project/per-run capabilities, expiry and least privilege. Inject secrets only for steps that require them; never write them into project files, snapshots, build logs or environment-lock manifests.
- Add a threat model for the Tauri renderer, local API, Unix socket, Windows named pipe, worker, Docker daemon, native daemon, build runner, artifact store and update mechanism.
- Document that per-user local IPC prevents accidental cross-user access but is not a boundary against malicious code already running as the same OS user. If a stronger boundary is needed, use a separate service identity and OS ACL/entitlement design with tested provisioning.
- Add dependency provenance, SBOM generation, vulnerability scanning, binary signing and signed release attestations.
- Add fuzzing/property tests for IPC frames, MessagePack request decoding, project/environment manifest parsing, archive extraction and path normalization.
- Keep network egress disabled by default. Any future package-fetch step must use a narrowly scoped, auditable proxy or prefetch phase with an explicit allowlist.

**Exit criteria:** secret-leak tests pass; each privilege transition has an explicit policy; release artifacts are signed and traceable to source and CI.

### P2 — build an engineer-facing daily workflow

**Goal:** make systems tasks inspectable without attempting to recreate every existing IDE.

- Complete real-host sandbox certification for the native PTY, and verify VT compatibility, bounded output handling and webview-reload recovery on all three desktop operating systems.
- Add a unified run panel for compile, test, lint, static analysis, sandbox diagnostics and artifact inspection.
- Add project health checks for missing compilers, incorrect target architecture, stale lockfiles, unavailable rootfs profiles, cgroup delegation and unsupported host features.
- Make logs searchable and link diagnostics to exact source files/line locations where the tool provides that information.
- Add keyboard-first navigation, accessible contrast/focus states and predictable workspace layout.
- Support importing an existing Git repository and exporting a clean, reproducible project bundle. Integrate with VS Code/JetBrains/editor workflows instead of trying to reproduce their full editing experience.
- Keep documentation close to the workflow: each language profile should explain prerequisites, build/test steps, sandbox constraints, common errors and verified examples.

**Exit criteria:** a developer can import a repository, inspect detected toolchains, open a terminal, run a verified build, review logs/artifacts and export the project without needing a separate manual process.

### P2 — education and systems labs as a first-class audience

**Goal:** attract learners through real engineering concepts, not toy app generators.

- Build guided labs for C memory/processes, C++ compilation/linking, Rust ownership and FFI, Go concurrency, .NET runtime, Python packaging, TypeScript/Web Crypto, Solidity tests, Linux namespaces/permissions and Docker image construction.
- Each lab should use a reviewed starter repository, a fixed environment lock, tests, expected outputs and safe resource/network limits.
- Provide progressive hints and explain compiler/runtime failures, but require the learner to run tests and inspect the result.
- Add safe security exercises for parsing, input validation, permissions and threat modelling. Do not provide real-world attack tooling or expose learners to unrestricted host execution.
- Let educators create and version lab packs, but keep assessment scripts and hidden tests outside the learner-writable workspace.

**Exit criteria:** labs run deterministically in supported profiles, are accessible to beginners and produce a verifiable completion record without turning UNFOLD into a generic classroom/LMS product.

### P3 — optional remote workspaces and community

**Goal:** expand reach only after the core runtime is trustworthy.

- Consider a self-hosted remote execution/workspace mode using the same project manifest, lockfile, build plan and policy model as local execution.
- Keep remote workspace provisioning as an adapter/control-plane layer, not a second independent execution architecture.
- Integrate GitHub pull requests, review, issue links and artifact releases.
- Add curated contributor challenges, classroom cohorts and hackathon starter packs only when there is a working build/evidence workflow.
- Do not build a standalone social feed, token economy or generic no-code marketplace as the next milestone.

**Exit criteria:** remote workspaces are ephemeral, policy-controlled, attributable to an owner, cost-limited and use the same project/environment identity as local runs.

### P3 — optional, evidence-grounded AI assistance

AI should reduce friction around the engineering workflow, not become the product identity.

- Start with codebase explanation, compiler/build-log diagnosis, documentation drafts, test suggestions, safe refactoring proposals and language/toolchain onboarding.
- Ground answers in the current project tree, manifest, lockfile, tool outputs and documentation. Show which evidence was used.
- Require explicit user approval before changing source, manifests, policy, secrets, commands or project dependencies.
- Run Build & Verify after accepted changes and show the exact tests that passed or failed.
- Provide a no-AI mode. Never make cloud inference a requirement for local project editing or offline builds.
- Do not label generated code secure, correct or production-ready without independent verification.

**Exit criteria:** AI suggestions are attributable, reviewable, reversible and verified by the same toolchain as hand-written changes.

## 3. Suggested delivery sequence

| Sequence | Engineering increment | Why now | What must be demonstrated |
|---|---|---|---|
| 1 | Stabilise daemon supervisor, shutdown and cross-platform CI | Prevent orphaned processes and broken desktop startup | CI passes; Linux IPC lifecycle smoke; Windows/macOS compile and host tests |
| 2 | Real-host sandbox certification | Execution is the most security-sensitive capability | Adversarial test reports per OS and runner profile |
| 3 | Real-host PTY sandbox and VT compatibility certification | Proves the delivered console works within the host security boundary | ANSI/VT, resize, back-pressure, replay gaps, disconnect and lifecycle tests on Linux, macOS and Windows |
| 4 | Versioned project manifest and environment lock | Makes projects portable and build plans explicit | Same project resolves consistently on a clean second host |
| 5 | Build evidence/provenance and artifact verification | Makes results trustworthy and auditable | Run records link immutable inputs to outputs |
| 6 | Security and supply-chain hardening | Protects users as capability and contributor count grows | Secret-leak, fuzz, signing, SBOM and egress tests |
| 7 | Systems learning labs and IDE integrations | Broadens adoption around the real engineering core | Public labs pass verified builds and onboarding reviews |
| 8 | Remote workspaces/community/AI add-ons | Adds reach after local foundation is proven | Reuses the same manifests, runner policies and evidence system |

Do not skip the host-certification gate to reach the terminal UI faster. A working PTY display is not proof that arbitrary commands are safely isolated.

## 4. Architecture rules to preserve

1. **One project identity:** UI, API, worker, daemon and export use the same project/version/environment identifiers.
2. **One trusted execution plan:** user source never chooses privileged runner settings.
3. **No silent fallback:** unavailable sandbox capabilities cause a clear failure, not host execution.
4. **Local-first:** basic project inspection/editing and supported builds should not require an AI provider or cloud workspace.
5. **Versioned contracts:** IPC, manifests, profile registries, runner images and artifact metadata have explicit versions.
6. **Evidence over labels:** “supported”, “isolated”, “repeatable” and “reproducible” must each have tests and a published definition.
7. **Security is a product feature:** secret boundaries, update signing, audit evidence and privacy are part of the core design.
8. **Interoperate, do not rebuild:** integrate with existing editors, Git workflows, Dev Containers, Docker, Nix and language-native package managers where appropriate.

## 5. Research sources

- [Stack Overflow Developer Survey 2025 — Work and technology rejection](https://survey.stackoverflow.co/2025/work) — privacy/security, price, usability and tool-friction signals.
- [Stack Overflow Developer Survey 2025 — AI](https://survey.stackoverflow.co/2025/ai) — adoption, sentiment and trust signals.
- [The Go Blog — Results from the 2025 Go Developer Survey](https://go.dev/blog/survey2025) — operating-system and deployment environment patterns for Go developers.
- [Coder documentation](https://coder.com/docs/) — current self-hosted workspace and IDE integration model; a reference for complementarity, not a target to clone.
- [Docker — Reproducible builds](https://docs.docker.com/build/building/reproducible-builds/) and [build best practices](https://docs.docker.com/build/building/best-practices/) — pinning inputs, image digests and immutable build references.
- [NixOS — Reproducible Builds](https://reproducible.nixos.org/) — independent rebuilds and the limits of sandboxing/locked dependencies alone.

Research interpretation should be revisited as the product gains real users. Survey respondents are not a substitute for direct user interviews, support-ticket analysis, telemetry with informed consent or observed build failures.
