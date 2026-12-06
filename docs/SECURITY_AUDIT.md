# UNFOLD foundation audit

Audit date: 2026-12-06. This is a source, automated-test and configuration review, not an independent penetration test.

## Verified implementation

- Hugging Face hosted Qwen4 and local llama.cpp/Unsloth GGUF are separate, explicit routes.
- Model output is treated as untrusted and schema-validated before workspace storage.
- Code Studio validates bounded file paths, disallowed folders, secret-like values, duplicate paths and source size.
- Python AST, JSON and TOML static checks; required README and test/verification artifact; obvious placeholder and empty-file detection.
- Generated code is never executed by FastAPI.
- Supported static web source projects may be previewed in a restricted iframe with no same-origin privilege and CSP blocking external requests. This is not an OS/container sandbox.
- Supabase Auth JWT verification, required in production; verified JWT subject is owner_id. Supports asymmetric JWKS keys and legacy HS256 verification through the Supabase Auth /user endpoint.
- Workspace, workspace-version, project, project-version, restore, download, delete and semantic-search queries are owner-scoped.
- Existing SQLite records migrate to owner local without automatic transfer to an account.
- Email/password, Google OAuth and password reset UI use Supabase JS. Live integration is unverified until a dedicated project and provider credentials are configured.
- Optional atomic Redis sliding-window limits protect materialize, code generation, refinement and search across workers when REDIS_URL is configured. Without Redis, a bounded process-local limiter is used. A configured Redis outage fails closed.
- Per-owner monthly request/token reservations are applied before all four model generation/refinement calls. Provider-reported token counts and latency are recorded when available; mixed or estimated usage is labelled. The owner-scoped usage API is protected by the auth dependency, and the ledger stores no prompts or source content.
- CI verifies pytest, compileall, browser JS syntax and Linux/macOS launcher syntax.
- Optional live Hugging Face smoke test is gated behind a commit message tag [hf-smoke] because real inference may be billable.

## Model and secret findings

- Hosted Qwen4 uses the base model through an explicitly selected Inference Provider.
- unsloth/Qwen4-35B-A3B-GGUF is a local GGUF distribution, served by llama.cpp; it is not a hosted Inference Providers endpoint.
- UD-Q4_K_M is about 35.2 GB on disk and needs substantial memory.
- GitHub Actions secrets are not automatically passed to deployed web hosts.
- The last recorded real inference smoke test returned HTTP 402; hosted model billing/credit must be verified before further requests.

## Remaining launch blockers

1. Live Supabase sign-in and OAuth have not been tested because no dedicated UNFOLD project/provider credentials have been configured.
2. An optional pooled PostgreSQL backend and versioned migrations are now implemented and covered by a real PostgreSQL CI service. No managed production database has been provisioned, no SQLite import/cutover has been performed, and production backups, retention and restore testing remain.
3. No production Redis service is configured. Monthly quotas use SQLite in local mode and share PostgreSQL when DATABASE_URL is configured. Production still needs the actual managed database and Redis services, global spend limits, invoice-reconciled provider costs and abuse alerts.
4. No separate disposable OS/container worker for arbitrary build execution, package installation, backend servers or runtime test execution.
5. Static source checks do not replace SAST, dependency scanning, runtime tests or independent penetration testing.
6. Browser preview is limited to static HTML with classic local JS/CSS and is not a full application execution environment.
7. No OCR for scanned PDFs or robust ingestion for video/audio/web pages.
8. Per-request token measurement and latency are recorded in the usage ledger. The PostgreSQL backend supports sharing that ledger across API instances, but full inference-cost reconciliation, distributed traces, structured operational telemetry and alerting are not implemented.
9. No complete end-to-end tests against each provider/model role.

## Integrity rules

- Failed model calls and validation failures do not save new work or project versions.
- Test fixtures are labelled and isolated from production.
- Preserve source facts and distinguish calculations from assumptions.
- Missing service results stay unavailable rather than being replaced by invented values.
- Token presence is not proof of inference readiness.
- Never log HF_TOKEN, Supabase access tokens, publishable secrets, or authorization headers.

## Public release gate

Do not open the service to untrusted public traffic until live authentication is configured and tested; managed tenant-safe persistence and backups are ready; shared rate limits and cost controls exist; and build/test execution is isolated in disposable workers.


## JWT signing compatibility refinement

The verifier supports EdDSA, ES256 and RS256 public JWKS keys. For legacy HS256 tokens it delegates verification to the Supabase Auth /user endpoint over HTTPS with the publishable apikey and supplied Bearer token. No project JWT signing secret is stored. Authentication backend outages return 503 and do not masquerade as an invalid user session.


## Monthly usage ledger review

The application now reserves per-owner monthly token capacity before each model call, records provider token usage and latency when available, and exposes only the authenticated owner's aggregate and recent safe metadata at /api/usage/me. Prompt bodies, generated code, uploaded files, bearer tokens and raw provider responses are not stored in this ledger. Failed requests release the reserved output-token ceiling, while the request attempt remains counted.

The default ledger shares the application's SQLite database path. This is deliberately marked single-instance only. A SQLite file on ephemeral storage is not durable, and local SQLite cannot provide correct shared budgets across independently scaled hosts. Before horizontal scale, move application data and usage events to the same managed transactional database, preserve unique request IDs, and test reservation locking under concurrency and failover.

Token totals are not dollar totals. Provider pricing, discounts, free tiers, regional routing and billable hidden/reasoning tokens can change. Do not display an invented monetary amount. Cost reports should be computed only from verified provider invoices or versioned provider/model pricing records and reconciled with actual invoices.

## Additional review points

- A provider response without a usage object falls back to a conservative text/output estimate. The UI must not describe that estimate as exact.
- An image data URI is excluded from plain-text preflight estimation. The provider's returned token usage is the preferred source for multimodal usage. If usage is omitted, image cost is not reliably measured by this estimator.
- A pending reservation is retained if settling the ledger fails after a provider success. That intentionally errs toward reserving capacity rather than silently recording an unmetered successful call.
- Monthly UTC boundaries are explicit. Product copy and support materials should state the UTC reset rule.
- The usage endpoint is protected by the same account identity dependency as workspace and project APIs. Do not add an unauthenticated all-account usage listing.


## PostgreSQL code-path audit

A pooled PostgreSQL backend is now available when DATABASE_URL is configured. It uses Psycopg 3, a bounded connection pool, versioned SQL migrations, an advisory lock around migration application, row locks for workspace/project version assignment, and per-owner/month advisory locks for AI quota reservations. Unsupported DATABASE_URL schemes fail instead of silently selecting SQLite. Remote PostgreSQL connections in production require an explicit TLS sslmode.

A real PostgreSQL 16 service is added to CI. The integration suite exercises migration idempotency, owner-scoped application/project reads, workspace version updates/restores, monthly usage accounting, concurrent version writes and concurrent monthly quota reservations.

This is a code and CI verification, not a production service audit. No external managed PostgreSQL project has been created, no live SQLite-to-PostgreSQL migration has been run, and no backup/restore rehearsal has been completed. The PostgreSQL adapter does not yet enable Postgres Row Level Security; application-level owner predicates remain the enforcement layer and require dedicated authorization testing before public launch.
