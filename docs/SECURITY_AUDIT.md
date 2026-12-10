# UNFOLD foundation audit

Audit date: 2026-12-10. This is a source, automated-test and configuration review, not an independent penetration test or security certification.

## Verified implementation

- Hugging Face hosted Qwen4 and local llama.cpp/Unsloth GGUF are separate, explicit routes.
- Model output is treated as untrusted and schema-validated before workspace storage.
- Code Studio validates bounded file paths, disallowed folders, secret-like values, Unicode-normalized/case-insensitive path collisions, file-versus-directory prefix collisions and source size. Build queue reads fail closed when stored manifest/evidence JSON is malformed or is not an object; missing columns remain compatible with legacy SQLite rows.
- Portable project import validates an unsigned ZIP export's manifest, per-file hashes and complete checksum list before creating a new owner-scoped project. Archive entries are streamed under hard decompression limits; the importer does not trust central-directory file sizes, and rejects mismatched actual byte counts, path traversal, duplicate entries, symlinks, encrypted archives and unsupported compression.
- Native sandbox execution results now preserve the explicit `cancelled` state separately from `timed_out`; the daemon and optional native worker retain daemon-originated cancellation instead of treating a killed process as an ordinary non-zero exit. Worker-side deadlines keep the `timed_out` status even though enforcement sends a cancellation signal.
- Desktop release verification now rejects non-integer manifest versions, duplicate JSON keys, malformed/non-standard JSON, oversized manifest/checksum metadata, unsafe/case-colliding artifact paths, missing/extra installers and checksum mismatches. It verifies unsigned package integrity only; it does not provide publisher authentication or code signing.
- Project environment descriptors use a closed TOML schema and require an exact integer format version; the registered runner profile must match source detection. Committed environment locks are reconstructed from the trusted registry and compared before a build can run.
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
2. The dedicated UNFOLD Supabase PostgreSQL schema is provisioned and the code path is covered by a real PostgreSQL CI service. The API/worker runtime connection is not yet configured, no SQLite import/cutover has been performed, and production backups, retention and restore testing remain.
3. No production Redis service is configured. Monthly quotas use SQLite in local mode and share PostgreSQL when DATABASE_URL is configured. Production still needs the actual managed database and Redis services, global spend limits, invoice-reconciled provider costs and abuse alerts.
4. The durable queue and constrained offline Docker verifier are implemented and exercised in CI. The separate production worker host is not yet deployed or connected; dependency installation, arbitrary package resolution, backend servers and full runtime test profiles remain disabled.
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

This is a code and CI verification, not a production service audit. The dedicated UNFOLD Supabase project has its core schema and Build & Verify queue provisioned, with RLS enabled on every public application table and no public client policies. The API/worker are not yet connected through a deployed DATABASE_URL; no live SQLite-to-PostgreSQL data import or backup/restore rehearsal has been completed. Application-level owner predicates remain mandatory; RLS is an additional public Data API boundary, not a replacement for authorization.


## Production startup and deployment preflight

Production application startup now validates the presence and HTTPS format of Supabase Auth settings before serving traffic, in addition to requiring TLS PostgreSQL. The new scripts/production_preflight.py command checks PostgreSQL connectivity, expected schema/migration versions, RLS on all application tables, optional Redis connectivity, and (for worker role) Docker daemon plus runner-image availability. It never prints credential values and does not call paid model inference.

These checks still do not prove real signup, SMTP delivery, OAuth, a live model call, backup restore, or a deployed end-to-end build. Those remain operator-run release tests.


## Polyglot runner and extension review

The repository now includes three distinct offline runner images: default Python/Node/document verification, native C/C++ on Ubuntu 24.04, and package-free .NET 10 console builds. The worker resolves profile and image from validated file types and a trusted registry. Project manifests cannot select arbitrary images. The container source mount and root filesystem are read-only; network is disabled; the process uses a non-root UID and bounded CPU, RAM, pids, open files, output and duration. A separate executable tmpfs is provided for compiler/build outputs. This remains a container boundary rather than a VM boundary and needs ongoing adversarial testing before accepting hostile multi-tenant workloads.

Docker daemon control remains host-level authority. Only the separate worker account should have it; investigate Docker rootless mode where operationally compatible. The API must never receive the Docker socket. Docker documentation explicitly warns that daemon access should be restricted to trusted users and describes the host-mount risks of the daemon surface.

Community extensions are stored as validated declarative manifests. No contributor package is imported into the API process. Formulas use a restricted AST interpreter, templates pass Code Studio path/content checks, commands map to a fixed operation allow-list, and system mechanics are not auto-executed. Publication requires an account ID listed in UNFOLD_EXTENSION_REVIEWER_IDS. Package-signing, advanced provenance, moderation and compatibility policy remain future hardening items.

## Capability evolution safeguards

The system has a documented improvement workflow but does not autonomously edit or deploy its production code. It requires source provenance, proposal, dedicated branch, tests/scans, human review and staged rollback. No billable model inference was run during this implementation. New compilers, dependency sources or runtime profiles must be version-pinned and tested before rollout.


## Public Data API privilege hardening

Migration 005 revokes table, sequence and function privileges from `anon`, `authenticated` and `PUBLIC`, removes public-schema privileges for those roles, and revokes default table/sequence/function grants for future objects created by the application database role. This is intentionally stricter than RLS alone because table-level operations such as TRUNCATE are not row-filtered by RLS.

The browser uses Supabase Auth only. It does not query UNFOLD application tables through PostgREST. The trusted FastAPI/worker connection uses its private server-side PostgreSQL role and owner-scoped application queries. CI tests the revocations and a newly created table's default privileges; the production preflight rejects any remaining direct public table grants.


## Phase 4 agent gateway review

- An MCP Streamable HTTP gateway is implemented on a separate feature branch using the official MCP Python SDK v2.
- The gateway is not mounted unless Supabase Auth and an exact public HTTPS `UNFOLD_MCP_RESOURCE_URL` are configured.
- MCP requests use the existing Supabase JWT verifier; owner identity is taken only from the verified token subject.
- Project and mechanic reads are owner-scoped.
- Source writes are proposal-only; acceptance checks the base version under a row lock and creates an immutable version in the same transaction.
- Mechanic creation remains a validated, non-executable draft and uses the existing maintainer review workflow.
- Build tools enqueue the existing isolated offline verifier; they do not provide a raw host shell.

## Phase 4 remaining security gates

- The current MCP access token is a Supabase user session, not a separately revocable agent credential. Use only trusted clients until per-agent scopes, credentials and revocation are delivered.
- The supplied `agent_id` is a self-reported label, not cryptographic attribution.
- No GitHub App is installed; MCP agents cannot edit the UNFOLD core repository.
- The desktop application provides a local PTY-backed terminal; the MCP/agent gateway does not expose an unrestricted interactive terminal. Build & Verify remains a bounded offline runner.
- MCP, Supabase and external agent-client interoperability must be tested against the deployed hostname before enabling public connections.


## Desktop-specific security review — Phase 5

The first native host starts the existing API as a local process on 127.0.0.1
and disables account authentication for the single-user desktop profile. This
was the initial Phase 5 developer foundation. Phase 6 adds a per-launch
credential, exact loopback Host checks and Origin validation for desktop API
requests. This is a stronger local-process boundary, but it is not a complete
native IPC security model and is not yet sufficient for public distribution.

Before a public installer:
- [Implemented in Phase 6] Generate a fresh 256-bit launch-scoped local API
  credential in the native host and pass it to the sidecar without putting it
  in a URL or command-line argument.
- [Implemented in Phase 6] Require the credential on desktop API requests,
  validate the exact loopback Host and reject mismatched Origin values.
- [Implemented in Phase 6] Keep the listener bound to 127.0.0.1; the desktop
  host performs the readiness probe before exposing the UI.
- [Implemented in Phase 6] Add tests for missing/wrong credentials, invalid
  hosts, cross-origin requests and the pre-window readiness probe.
- [Remaining] Store long-lived secrets in the OS credential manager, add
  encrypted database storage, and test hostile local-process/browser scenarios
  on Windows, macOS and Linux.
- Ensure app-data directory ACLs/permissions and database encryption/backup
  policy are documented per operating system.
- Add signed native binaries, installer verification and secure update
  metadata before automatic updates are enabled.

The initial Rust host and PyInstaller sidecar have not yet passed a real
cross-platform package build or clean-machine smoke test. No signed installer
or secure auto-update channel is available at this phase.


### Phase 6 implementation notes

The native host generates a new random 256-bit token for each application
launch. It passes the token to the local Python sidecar through its process
environment and installs a native fetch bridge before first-party scripts
execute. The bridge keeps the token in a closure and attaches it only to
same-origin /api/ requests using the X-UNFOLD-Local-Token header. It is not
exposed as a window property.
The API validates the exact 127.0.0.1 host/port and, when present, the Origin.
The token is not written to a URL or command-line argument.

This is a meaningful local-process boundary, not a claim of complete protection
against malware running as the same OS user or a compromised same-origin UI.
A same-origin script compromise could still issue authenticated API requests
through the fetch bridge. A hardened native IPC channel, CSP review, OS credential-store integration,
encrypted local database and platform security tests remain required.
