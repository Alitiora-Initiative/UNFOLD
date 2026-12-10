# UNFOLD architecture

## Runtime layers

UNFOLD is desktop-first systems software. Its local webview is the presentation surface inside the installable application; it is not the product boundary and does not replace the native engine.

1. **Tauri desktop host:** owns the application lifecycle, native window, bundled resources, local-service supervision and the least-privilege webview bridge.
2. **Rust native core:** owns versioned IPC, process supervision, PTY sessions, snapshots, shell execution and OS sandbox adapters.
3. **Python application engine:** validates requests and source, coordinates Materialize and Code Studio workflows, identity, model routing, persistence and project exports. It never executes generated source.
4. **Isolated Build & Verify worker:** uses Docker as the default execution boundary with fixed, reviewed language profiles and bounded resources. The optional native sandbox backend remains opt-in until separately certified.
5. **Local data and identity:** SQLite is the default single-user store; pooled PostgreSQL and Supabase Auth are optional shared-service integrations.
6. **Model gateway:** explicit Hugging Face Inference Providers route or a configured local llama.cpp server. Models assist with planning and source materialization; they do not grant themselves capabilities or bypass approval.
7. **Local renderer and optional preview:** allow-listed workspace UI, Code Studio, Engineering Lab and a restricted static-project preview. The renderer cannot select host executables or privileged filesystem paths.
8. **Native and polyglot toolchains:** C/C++, Rust, Go, .NET, Python, TypeScript/JavaScript and Solidity are separate, explicit runner profiles connected through versioned project and build contracts.

## Materialization

Prompt and optional source are bounded. Image signatures are checked; text and PDF extraction occurs in memory. Source is untrusted reference data. The model returns AppDocument; Pydantic validates it before persistence. The browser renderer uses allow-listed components and DOM text APIs, not arbitrary model HTML.

## Code Studio

Generated files are bounded and checked for safe paths, blocked directories, secret-like values, duplicate paths and total source size. Non-executing quality checks parse Python AST, JSON and TOML; require README and test/verification files; and reject obvious placeholders and empty files.

A project refinement asks the model for the complete revised source tree. A successful result passes the same validators and becomes the next immutable version. Restore copies a prior snapshot into a new version so intervening history is never overwritten. Every project/version query includes the authenticated owner key.

## Browser preview boundary

Static projects containing index.html may be previewed in an iframe with sandbox=allow-scripts, no allow-same-origin, and a restrictive CSP. The policy blocks network connections, external script/style/image fetches, nested frames, objects and form submissions. Local CSS and classic JavaScript files are inlined into the preview document. Module-based projects and backend services are not supported by this preview.

This browser frame is not a hardened OS/container sandbox. It is a restricted visual preview, not a security boundary for running arbitrary untrusted applications. Build, dependency installation, server startup and runtime tests must happen in a disposable server-side worker, never in FastAPI.

## Authentication and tenant ownership

Supabase Auth is the production identity provider. The backend verifies access-token signature, issuer, authenticated audience, expiry and role, then reads the verified subject claim. user_metadata, emails and caller-supplied owner IDs are not authorization inputs. Existing SQLite rows migrate to owner local; no automatic reassignment occurs.

Local development is single-user only. Production forces authentication and fails closed when Supabase settings are missing.

## Model routes

Hosted mode calls the base Qwen4 model through an explicitly selected Hugging Face provider route. The local Unsloth GGUF repository is a separate distribution served by llama.cpp on 127.0.0.1:8081. It is not itself a hosted Inference Providers endpoint. The UD-Q4_K_M quant is about 35.2 GB on disk and requires substantial memory.

## Rate limiting

The application includes an atomic Redis sorted-set/Lua sliding-window limiter keyed by action, authenticated owner and client IP when REDIS_URL is configured. The Redis key contains a SHA-256 digest rather than raw account/IP information. Redis access runs in a worker thread so request event loops are not blocked. If Redis is not configured, a bounded lock-protected in-process limiter is used. A configured Redis outage fails closed with HTTP 503; it does not silently switch to weaker local quotas. Production still needs an actual provisioned Redis service and monthly per-user budget enforcement.

## Integrity and failure rules

- Missing or unavailable inference returns an error; no fake production workspace is saved.
- Failed validation does not save a project version.
- Keyword fallback is labelled when embeddings are unavailable.
- Token presence does not mean hosted inference has been successfully probed.
- Local readiness requires llama.cpp health and model-list checks.


## PostgreSQL backend and transaction semantics

Set DATABASE_URL to a dedicated PostgreSQL connection string to switch all workspace, project, version and usage-ledger persistence from SQLite to PostgreSQL. A bounded Psycopg 3 connection pool is shared by the API process. SQLite remains the default when DATABASE_URL is blank. Do not run API instances with different DATABASE_URL values for the same tenant population.

The checked-in migrations/postgres scripts create the core tables and indexes, add the current owner/version/usage columns, and backfill version snapshots from existing PostgreSQL application and project records. The migration runner records applied versions and uses a transaction-scoped advisory lock so multiple application instances starting at the same time do not concurrently apply the same migration.

Project and workspace version updates use row-level locking on PostgreSQL to serialize version-number assignment. Monthly usage reservations use an advisory lock derived from the owner and UTC billing month before reading and inserting a reservation, preventing separate API processes from passing the same remaining monthly allowance concurrently. The SQLite backend uses its existing immediate write transaction.

A PostgreSQL deployment does not automatically import an existing SQLite file. A separate verified import/cutover process must be performed if local data needs to be preserved. Production still needs provider-specific backups, restore rehearsals, retention rules, connection-pool sizing based on the hosting/database limits, monitoring, and a managed service configuration with TLS.


## Build & Verify worker boundary

The API creates an immutable, owner-scoped build job in PostgreSQL. A separate worker host claims jobs using row-level queue locking and runs only a fixed verifier entrypoint in a disposable container. The generated project container has no network, no application credentials, a read-only source mount and root filesystem, no Linux capabilities, a non-root UID, and bounded CPU, memory, processes, output and wall-clock time. The worker host itself has Docker-daemon privileges and must be isolated; never mount its Docker socket into a generated project container or place the worker on the public API host.

The seven registered offline profiles cover Python/JavaScript, C17/C++20, Go 1.27, .NET 10, Rust 1.100, TypeScript 7.0.2/Node 26 and Solidity 0.8.39/Foundry 1.10.1. Third-party dependencies are deliberately restricted and unsupported manifests fail; React/JSX, service hosting, arbitrary package installation, RPC and transaction operations are not represented as supported builds.

Each job exposes a SHA-256 digest of its exact queued source JSON snapshot and a canonical `unfold.build-manifest` version 1. The manifest captures the project/version, per-file hashes and sizes, trusted runner profile, configured image reference and declared offline limitations. Before execution, the worker reconstructs the manifest from the immutable source row, verifies its digest and checks that the worker's configured runner reference still matches; partial, modified or drifted new-format jobs fail closed. Legacy jobs without a manifest retain a clearly labelled compatibility path. The Docker worker resolves a configured local image tag to an immutable image ID and runs that ID with `--pull=never`; missing images fail closed.

Completed jobs store a bounded, owner-scoped evidence object with the source digest, project version, runner profile, execution backend, worker attempt and bounded execution-policy information. `GET /api/build-jobs/{job_id}/download` returns a deterministic ZIP with the queued source, queue-time manifest, evidence, bounded logs, result summary and SHA-256 checksums, but no compiled binary outputs or signed attestation. The manifest/evidence are useful for integrity and audit correlation; they are not a full dependency lockfile, signed provenance, trusted timestamp, SBOM, reproducible-build attestation or proof against sandbox escape. The optional native core-daemon backend currently cannot report the content digest of its provisioned runner rootfs, so its evidence states that limitation explicitly.

## PostgreSQL Row Level Security

The checked-in migration 002 enables PostgreSQL Row Level Security on every application table, including the build queue and migration ledger. No public Data API policies are created. The application accesses the database through a trusted server-side connection and continues to include the authenticated owner in every application query; RLS is an additional public Data API boundary, not a replacement for application authorization. Production startup and the deployment preflight now require Supabase Auth configuration and can verify that all expected tables have RLS enabled. Use a server-side database role and never expose DATABASE_URL to the browser.


## Polyglot runner profiles

Build & Verify selects one of seven operator-approved profiles from validated
source paths and the optional closed-schema `unfold.project.toml` descriptor.
A project cannot choose an image, shell command, Docker argument, host mount,
network policy or arbitrary environment. The API validates and queues source;
the separate worker runs only the fixed verifier entrypoint. FastAPI never
executes generated source.

| Profile | Toolchain | Offline boundary |
|---|---|---|
| Default | Python 3.12, Node.js, HTML/CSS and Bash checks | Python AST/unittest, dependency-free Node tests, JSON/TOML, static HTML/CSS and explicit Bash tests under `tests/`; no arbitrary package installs |
| Native | Ubuntu 24.04, GCC/G++, CMake, Ninja and Make | C17/C++20 single-file or CMake/Make projects; no network packages |
| Go | Go 1.27 | Standard-library tests/builds; third-party modules and toolchain downloads disabled |
| .NET | .NET 10 LTS SDK | Package-free console projects; NuGet downloads and unreviewed package references disabled |
| Rust | Rust 1.100 | Cargo fmt/test/build/Clippy with approved pre-vendored SHA-2, SHA-3/Keccak, Ed25519 and zeroize crates; custom build scripts, workspaces and other dependencies refused |
| TypeScript | TypeScript 7.0.2 on Node.js 26 | Strict dependency-free `.ts` compilation/tests with Web Crypto; npm installs and JSX disabled |
| Solidity | Solidity 0.8.39 and Foundry 1.10.1 | Offline compilation and local-EVM tests; no external libraries, RPC, chain forks, deployment or broadcasts |

Docker remains the default. The privileged Docker worker must run on a dedicated
host separate from FastAPI. It resolves local runner images to immutable IDs
and uses `--pull=never`; missing images fail closed. A separate optional
Linux core-daemon worker requires registered rootfs images and delegated
cgroup-v2 controllers and has not replaced the Docker default.

A C/C++ multi-file project uses CMakeLists.txt or Makefile; CMake projects can
define CTest tests. The .NET profile runs one selected package-free console
project. Queue-time build manifests and completion evidence are owner-scoped
integrity records; they do not establish signed provenance, full dependency
reproducibility or sandbox certification. See [Build Worker](BUILD_WORKER.md)
and [Portable project environments](PROJECT_ENVIRONMENTS.md) for the exact
limits and operational requirements.

## Capability registry and extensions

`app/capabilities.py` is the trusted map of built-in runner profiles and command IDs. The API exposes a safe public view at `GET /api/capabilities`. A project can request a capability, but cannot create a new privileged operation or select an image.

The extension catalogue stores versioned declarative package manifests for commands, formulas, templates and system mechanics. The formula evaluator interprets a restricted AST; templates are validated and instantiated as owner-owned projects; the first command maps to the existing project build queue. System mechanics are definitions awaiting a separate event engine, not executable hooks.

## Controlled system evolution

The Capability Improvement Engine is documented in [SYSTEM_ORCHESTRATION.md](SYSTEM_ORCHESTRATION.md). The intended flow is evidence capture, source provenance, proposal, a separate Git branch, automated tests/security review, authorized human approval and staged rollout. External web content is research input, not trusted system instructions or code to execute.


## Build queue foreign-key index

Migration 004 adds a direct index on `build_jobs(project_id)` to support project deletion/cascade lookups and avoid an unindexed foreign-key scan. The worker queue's owner/status/queued/heartbeat indexes remain separate because they support different query shapes.


## Public database access boundary

The application schema is private to the trusted FastAPI/worker database connection. Migration 005 revokes table, sequence, function and schema privileges from `anon`, `authenticated` and `PUBLIC`, and revokes default object grants for future migrations under the application database role. RLS is enabled as defence in depth. The browser uses Supabase Auth only and does not query application tables through PostgREST. Preflight and PostgreSQL CI verify that untrusted roles have no table grants. Migration 008 adds the bounded `build_jobs.evidence_json` field used for completion evidence without changing owner scoping or exposing application tables to browser roles.
