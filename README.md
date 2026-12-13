# UNFOLD

**A cross-platform systems engineering workbench.**

UNFOLD is desktop-first, open-source systems software for Windows, macOS and Linux. Its downloadable application connects native runtimes, source engineering, polyglot build and verification, operating-system capabilities and a controlled agent ecosystem. The local webview is the interface inside the software, not the product itself. UNFOLD is not a chatbot, generic no-code website builder or social network. Its purpose is to connect source material, project architecture, programming-language toolchains, operating-system capabilities, isolated execution, verification, version history and portable software exports.

## Original product mission

The engineering core is the product: the native host, Rust runtime, Python orchestration engine, sandboxed language toolchains, project history and build evidence are designed as one connected software environment. Online services and browser access are adapters, not dependencies for the identity of UNFOLD.

UNFOLD is a **portable software engineering and systems-development environment**. It brings together the mechanisms needed to create, inspect, build, test, preserve and distribute real software from one connected workspace.

The architecture combines:
- **Python / FastAPI** for application orchestration, project workflows, API boundaries and service integration.
- **Rust** for the shared native execution core, IPC, PTY sessions, snapshots, process lifecycle and platform sandbox adapters.
- **C and C++** for low-level native components, systems utilities and performance-sensitive modules.
- **Go and C# / .NET** for service and cross-platform application toolchains.
- **TypeScript and JavaScript** for interfaces, tooling and Web Crypto development.
- **Solidity** for smart-contract development and local-EVM testing.
- **Docker and Ubuntu/Linux** for reviewed build environments, execution profiles and Linux system mechanics.
- **Tauri 2** as the native desktop host for Windows, macOS and Linux.

These languages and components have distinct responsibilities; their presence does not imply that every runtime is directly linked into one process or that every toolchain is enabled on every host today.

UNFOLD serves systems developers, independent engineers, open-source contributors, security and cryptography learners, students, educators and technical makers. Beginner-friendly entry points should lead people into real engineering workflows rather than turn the product into a generic no-code app factory.

The differentiator is the connected engineering lifecycle: **understand → architect → materialize → inspect → build → verify → preserve → export**.

## Engineering Lab: language and systems tracks

Open [Engineering Lab](static/learn.html) from the workspace sidebar. It is the technical entry point for registered project types: C17, C++20, Rust, Go, C# / .NET 10, Python 3.12, TypeScript, Solidity, Ubuntu/Linux Bash and dependency-free web interfaces.

Each track opens Code Studio with a concrete source-project brief. The user reviews and submits the request, then inspects generated files, uses supported build checks when the isolated worker is operational, manages versions and exports a normal project ZIP. The catalogue distinguishes real runner profiles from future toolchain ideas; a starter card is not proof that a build or runtime test has succeeded.

The wider community vision—education, reviewed extensions, game tooling, hackathons and collaborative engineering—extends this systems foundation. It does not replace it. See [the engineering track guide](docs/LEARN_AND_BUILD.md).

For the next engineering milestones, release gates and research-backed improvements, see [Technical Recommendations and Engineering Priorities](docs/TECHNICAL_RECOMMENDATIONS.md). It prioritises native sandbox certification, desktop PTY integration, portable project environments, build provenance and security before optional remote-workspace or AI layers.

## Privacy and community direction

The roadmap includes explicit local/private, invite-only and public sharing choices; a separate protected place for credentials; downloadable project and build evidence; and an opt-in developer community for project discovery, learning, peer review and hackathons. These are product goals, not claims that a public community, encrypted cloud vault or hackathon platform is already live.

Private work must never become public through a default setting. Secrets must not be disguised as ordinary project files, placed in prompts or written to logs. Public sharing and collaboration must be explicit, revocable and subject to moderation. See [the product strategy and growth roadmap](docs/PRODUCT_STRATEGY_AND_GROWTH.md) for priorities, research and acceptance criteria.

The current application enforces owner-scoped access for saved work, but it does not yet provide an encrypted personal vault, per-project visibility controls, invite-based collaboration, public project publishing, direct messages or hackathon hosting. These are roadmap items, not live features. Do not store passwords, API tokens, private keys, recovery phrases or other secrets in prompts, uploaded source or generated files.

## Standalone desktop application

UNFOLD is being developed as installable Windows, macOS and Linux software.
The native desktop host and local-engine packaging foundation are in
[desktop/README.md](desktop/README.md) and
[docs/DESKTOP_PRODUCT_ARCHITECTURE.md](docs/DESKTOP_PRODUCT_ARCHITECTURE.md).
The Rust/Tauri host now starts the bundled Python engine and supervises the Rust
core daemon through versioned local IPC, including a nonce-checked health probe
and acknowledged shutdown. Both child services start with cleared, allowlisted environments; only the
Python sidecar receives explicitly supported model-provider settings. The daemon
cancels registered shell/build processes and terminates active PTY children
during shutdown. The desktop includes an xterm.js VT-compatible terminal backed by
the native PTY engine. It uses per-session Tauri streaming channels, bounded
output queues, a 32 MiB cumulative output budget and a 2 MiB replay window.
A webview reload restores its local transcript and reattaches to the still-
running shell; a desktop process restart deliberately terminates PTYs while
preserving the last local transcript. The loopback webview is pinned to port
43829; only the exact `/static/terminal.html` document receives the seven
native PTY/health commands through a least-privilege Tauri capability. A
challenge-response HMAC verifies the local API sidecar before the webview opens. Unix desktop data storage is restricted to an owner-only AppData directory (0700) and SQLite database/WAL/SHM files (0600); symlinked paths fail closed. Windows rejects reparse-point data paths and installs a protected per-user AppData DACL that grants access to Local System, Administrators and the directory owner while blocking inherited broad grants. Local SQLite is not yet encrypted at rest, and OS keyring integration remains a release gate.
This provides VT emulation, not a guarantee that every terminal application is
compatible, and it does not certify sandbox execution on a user's desktop. Desktop installer artifacts are not yet a signed public release: the packaging workflow builds per-host packages, generates a source-bound release manifest/checksum set and verifies that inventory before upload. A matching `desktop-v*` tag (for example, `desktop-v0.8.0`) now creates a **draft GitHub prerelease** only after Linux, Windows and macOS packages have been built, re-verified and wrapped as three uniquely named platform ZIPs. Extract a ZIP and verify its platform folder with `python scripts/verify_desktop_release.py --directory extracted/linux` (use `windows` or `macos` for the other packages); manual branch dispatches create CI artifacts only. The packages remain unsigned; code signing, macOS notarization, clean-machine installation, upgrade/uninstall tests, adversarial sandbox certification and signed auto-updates remain release gates. See [Desktop release verification](docs/DESKTOP_RELEASES.md).

## What works today

- **Interactive workspace materialization:** prompt and supported file ingestion into an allow-listed AppDocument schema. No arbitrary model-generated HTML is rendered in the workspace renderer. Each workspace has immutable snapshots, version history, and restore-as-new-version.
- **Code Studio:** creates bounded source projects with safe file paths, credential-pattern checks, Unicode-normalized and case-insensitive path collision checks, file/directory-prefix collision checks, static validation for Python, JSON and TOML, and README plus test/verification requirements.
- **AI project refinement:** requests a complete revised project and saves it as a new version.
- **Version history:** each saved project gets an immutable source snapshot; rollback creates a new version rather than deleting later history. Saved projects can be reopened, searched by metadata, downloaded, refined, and permanently deleted with their snapshots. ZIP downloads include a versioned export manifest and SHA-256 checksums for the source files; checksums are not digital signatures.
- **Portable source import:** an exported UNFOLD ZIP can be imported as a new owner-scoped project. The importer validates archive paths, entry types, UTF-8, the export manifest and full checksum coverage; actual decompressed entry bytes are bounded while streaming rather than trusting ZIP size metadata. Import does not restore old history or execute the source.
- **Browser preview:** classic-script static HTML projects with an index.html can be opened in a sandboxed iframe with no same-origin access and a restrictive CSP. This is not an OS/container sandbox and it does not support Vite/React module builds, Python servers, package installation, or arbitrary backend services.
- **Database backends:** SQLite for local single-user use, or pooled PostgreSQL selected with DATABASE_URL for shared deployments. PostgreSQL schema changes use versioned migrations and transaction-scoped advisory locks.
- **User identity and data ownership:** optional Supabase Auth integration. The backend verifies signed JWTs and scopes workspace, project, version, download and search access to the authenticated user.
- **Password recovery:** reset-email flow and authenticated password update using Supabase Auth.
- **Request and AI budgets:** configurable per-minute limits, optional shared Redis sliding windows, and per-owner monthly request/token reservations for all four model generation/refinement routes. The authenticated usage endpoint and sidebar show allowance and whether token totals are provider-reported or include estimates.
- **Hugging Face model routing:** hosted Qwen4 or an explicitly configured local llama.cpp/Unsloth GGUF route.
- **Automated CI:** pytest, dependency vulnerability scanning, Python security lint, Python compilation, JavaScript syntax, Docker image health checks, and local launcher shell syntax checks. General CI and Linux desktop builds use Ubuntu 24.04; the native sandbox/PTY matrix runs on Ubuntu 24.04, macOS 15 and Windows Server 2022. Desktop release builds use the same pinned OS generations so system package changes on a moving `*-latest` image cannot silently invalidate a build. Host smoke tests demonstrate execution on those runner images; they are not adversarial security certification.
- **Native desktop runtime:** the Tauri host supervises the bundled Rust core daemon and Python sidecar, exposes an xterm.js native PTY terminal with webview-reload recovery, and uses a pinned loopback origin with a challenge-response HMAC check before opening the webview. Remote Tauri IPC is limited to the main window and the seven terminal/core-status commands. This provides VT emulation but does not certify every terminal application or mean host sandbox execution has passed release certification.
- **Offline polyglot Build & Verify:** trusted Ubuntu containers support Python/JavaScript, C/C++, Go, .NET, Rust, TypeScript and Solidity profiles. The Rust profile covers approved SHA-2, Keccak/SHA-3, Ed25519 verification and zeroization crates; TypeScript exposes Node Web Crypto; Solidity uses a pinned compiler and Foundry local-EVM tests. Docker jobs run without network access, wallet secrets, RPC endpoints or transaction broadcasting. Each queued job exposes the SHA-256 of its exact immutable source snapshot; completed runs can include bounded evidence identifying the selected profile, backend and local Docker image ID. Successful Docker-backed builds can export selected compiled outputs in a separate capped artifact archive with per-file SHA-256 records; the build result ZIP includes the nested archive and validates it again at download time. The native core-daemon backend does not yet export artifacts. These hashes are integrity metadata, not a digital signature or an independent security certification.
  See [the cryptography development guide](docs/CRYPTO_DEVELOPMENT.md) for supported primitives and security boundaries.

Generated code is not executed by the FastAPI service. The application fails closed when a model is unavailable; it does not fabricate a saved result.

## Database configuration

SQLite remains the default for local development. For a shared deployment, set DATABASE_URL to a dedicated PostgreSQL database connection string, for example a provider-issued URL with sslmode=require. When DATABASE_URL is set, workspace, project, version and AI usage data all use PostgreSQL; local DATABASE_PATH and USAGE_DATABASE_PATH files are not used. A bounded connection pool is enabled by default and can be adjusted with DB_POOL_MAX_SIZE (default 10, maximum 40).

On application startup, UNFOLD applies versioned migrations under a PostgreSQL advisory lock. You can also apply them as a release step with:

    python -m scripts.migrate_database

The current migration creates the core workspace, project, version, embedding-cache and usage-ledger tables and backfills version snapshots from existing PostgreSQL rows. **It does not automatically copy a local SQLite database into PostgreSQL.** Back up the SQLite file and perform an explicit, verified data export/import before switching DATABASE_URL if you need to preserve existing local creations. Never point two environments at the same database without an intentional migration plan. PostgreSQL mode is covered by a real PostgreSQL 16 service in CI. The dedicated UNFOLD Supabase project has also had migrations 001 and 002 applied: the core workspace/project/version/usage schema and Build & Verify queue now exist, with RLS enabled on every public table and direct table/schema privileges revoked from public client roles. The API is not yet connected to that database; set DATABASE_URL on the API and worker hosts using a server-side TLS connection string before enabling shared persistence. Schema provisioning is not a production cutover: backups, restore rehearsal, and an explicit SQLite import remain outstanding.

## Run locally

Requirements: Python 3.12.x. Python 3.12 is the verified local, container and hosted baseline. See [Dependency Management](docs/DEPENDENCY_MANAGEMENT.md) for the locked environment and update process.

    python -m venv .venv
    # Windows PowerShell:
    .venv\Scripts\Activate.ps1
    # Linux/macOS:
    source .venv/bin/activate

    python -m pip install -r requirements.txt
    uvicorn app.main:app --reload

Open http://127.0.0.1:8000. Local mode is single-user only:

    APP_ENV=development
    AUTH_REQUIRED=false

Configure HF_TOKEN on the server to enable hosted inference. Copy .env.example as a starting point. The model token must never be put in browser JavaScript.

## Agent skills for contributors

UNFOLD includes a reproducible installer for the upstream Supabase and FastAPI agent skills. These add current, version-aware instructions for agents working in this repository; they do not replace or vendor either framework.

From the repository root, with Node.js/npm and `uvx` available:

    npx skills add supabase/agent-skills --all
    uvx library-skills install --skill fastapi --yes

Or use the helper script:

    ./scripts/install_agent_skills.sh

Windows PowerShell:

    .\scripts\install_agent_skills.ps1

FastAPI's skill is bundled with the installed FastAPI package, and `pyproject.toml` declares the `app.main:app` entrypoint so the tooling can find this application.

## Hugging Face inference

Default hosted route:

    Qwen/Qwen4-35B-A3B:featherless-ai

Endpoint:

    https://router.huggingface.co/v1/chat/completions

The model catalogue listed Featherless AI and Prime Intellect as live providers during the 2026-12-06 audit. Provider availability and pricing change, so confirm current details before use. To choose the alternative, explicitly set HF_MODEL, HF_CODE_MODEL and HF_VISION_MODEL to:

    Qwen/Qwen4-35B-A3B:primeintellect

UNFOLD does not silently switch providers. Real requests may incur provider charges. The CI smoke test is deliberately opt-in: use [hf-smoke] in a push commit message to run one short live inference call. Normal CI does not spend provider credits.

### Model roles

| Role | Default | Purpose |
|---|---|---|
| Materializer | Qwen4-35B-A3B via Featherless | Structured interactive workspaces |
| Code Studio | Qwen4-35B-A3B via Featherless | Source generation and refinement |
| Vision | Qwen4-35B-A3B via Featherless | Image-source interpretation |
| Embeddings | Qwen3-Embedding-0.6B via DeepInfra | Semantic search |
| Local alternative | Unsloth Qwen4 GGUF via llama.cpp | Local text/vision when hardware supports it |

### Local Unsloth GGUF

The repository unsloth/Qwen4-35B-A3B-GGUF is a model-file distribution, not a hosted Inference Providers endpoint. It must be served locally by llama.cpp.

Default quant: UD-Q4_K_M. The selected download is approximately 35.2 GB and needs roughly 24 GB memory according to Unsloth's published guidance. A typical low-memory laptop should use hosted inference instead.

Windows:

    powershell -ExecutionPolicy Bypass -File scripts/start-qwen4.ps1

Linux/macOS:

    chmod +x scripts/start-qwen4.sh
    ./scripts/start-qwen4.sh

The launcher binds to 127.0.0.1:8081. Do not expose an unauthenticated local model server to the public internet. After llama.cpp is ready, set LLM_PROVIDER=llama_cpp in the UNFOLD server environment.

## Supabase Auth and multi-user access

Authentication is optional only for local development. Production forces authentication even if AUTH_REQUIRED is accidentally set to false.

Create a **dedicated Supabase project for UNFOLD**; do not reuse another application's database without explicit approval. Enable Email authentication and confirmation. Configure Site URL and redirect allow-list. Google sign-in requires enabling Google in Supabase Auth and supplying the OAuth credentials from Google Cloud Console.

Set these variables on the deployed FastAPI host. The two Supabase values you added as GitHub organization secrets are read by the CI configuration check when this repository is permitted to access those secrets, but they must also be configured separately on the API deployment host. The publishable key is safe for the browser; keep HF_TOKEN server-side.

    APP_ENV=production
    SUPABASE_URL=https://YOUR_PROJECT_REF.supabase.co
    SUPABASE_PUBLISHABLE_KEY=sb_publishable_...
    AUTH_REQUIRED=true

The Supabase publishable key may be used by the browser. Never expose a secret or service-role key. GitHub Actions secrets are available to Actions only; deployed application hosts need their own HF_TOKEN and Supabase environment settings.

Backend auth verifies Supabase access-token signatures from the project's JWKS endpoint, issuer, authenticated audience, expiry and role. It derives ownership only from the trusted JWT subject. Existing local SQLite data is preserved under owner local; it is not automatically transferred to a new account.

See docs/SUPABASE_AUTH.md for the dashboard checklist. CI performs a read-only Supabase Auth settings check when the two Supabase organization secrets are available to this repository; it checks Email enablement, sign-ups and required email confirmation, but does not send email or create an account.

## Build & Verify

Code Studio's **Run isolated checks** action creates a durable PostgreSQL job from the exact saved project version. At queue time the API stores a canonical `unfold.build-manifest` (format version 1) with the project/version, exact source-snapshot SHA-256, per-file hashes/sizes, selected trusted runner profile, configured image reference and profile limitations. The API exposes the manifest and its SHA-256 beside the job state. Before running a new-format job, the worker reconstructs the manifest from the immutable source, verifies the canonical digest and runner fields, and requires its configured image reference to match the queue-time value. Any mismatch fails closed. Older unmanifested jobs use a clearly labelled legacy path. The separate worker claims jobs transactionally and runs only a fixed verifier entrypoint. FastAPI never executes generated source. Projects can also include the closed-schema `unfold.project.toml` descriptor for their saved project identity, registered runner, `linux-x86_64` target and offline dependency policy. The build manifest then carries a derived `unfold.environment.lock` document and hashes; an optional committed `unfold.environment.lock.json` must match the trusted descriptor/registry exactly. Download a lock without running a build through `GET /api/projects/{project_id}/environment-lock`. The worker reconstructs and validates the lock before execution. This is a trusted runner-reference lock, not a complete package lock or bit-for-bit reproducibility claim; see [Portable project environments](docs/PROJECT_ENVIRONMENTS.md).

The seven trusted offline profiles cover Python/JavaScript, C17/C++20, Go 1.27, .NET 10, Rust, TypeScript and Solidity/Foundry. They deliberately reject unsupported external packages and remote imports instead of silently skipping dependency installation. React/JSX, arbitrary Python packages, external Cargo crates, external Solidity libraries, service hosting, chain RPC, wallet signing and transaction broadcasting are not enabled by these profiles.

For the Docker backend, the worker first inspects the configured local runner image and records its immutable Docker image ID. It starts the container by that image ID with `--pull=never`; a missing image fails closed rather than pulling a mutable tag during a customer build. Completed build evidence includes the source snapshot hash, project version, runner profile, backend, image name/ID where available, worker attempt and bounded execution-policy metadata. The queue-time manifest describes the source and configured toolchain reference; it is not a full OS/package dependency lockfile. Evidence and manifests are owner-scoped and integrity-oriented, but they are **not signed**, do not prove the container resisted a malicious escape or that two hosts have identical toolchains, and are not a substitute for independent security testing. The optional native-daemon backend currently cannot report the provisioned rootfs image digest; the evidence record states this limitation rather than inventing one.

The durable queue requires server-side PostgreSQL. To activate the default Docker backend, set the same TLS-protected `DATABASE_URL` on the API and a separate dedicated Linux worker VM, build the seven reviewed images, then run the worker:

    docker build -f Dockerfile.build-runner -t unfold-build-runner:1 .
    docker build -f Dockerfile.build-runner-native -t unfold-build-runner-native:1 .
    docker build -f Dockerfile.build-runner-go -t unfold-build-runner-go:1 .
    docker build -f Dockerfile.build-runner-dotnet -t unfold-build-runner-dotnet:1 .
    docker build -f Dockerfile.build-runner-rust -t unfold-build-runner-rust:1 .
    docker build -f Dockerfile.build-runner-typescript -t unfold-build-runner-typescript:1 .
    docker build -f Dockerfile.build-runner-solidity -t unfold-build-runner-solidity:1 .
    python -m app.build_worker

A finished job can be downloaded with `GET /api/build-jobs/{job_id}/download`. The owner-only ZIP contains the immutable source snapshot, queue-time manifest, execution evidence (64 KiB bundle limit), a UTF-8-safe 24,000-byte log tail, a result summary and SHA-256 checksums. Successful Docker-backed builds can additionally include `artifacts/build-artifacts.zip`, a nested archive of runner-selected outputs with per-file digests. The output path is a 40 MiB `noexec` container tmpfs; the host copies it only after the build container stops and checks file/path limits, archive structure and checksums before storage. The archive is capped at 100 files, 16 MiB per file, 32 MiB expanded and 20 MiB compressed. The native core-daemon build backend does not yet persist compiled artifacts. Checksums detect content changes but are not a signed attestation; jobs still running cannot be downloaded.

See [docs/BUILD_WORKER.md](docs/BUILD_WORKER.md) for worker environment, local-image pinning, limits, evidence fields and host-hardening requirements, and [docs/PROJECT_ENVIRONMENTS.md](docs/PROJECT_ENVIRONMENTS.md) for the descriptor schema, lock download and current reproducibility limits.

Before production use, run the API migration preflight:

    python -m scripts.production_preflight --role api --apply-migrations

On the isolated worker VM, run:

    python -m scripts.production_preflight --role worker

The preflight verifies production Auth settings, PostgreSQL connectivity, every checked-in migration, RLS, configured Redis connectivity and the selected worker backend. Docker mode checks that all seven trusted local runner references resolve to immutable image IDs without pulling. Native core-daemon mode checks Linux, the live daemon IPC ping, all seven provisioned rootfs profiles and delegated cgroup-v2 controllers without requiring Docker. It does not run a customer build or perform a security certification. Both worker modes must run on a dedicated execution host separate from the public API. The Docker worker has Docker-daemon privileges; the native worker requires a delegated cgroup hierarchy and trusted rootfs images. The API returns HTTP 503 for build endpoints until PostgreSQL is configured; queued jobs do not pass until a real worker completes them.

## Request limits

The default process-local limits are:

| Action | Default requests per user and IP per minute | Environment variable |
|---|---:|---|
| Workspace materialization | 5 | UNFOLD_MATERIALIZE_RPM |
| Code generation | 3 | UNFOLD_CODE_GENERATE_RPM |
| Code refinement | 10 | UNFOLD_CODE_REFINE_RPM |
| Search | 60 | UNFOLD_SEARCH_RPM |

With REDIS_URL configured, UNFOLD uses an atomic Redis sorted-set sliding window shared across API workers and instances. Without REDIS_URL, it uses a bounded in-memory limiter for local/single-process deployments. If configured Redis is unavailable, costly requests fail closed with HTTP 503. The separate monthly ledger defaults to 120 model requests and 300,000 tokens per owner per UTC month. Set UNFOLD_MONTHLY_MAX_REQUESTS or UNFOLD_MONTHLY_MAX_TOKENS to 0 only when that cap is deliberately disabled. The ledger uses the same SQLite file by default and is therefore single-instance only until it is migrated with application data to managed Postgres. It does not calculate dollars; exact cost reporting needs provider pricing and invoice reconciliation.

## Configure

| Variable | Purpose | Default |
|---|---|---|
| HF_TOKEN | Server-side Hugging Face token | unset |
| LLM_PROVIDER | Model route | hf_router |
| HF_MODEL | Materializer model | Qwen/Qwen4-35B-A3B:featherless-ai |
| HF_CODE_MODEL | Code Studio model | Qwen/Qwen4-35B-A3B:featherless-ai |
| HF_VISION_MODEL | Vision model | Qwen/Qwen4-35B-A3B:featherless-ai |
| HF_EMBEDDING_MODEL | Embeddings model | Qwen/Qwen3-Embedding-0.6B:deepinfra |
| APP_ENV | deployment mode | development |
| AUTH_REQUIRED | explicit auth toggle outside production | false |
| SUPABASE_URL | Supabase project URL | unset |
| SUPABASE_PUBLISHABLE_KEY | Supabase publishable key | unset |
| DATABASE_URL | optional pooled PostgreSQL connection; overrides SQLite when set | unset (SQLite) |
| DB_POOL_MAX_SIZE | maximum PostgreSQL connection-pool size | 10 |
| DATABASE_PATH | SQLite database path when DATABASE_URL is blank | data/unfold.sqlite3 |
| UNFOLD_MATERIALIZE_RPM | materialization limit per minute | 5 |
| UNFOLD_CODE_GENERATE_RPM | code generation limit per minute | 3 |
| UNFOLD_CODE_REFINE_RPM | code refinement limit per minute | 10 |
| UNFOLD_SEARCH_RPM | search limit per minute | 60 |
| UNFOLD_BUILD_RPM | build queue requests per minute | 3 |
| UNFOLD_BUILD_TIMEOUT_SECONDS | maximum isolated build duration | 90 |
| UNFOLD_BUILD_RUNNER_IMAGE | isolated runner image tag | unfold-build-runner:1 |
| UNFOLD_MONTHLY_MAX_REQUESTS | monthly model request ceiling per owner | 120 |
| UNFOLD_MONTHLY_MAX_TOKENS | monthly token ceiling per owner | 300000 |
| USAGE_DATABASE_PATH | optional separate usage-ledger SQLite path | unset (shares DATABASE_PATH) |
| REDIS_URL | optional shared rate-limit Redis connection | unset (local limiter) |

## Supported inputs

- Prompt only.
- TXT and Markdown.
- CSV (bounded row/column extraction).
- JSON.
- Selectable-text PDF. Scanned PDFs need OCR and are not silently treated as readable.
- PNG, JPEG and WEBP (5 MB upload cap, file signature checked).

## API

- GET /api/health — process liveness and selected database backend.
- GET /api/ready — database readiness; returns HTTP 503 when the selected database is unavailable.
- GET /api/usage/me — authenticated account's monthly AI request/token allowance and safe usage summary.
- GET /api/config — safe runtime model and auth configuration.
- GET /api/models/health — model status.
- GET /api/apps — list the signed-in owner's workspaces.
- POST /api/materialize — create a workspace.
- GET /api/apps/{id} — retrieve a workspace.
- POST /api/apps/{id}/refine — refine a workspace.
- DELETE /api/apps/{id} — delete a workspace.
- GET /api/search?q=... — semantic or keyword search scoped to the owner.
- POST /api/projects/generate — create a source project.
- POST /api/projects/import — validate an exported UNFOLD ZIP and create a new owner-scoped project from its source snapshot.
- POST /api/projects/{id}/refine — refine and create a new project version.
- GET /api/projects/{id}/versions — list project versions.
- POST /api/projects/{id}/build — queue isolated checks for the current immutable snapshot (PostgreSQL only).
- GET /api/projects/{id}/builds — latest build jobs for a project.
- GET /api/build-jobs/{id} — owner-scoped job status and bounded logs.
- GET /api/build-jobs/{id}/download — owner-scoped source, manifest, evidence and checksum result bundle after completion.
- POST /api/build-jobs/{id}/cancel — cancel a queued job or signal a running worker.
- POST /api/projects/{id}/restore/{version_number} — restore an old snapshot as a new version.
- GET /api/projects/{id}/download — download current source as ZIP.
- DELETE /api/projects/{id} — delete the project and all of its saved versions, scoped to its owner.

## Checks

    python -m pip install -r requirements.txt
    python -m pip install -r requirements-dev.txt
    python -m pytest -q
    python -m compileall -q app tests scripts
    node --check static/app.js
    bash -n scripts/start-qwen4.sh
    bash -n scripts/install_agent_skills.sh

GitHub Actions runs unit tests, compilation, browser JavaScript syntax and local launcher shell syntax. The read-only Supabase Email Auth settings check runs when the two Supabase organization secrets are available to this repository. The live HF request is opt-in through a `[hf-smoke]` push marker or a manual workflow dispatch and may consume provider credits.

## Release gates that remain

UNFOLD has owner-scoped SQLite storage for local development and an optional pooled PostgreSQL backend with versioned schema migrations for shared deployments, signed-token auth, request throttling and a restricted browser preview. It is **not yet a public, production-ready multi-tenant SaaS**. Before opening it to untrusted public traffic:

1. Configure and test the dedicated Supabase project on the real deployed domain.
2. Configure the server-side DATABASE_URL on the API and worker hosts, plan any needed SQLite-to-PostgreSQL import, and test backups, migrations, restore and tenant isolation.
3. Provision shared Redis and migrate monthly quota ledgers to managed Postgres; add invoice-reconciled provider cost monitoring and abuse detection.
4. Deploy the separate disposable Build & Verify worker on a dedicated host; then add reviewed, pinned dependency profiles for package-based projects and backend runtime tests. Never execute untrusted generated source in the FastAPI process.
5. Add dependency scanning, SAST, stronger generated-source analysis and independent penetration testing.
6. Add OCR for scanned PDFs and broader document/media ingestion.
7. Test real model calls for every role/provider and instrument latency, cost, errors and token usage.

See docs/ARCHITECTURE.md, docs/SECURITY_AUDIT.md, docs/SUPABASE_AUTH.md, docs/BUILD_WORKER.md and docs/MODEL_OPERATIONS.md.


## Polyglot Build & Verify profiles

Code Studio and the isolated worker use seven registered runner profiles. The profile is selected from validated project paths/manifests; a project cannot choose an image or inject Docker arguments.

| Profile | Toolchain | Current boundary |
|---|---|---|
| Default | Python 3.12, Node.js and HTML/CSS checks | Python AST/unittest, dependency-free Node tests, JSON/TOML, HTML/CSS, and explicit Bash tests under `tests/` |
| Native | Ubuntu 24.04 LTS, GCC/G++, CMake, Ninja and Make | C17/C++20 single-file programs or multi-file C/C++ using CMake/Make; configured CTest and Make test targets |
| Go | Official Go 1.27 image | Standard-library projects with offline tests/builds; third-party modules and toolchain downloads disabled |
| .NET | Microsoft .NET 10 LTS SDK image | Package-free .NET console projects; NuGet dependencies/downloads disabled |
| Rust | Rust 1.100 with pre-vendored RustCrypto crates | Offline cargo fmt/test/build/Clippy for the approved SHA-2, SHA-3/Keccak, Ed25519 and zeroize crates |
| TypeScript | TypeScript 7.0.2 on Node.js 26 | Strict dependency-free .ts compilation and tests with built-in Web Crypto; no npm installs or JSX |
| Solidity | Solidity 0.8.39 and Foundry 1.10.1 | Offline local compilation and local-EVM tests; no RPC, chain forks, deployment or broadcasts |

Build each image on the dedicated worker host using the commands in [docs/BUILD_WORKER.md](docs/BUILD_WORKER.md). The worker resolves each configured tag to a local `sha256:` image ID, then runs that ID with `--pull=never`. A missing local image is an error, not permission to download one.

Each Docker project container has no network, no application secrets, a read-only source mount/root filesystem, dropped Linux capabilities, an unprivileged UID, bounded CPU/memory/process/output/time, a no-execute home tmpfs, and a separate bounded executable build tmpfs. Compiled programs run only in that disposable container. This does not make the privileged worker host itself sandboxed, and it does not make the recorded evidence a signature or a security certification.


## Developer Extension Lab

Open **Developer Extension Lab** in the workspace sidebar or visit `/static/extensions.html`. Contributors can save, submit, review and install versioned commands, formulas, Code Studio templates and declarative system mechanics.

The current command allow-list includes only `project.run_checks`, which queues the owner's source snapshot in Build & Verify. Formulas use a restricted numeric interpreter rather than Python `eval`. Templates create ordinary owner-scoped Code Studio projects. Mechanics are validated and stored but are not automatically executed yet.

See [docs/EXTENSION_ECOSYSTEM.md](docs/EXTENSION_ECOSYSTEM.md) for package schemas, lifecycle, API routes and contribution rules, and [docs/SYSTEM_ORCHESTRATION.md](docs/SYSTEM_ORCHESTRATION.md) for the end-to-end architecture and controlled self-improvement design.

## Orchestration capabilities

- `GET /api/capabilities` returns the non-secret, server-owned runner registry, project-stack map, extension kinds and allowed command IDs.
- The API validates saved project snapshots and queues immutable owner-scoped builds in PostgreSQL. It does not execute generated source.
- The worker selects one of seven registered profiles from validated paths and, where supplied, the closed-schema project descriptor. A project cannot choose a Docker image, shell command, mount, network policy or host path.
- Docker is the default isolated execution backend. It requires a dedicated worker host and local reviewed images, resolves each configured reference to a content-addressed image ID, and starts jobs with `--pull=never`. The optional Linux core-daemon backend requires separately provisioned rootfs profiles and delegated cgroup v2; it is not enabled by merely compiling the native binaries.
- Queue-time manifests bind a saved project version and source digest to the registered profile/reference. Completion evidence and deterministic source/evidence bundles are owner-scoped integrity records, not digital signatures, signed attestations or proof against sandbox escape.

The seven profiles and their deliberately restricted dependency models are documented in the [Polyglot Build & Verify table](#polyglot-build--verify-profiles) and [Build Worker guide](docs/BUILD_WORKER.md). Package-based Python, React/Vite, external Go modules, arbitrary Cargo crates, external Solidity libraries, wallet custody, chain RPC and transaction broadcasting are not part of the current offline profiles.


## Developer domain scaffolding

UNFOLD now includes a Python-native domain generator. From the repository root:

```bash
python scripts/generate-domain workspace_assets
```

The generator creates sixteen atomic Python modules for one new domain, plus the public `index.py` barrel, package initializer and domain README. It validates every generated Python file, rejects placeholder markers, enforces the 250-line ceiling and refuses to overwrite an existing package. Generated domains expose a registration hook for migrations, dispatcher commands, event listeners and health checks.

Shared contracts are in `app/core/result.py` and `app/core/domain_event_bus.py`. The bootstrap layer includes startup preflight, bounded shutdown coordination and an optional parent-process watchdog. Diagnostics can be run with:

```bash
python scripts/system-doctor.py
python scripts/run-supervised.py -- uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The watchdog is an optional process supervisor, not a replacement for a deployment platform's tested service manager. Configure only one restart supervisor for each process. The in-process event bus is not durable messaging; use a transactional outbox for effects that must survive a crash.

See [Phase 2 foundation](docs/PHASE2_FOUNDATION.md) and [engineering governance](AGENTS.md) for the current boundaries. The domain generator creates packages but does not automatically activate them until a runtime supplies migration, command, event and health registries.
