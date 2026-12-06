# UNFOLD architecture

## Runtime layers

1. **Browser:** prompt/file input, allow-listed workspace renderer, saved-workspace navigation, refinement, project version history, source downloads and optional restricted HTML preview.
2. **FastAPI:** validation, file extraction, model orchestration, owner-scoped persistence, request limits and ZIP downloads.
3. **Identity:** optional local single-user mode; Supabase Auth in production. The backend verifies ES256/RS256 access tokens using the project's JWKS endpoint and uses the verified JWT subject as the owner key.
4. **Model gateway:** explicit Hugging Face Inference Providers route or local llama.cpp server.
5. **Models:** Qwen4 for materialization, code generation/refinement and image interpretation; Qwen3 Embedding for semantic search.
6. **Persistence:** SQLite with owner_id on applications and code projects; project_versions stores immutable, owner-scoped source snapshots.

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
