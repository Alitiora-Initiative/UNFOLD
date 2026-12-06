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

The current application uses SQLite for workspace and project records. It is a local/single-instance store, not a multi-instance managed database. Deploying several API workers against separate container filesystems creates different accounts of the data and different usage ledgers. A redeploy may lose ephemeral storage. Do not describe that deployment as production durability.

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
