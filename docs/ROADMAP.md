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

**Status: source generation, versioning, static preview, durable Build & Verify queue and constrained offline runner implemented; production worker activation pending**

- Source generation with path, size and secret checks.
- Non-executing Python AST, JSON and TOML checks.
- Required README and test/verification file.
- AI refinement and immutable project versions.
- Owner-scoped version listing and restore-as-new-version.
- Restricted browser preview for static HTML projects with classic local JS/CSS.

**Remaining:** activate the separate production worker; add reviewed, pinned dependency profiles for package-based Python and React/Vite projects; add browser-based application tests, approved runtime profiles and deployment approvals. Never run generated source inside FastAPI.

**Acceptance:** a real deployed API queues a saved project, a dedicated worker claims it, checks execute under the isolation profile, logs/status return to the owning user, and cancelled or failed jobs stop safely.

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
- The dedicated UNFOLD Supabase project has migrations 001 and 002 applied, creating the core tables and Build & Verify queue with RLS enabled on every public table.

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
