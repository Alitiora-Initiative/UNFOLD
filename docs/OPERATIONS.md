# UNFOLD Operations and Release Runbook

This document describes how to operate the current application without confusing repository code with configured infrastructure.

## 1. Environment profiles

### Local development

Use a private local machine, an isolated virtual environment, a persistent local data directory and a local-only bind address. The supported development defaults are:

    APP_ENV=development
    AUTH_REQUIRED=false
    DATABASE_PATH=data/unfold.sqlite3
    LLM_PROVIDER=hf_router

Keep HF_TOKEN in a local environment file that is excluded from Git. Never put it into static JavaScript, HTML, a prompt, a screenshot, a client download or a generated workspace. If no model token is configured, model generation should fail with a clear configuration error. The interface must not manufacture demo output to hide provider failure.

### Production

Production must use HTTPS, Supabase Auth, an explicitly configured Hugging Face or local model route, persistent storage and a request limiter appropriate to the number of instances. Production forces authentication even if AUTH_REQUIRED=false is mistakenly supplied. The public Supabase publishable key is not a service-role credential. Never put Supabase secret keys or a JWT signing secret in the browser.

Production requires the shared PostgreSQL backend configured with DATABASE_URL and TLS. SQLite remains for local development only. The dedicated UNFOLD Supabase schema has been provisioned, but provisioning alone does not connect a deployment: configure the trusted server-side DATABASE_URL on the API and worker hosts. Use REDIS_URL for shared rate limits before multi-instance scale. GitHub Actions secrets do not automatically become runtime host variables.

## 2. Monthly usage controls

The new usage ledger records an event before calling a model. It reserves the requested output-token ceiling plus a prompt-size estimate. The transaction uses a SQLite immediate write lock so another request cannot consume the same local remaining budget at the same time.

Environment variables:

| Setting | Default | Meaning |
|---|---:|---|
| UNFOLD_MONTHLY_MAX_REQUESTS | 120 | Maximum attempts per authenticated owner in a UTC calendar month |
| UNFOLD_MONTHLY_MAX_TOKENS | 300000 | Maximum reserved plus settled prompt/completion tokens for that owner in that month |
| USAGE_DATABASE_PATH | blank | Optional dedicated ledger path; blank shares DATABASE_PATH |

Set a limit to 0 only when deliberately disabling it. Do not use zero in a public launch configuration without another provider-level spending limit.

Provider-reported prompt and completion tokens are recorded if the provider supplies them. Missing usage metadata is replaced with an estimate and is not billed as exact. Image data URIs are excluded from the text estimate; multimodal token cost must come from the provider response. The ledger intentionally does not store prompt text, source files, generated source code, raw errors or credentials.

The sidebar meter refreshes when the user's creations are loaded. GET /api/usage/me returns the current user's own usage. It must remain protected by the same authenticated owner dependency used by the workspace APIs.

## 3. Model provider verification

A token being present is not proof that a model provider is ready. The current health endpoint can report configured_not_probed for a hosted route. Perform a deliberate, small test only after confirming the correct Hugging Face token permission, provider availability, model route, account billing and spending constraints.

Use one short materialization request and one small Code Studio request to verify the roles. Record the timestamp, configured model identifier, status code, provider route, returned token usage and latency. Do not write down or paste the access token. Avoid repeatedly pressing Generate when a provider returns an error; repeated requests may consume monthly request allowance or incur provider charges.

Use a [hf-smoke] commit marker only when an explicit, billable live inference check is intended. The normal CI path is designed not to spend model credits.

## 4. Authentication setup

Create a dedicated Supabase project for UNFOLD. Do not reuse a database or authentication project belonging to another application. Enable the intended sign-in methods, configure email confirmation, configure Google OAuth only after the OAuth client is created, and set the correct production Site URL and redirect allow-list. Add the Supabase project URL and publishable key to the hosting provider's runtime environment.

Test the complete journey on the real HTTPS hostname: signup, confirmation, email login, sign out, Google OAuth if enabled, refresh, expired-session handling, password reset, password update, and account separation. Use two independent accounts. Confirm that neither account can read, refine, delete, restore, download or search the other's records. A successful local test using AUTH_REQUIRED=false is not an authentication acceptance test.

## 5. Redis

When REDIS_URL is configured, the application uses the shared Redis sliding-window rate limiter. The Redis Lua script uses Redis server time to keep the window consistent across application servers. If the configured Redis service is unavailable, the request fails closed with HTTP 503. Do not silently switch a production deployment to an in-memory limiter after Redis failure.

Test Redis connectivity from the actual API runtime, not just from a development shell. Use private network connectivity, TLS when required by the service, limited credentials and a dedicated database or key prefix. Add alerts for repeated 503 rate-limit backend errors. Redis minute-level throttling and SQLite monthly token metering are separate systems; the latter must move to shared Postgres before scale-out.

## 6. Data lifecycle and support

Document how a user exports and deletes projects and workspaces. The current app provides project ZIP downloads and owner-scoped delete operations. Deletion removes the current project and its saved version snapshots. Confirm whether the product's privacy policy should define a short recovery period or irreversible deletion. Backups require a separate retention schedule so a deleted account does not remain indefinitely recoverable without a legal basis.

Before changing database schema, create a backup, record the exact schema version, apply one migration, run tests, verify row counts and test restore. Never edit production SQLite or Postgres tables manually without a migration record.

## 7. Incident checklist

For an inference failure, check provider health, token permission, billing or credit, selected model provider, route availability and provider status. Check usage metadata before asking a user to retry. For a 429, inspect the per-account usage period and limit; do not raise limits just to dismiss the error.

For an authentication incident, disable access only through the hosting/auth provider's documented controls, preserve relevant redacted diagnostics, rotate affected credentials, invalidate sessions as needed and verify recovery from a clean browser session. Never ask a user to paste an access token into a support ticket.

For data loss, stop writes, snapshot the database and storage volumes, identify the last known-good backup and run a controlled restore to a separate environment before replacing live data. For a suspected cross-tenant exposure, restrict the affected endpoints, preserve redacted audit evidence, inspect owner predicates and run the two-user isolation suite before reopening.

## 8. Release gate

Do not announce production readiness until all required production services are actually provisioned and verified. Required checks include managed Postgres, migrations, backups, restore rehearsal, shared Redis, per-account and global spend controls, live Supabase authentication, model-role smoke tests, isolated execution worker, logs and alerting, privacy and retention policy, and an independent security review. A green CI run is evidence for the code covered by that CI run; it is not proof that external services or a live deployment are ready.


## 9. PostgreSQL deployment and migrations

SQLite remains the default for local development. To use shared PostgreSQL storage, install the repository requirements and set DATABASE_URL to the dedicated database URL provided by the managed database service. Use the provider's TLS-required connection URL. Do not commit the URL to Git or expose it in browser code. DATABASE_URL overrides DATABASE_PATH and USAGE_DATABASE_PATH; the workspace, source projects, version snapshots and monthly usage ledger share the same PostgreSQL database.

The Psycopg connection pool defaults to a maximum size of 10. Set DB_POOL_MAX_SIZE only after checking the host concurrency, number of application replicas, database connection ceiling and any provider pooler. The sum of all application pool limits must stay below the provider's connection budget, leaving capacity for migrations, administrators, workers and monitoring. Transaction poolers should use the supported provider URL and must not depend on session-level state. UNFOLD disables automatic prepared statements in its pool configuration for compatibility with transaction pooling.

The application applies checked-in PostgreSQL migrations during startup. For controlled releases, the migration can be applied explicitly as a release step with:

    python -m scripts.migrate_database

Migrations are transactionally protected by a PostgreSQL advisory lock and tracked in schema_migrations. Do not edit schema manually in production. Add a new numbered SQL file for each schema change and test upgrades from the previous version.

**Important:** setting DATABASE_URL does not copy records from an existing SQLite file. Before switching a live deployment, make a SQLite backup, create an export/import plan that preserves owner IDs and version history, validate source and target row counts, verify representative records for every owner, and test restore. The first PostgreSQL migration creates the application schema and backfills version history from PostgreSQL application/project tables; it is not a SQLite importer.

The CI workflow starts an isolated PostgreSQL 16 service and tests migration idempotency, workspace/project CRUD, tenant isolation, version restore and monthly usage reservations against a real server. This validates the code path but does not provision or verify a production database. Before production use, enable backups, complete a restore rehearsal, confirm TLS and least-privilege credentials, observe connection-pool saturation and run two-account end-to-end authorization tests on the real hostname.


## 10. Deployment preflight

Run the preflight command from the repository checkout on the deployment host after setting the host's environment variables. It never prints credential values and does not make a billable model call.

For the API release step (the explicit flag applies any pending checked-in schema migrations):

    python -m scripts.production_preflight --role api --apply-migrations

For the separate worker VM, after the API release has applied migrations and the runner image has been built:

    python -m scripts.production_preflight --role worker

Use --strict-warnings when preparing a multi-instance public launch so missing shared Redis and model configuration fail the gate. A passing preflight proves only the settings and infrastructure checks it performs. It does not prove SMTP delivery, real signup/OAuth, model inference, backup restoration, or a real end-to-end Build & Verify job.

The API container must not have Docker socket access. The worker runs on a separate, isolated Linux VM because membership in the Docker group grants host-level privileges. On a systemd-managed VM, install the example unit from deploy/unfold-build-worker.service.example, configure its private EnvironmentFile, and run the worker as a dedicated operating-system account that alone has the required Docker access.


## 11. Polyglot worker operations

The worker supports three operator-controlled images. Build them on the isolated worker VM and pin them by digest when moving beyond the first release:

- `unfold-build-runner:1` — Python, dependency-free Node/JavaScript, HTML/CSS and Bash syntax.
- `unfold-build-runner-native:1` — Ubuntu 24.04 LTS, GCC/G++, CMake, Ninja and Make.
- `unfold-build-runner-dotnet:1` — official .NET 10 LTS SDK image.

The API and worker must run the same UNFOLD commit. The API has no Docker socket. The worker uses a separate database connection with only the minimum queue privileges practical for the current schema. Before a public release, test Docker Rootless Mode on the selected worker VM and compare its behaviour with the rootful daemon; do not enable rootless mode without testing its systemd user service, storage location, bind mounts and resource controls.

The system supports native C/C++ compile/test, package-free .NET build/run, and the default checks described in BUILD_WORKER.md. It does not yet restore arbitrary packages, build a generic ASP.NET production host, or execute an unrestricted user-selected shell.

## 12. Extension reviewer operations

Set `UNFOLD_EXTENSION_REVIEWER_IDS` on the API host to a comma-separated list of trusted authenticated Supabase user IDs. Without it, users can submit drafts but no account can publish them. Keep the variable in the hosting provider's private environment, not in GitHub source, browser code or a project manifest. Review every package before publication and reject packages with unclear behaviour or unsupported permission requirements.
