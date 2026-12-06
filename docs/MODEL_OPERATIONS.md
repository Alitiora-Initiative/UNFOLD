# Model operations

## Hosted Hugging Face Inference Providers

Default: Qwen/Qwen4-35B-A3B:featherless-ai
Explicit alternative: Qwen/Qwen4-35B-A3B:primeintellect
Endpoint: https://router.huggingface.co/v1/chat/completions

Hugging Face listed Featherless AI and Prime Intellect as live providers during the 2026-12-06 audit. Availability and pricing change; re-check the model page when calls fail. HF_TOKEN needs Inference Providers permission. The CI smoke test sends one short real request only when the push commit message includes [hf-smoke]; this opt-in request may incur provider charges.

## Local Unsloth GGUF

Repository: unsloth/Qwen4-35B-A3B-GGUF
Default quant: UD-Q4_K_M
Download: about 35.2 GB across two GGUF shards.
Memory: roughly 24 GB according to Unsloth's published guidance.
Local server: http://127.0.0.1:8081/v1
Model alias: unfold-qwen4

The model has about 3B active parameters, but the full storage and memory footprint is much larger. The extra n-gram embedding table is a major part of the footprint. A typical low-memory laptop should use hosted inference rather than downloading the Q4 quant.

Windows: install llama.cpp, then run scripts/start-qwen4.ps1.
Linux/macOS: install llama.cpp, then run scripts/start-qwen4.sh.
Both launchers bind to loopback. Do not expose the unauthenticated local server publicly.

## GitHub secret versus deployment secret

Add HF_TOKEN under repository Settings → Secrets and variables → Actions → Repository secrets. CI maps it to the live smoke-test script. The secret is available to GitHub Actions only; it does not automatically reach a deployment host. Configure the same secret separately in the runtime environment of the deployed FastAPI app.

The smoke test never prints the token or raw response. HTTP 401/403 usually indicates token permissions; HTTP 402 can indicate provider billing or account-credit issues; HTTP 404/503 can indicate an unavailable provider route.

## Operational rules

- Token present means configured, not ready.
- Hosted readiness requires a real inference completion.
- Local readiness requires llama.cpp health and model-list checks.
- Never log HF_TOKEN or authorization headers.
- Do not silently switch providers.


## Usage accounting and request budgets

Every authenticated model operation runs inside an owner context. The gateway reserves the owner's predicted prompt size plus the operation's output-token ceiling before it sends the provider request. A concurrent request sees that reservation, so multiple simultaneous clicks cannot all pass using the same remaining token balance. At completion, provider usage.prompt_tokens and usage.completion_tokens replace estimates when present. If they are absent, fallback estimates are labelled as such in the ledger and must not be used to calculate an invoice.

Configure UNFOLD_MONTHLY_MAX_REQUESTS and UNFOLD_MONTHLY_MAX_TOKENS. A value of 0 disables that one limit. Defaults are 120 calls and 300,000 tokens per authenticated owner per UTC month. The application responds with HTTP 429 when an account has reached either ceiling. Failed calls are counted as requests; the reserved output ceiling is released, while estimated or provider-reported input usage remains as a conservative record.

Inspect the signed-in account's allowance through GET /api/usage/me. This endpoint returns account-specific counts and recent request metadata, not prompt text or model content. The first ledger implementation is SQLite-backed and single-instance only. It must be moved together with application persistence to managed Postgres before horizontal scaling. Do not assume Redis minute-level limits provide monthly token accounting.

No dollar-cost field is presented unless provider/model pricing has been verified for the actual route and reconciled against invoices. A token count is an operational measure, not an invoice.


A new token-source marker distinguishes fully provider-reported usage from mixed data (for example, provider prompt tokens plus an estimated completion count) and fully estimated usage. The UI says when the monthly total includes estimates. Existing usage-ledger databases receive an additive token_source column migration with an estimated default. This migration does not reinterpret historical estimates as provider-confirmed measurements.
