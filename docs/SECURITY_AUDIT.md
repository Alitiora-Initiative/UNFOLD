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
2. SQLite remains a local/single-instance database; production needs managed shared storage, migrations, backups, retention and restore testing.
3. Redis-backed shared request limits are implemented but no Redis service is configured; production also needs monthly per-user usage quotas and cost monitoring.
4. No separate disposable OS/container worker for arbitrary build execution, package installation, backend servers or runtime test execution.
5. Static source checks do not replace SAST, dependency scanning, runtime tests or independent penetration testing.
6. Browser preview is limited to static HTML with classic local JS/CSS and is not a full application execution environment.
7. No OCR for scanned PDFs or robust ingestion for video/audio/web pages.
8. No inference-cost/latency/token observability, structured error telemetry or operational alerting.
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
