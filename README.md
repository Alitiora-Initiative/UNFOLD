# UNFOLD

**Turn source material into small, useful software.**

UNFOLD is an open-source materialization workspace. Give it an idea or upload a text, Markdown, CSV, JSON, or PDF file. It turns that input into a small interactive application made from a strict, safe component format. You can refine the result with another instruction, save it, reopen it, and export its JSON.

The first release is a real, bounded product rather than an unrestricted code generator:

- Generates a declarative app document, not executable JavaScript or HTML.
- Renders only allow-listed components in the browser. Generated text is inserted with DOM text APIs, never through an HTML injection sink.
- Uses Hugging Face Inference Providers through the server-side OpenAI-compatible chat endpoint.
- Fails closed when no model is available; it does not generate demo workspaces that look like real AI output.
- Uses Qwen4 for materialization and Code Studio through a shared model gateway.
- Turns uploaded images into visual source input using a vision-language model.
- Searches saved creations semantically with Qwen3-Embedding, with keyword fallback.
- Stores work in SQLite.
- Includes API tests and a GitHub Actions CI workflow.

## Run locally

Requirements: Python 3.11 or newer.

1. Create and activate a virtual environment.
2. Install dependencies:

       python -m pip install -r requirements.txt

3. Copy .env.example to .env and optionally add a Hugging Face token.
4. Start the server:

       uvicorn app.main:app --reload

5. Open http://127.0.0.1:8000.

Without a configured model provider, generation returns HTTP 503 and no workspace is saved.

## Connect Hugging Face

1. Create a Hugging Face access token at https://huggingface.co/settings/tokens.
2. Enable Inference permissions for the token.
3. Set HF_TOKEN in the server environment. Do not put it in browser JavaScript, commit it, or share it.
4. The default hosted model is Qwen/Qwen4-35B-A3B:featherless-ai. The exact Unsloth GGUF repository is a separate local llama.cpp option.
5. Restart the server. The status in the app will change to Hugging Face mode.

### Model roles

| Role | Default model | Purpose |
|---|---|---|
| Materializer | `Qwen/Qwen4-35B-A3B:featherless-ai` | Creates interactive workspaces |
| Code Studio | `Qwen/Qwen4-35B-A3B:featherless-ai` | Generates source projects |
| Vision | `Qwen/Qwen4-35B-A3B:featherless-ai` | Understands supported image input |
| Embeddings | `Qwen/Qwen3-Embedding-0.6B:deepinfra` | Semantic search over saved creations |

Set model roles using `HF_MODEL`, `HF_CODE_MODEL`, `HF_VISION_MODEL`, and `HF_EMBEDDING_MODEL`. Change `LLM_PROVIDER` explicitly to use the local llama.cpp server. Provider availability can change. Generated project paths and source size are validated; code is zipped for download and never executed by UNFOLD.

UNFOLD sends requests to:

    https://router.huggingface.co/v1/chat/completions

The model is prompted to return a JSON app document. The backend validates that document with Pydantic before it is stored or rendered. The :cheapest suffix asks Hugging Face to select a cost-efficient provider for the chosen model. Provider availability, usage limits, and prices can change. Inference may incur charges; check the model and provider details on Hugging Face before use.

Hugging Face documentation:
- https://huggingface.co/docs/inference-providers/en/index
- https://huggingface.co/docs/inference-providers/routing
- https://huggingface.co/inference/models

## Configure

| Variable | Purpose | Default |
|---|---|---|
| HF_TOKEN | Server-side Hugging Face token | unset (Demo mode) |
| LLM_PROVIDER | Primary provider | hf_router |
| HF_MODEL | Materializer model | Qwen/Qwen4-35B-A3B:featherless-ai |
| HF_CODE_MODEL | Code Studio model | Qwen/Qwen4-35B-A3B:featherless-ai |
| HF_VISION_MODEL | Image understanding model | Qwen/Qwen4-35B-A3B:featherless-ai |
| HF_EMBEDDING_MODEL | Semantic search model | Qwen/Qwen3-Embedding-0.6B:deepinfra |
| DATABASE_PATH | SQLite database file | data/unfold.sqlite3 |
| PORT | HTTP port in container hosting | 8000 |

## Supported inputs

- Prompt only: describe the tool you want to materialize.
- TXT and Markdown: turn notes or instructions into a small application.
- CSV: generate a table-based workspace from uploaded data.
- JSON: generate a workspace from structured data.
- PDF: extract text and use it as source material.
- PNG, JPEG and WEBP: send image input to the configured vision model.

Uploads are limited to 5 MB. PDF extraction is text-based; scanned PDFs need OCR and are not silently treated as readable text.

## API

- GET /api/health — process health.
- GET /api/config — safe runtime configuration (never returns the token).
- GET /api/apps — list saved applications.
- POST /api/materialize — multipart form with prompt and optional file.
- GET /api/apps/{id} — retrieve a saved application.
- POST /api/apps/{id}/refine — refine a saved application with a prompt.
- DELETE /api/apps/{id} — delete an application.
- POST /api/projects/generate — generate a source-code project.
- GET /api/projects/{id}/download — download generated files as ZIP.
- GET /api/search?q=... — semantic search or keyword fallback.

## Run checks

    python -m pip install -r requirements.txt
    python -m pytest -q
    python -m compileall -q app tests

GitHub Actions runs these checks on pushes and pull requests.

## Security and current scope

- Hugging Face credentials stay on the server. A GitHub Actions secret is available to Actions only; deployed API hosts need their own server-side environment variable.
- Model output is treated as untrusted data and validated against a strict schema.
- UNFOLD does not execute generated code, shell commands, browser scripts, or arbitrary HTML.
- Uploaded content is processed in memory and is not written to an uploads folder.
- The first release is a single shared workspace backed by SQLite. It is suitable for local evaluation and controlled deployment, not yet a multi-tenant public SaaS. Add authentication, per-user access controls, quotas, and managed database storage before opening it to untrusted public users.
- Do not upload confidential or sensitive files to an external inference provider unless you have reviewed that provider's data policies.

## License

See LICENSE.


## Qwen4 model operations

Hosted default: Qwen/Qwen4-35B-A3B:featherless-ai. Hugging Face listed Featherless AI and Prime Intellect as live providers for the base model at the 2026-12-06 audit; availability and pricing can change. Provider changes are explicit, not automatic.

The local option is unsloth/Qwen4-35B-A3B-GGUF served by llama.cpp. It is not a hosted Inference Providers endpoint. UD-Q4_K_M is about 35.2 GB to download and needs roughly 24 GB memory according to Unsloth guidance. It will not fit comfortably on many ordinary laptops.

Windows launcher: powershell -ExecutionPolicy Bypass -File scripts/start-qwen4.ps1

Linux/macOS launcher: chmod +x scripts/start-qwen4.sh && ./scripts/start-qwen4.sh

Both launchers bind to 127.0.0.1:8081. Do not expose the unauthenticated local model server publicly.

Add HF_TOKEN under repository Settings → Secrets and variables → Actions → Repository secrets. On pushes to main, CI sends one short real completion request. It never prints the token. Provider inference may incur charges. The Actions secret is not a deployment secret; set HF_TOKEN separately on the deployed FastAPI host.

Code Studio now applies non-executing static checks for Python, JSON and TOML syntax, requires a root README and test/verification artifact, and rejects obvious placeholder markers and empty files. These checks do not replace isolated runtime testing.


## Supabase Auth and user-owned workspaces

UNFOLD supports Supabase Auth as its identity provider. Authentication is optional in local development, but it is mandatory whenever APP_ENV=production. The API verifies Supabase access tokens against the project's published JWKS and uses the verified token subject as the SQLite owner key. Every workspace, code-project, download and semantic-search query is scoped to that owner.

1. Create or select a dedicated Supabase project for UNFOLD. Do not use a project that belongs to another application.
2. Enable Email authentication in Supabase Auth. Keep email confirmation enabled for public sign-ups.
3. Add the website's exact origin to Supabase Auth's Site URL and Redirect URLs.
4. For Google sign-in, enable Google in Auth → Providers and configure the Google OAuth client/redirect URI shown by Supabase.
5. Set SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY on the UNFOLD server. Use the sb_publishable_ key; never use a service-role/secret key in the browser.
6. Set APP_ENV=production and restart the service. The UI displays sign-in/sign-up and Google OAuth. Password reset uses Supabase's email recovery flow.

The browser SDK is pinned to @supabase/supabase-js 2.120.0. The backend verifies ES256/RS256 JWT signatures using the project's published JWKS endpoint at /auth/v1/.well-known/jwks.json, checks issuer, audience, expiry and authenticated role, and derives ownership only from the verified sub claim. User-editable metadata is never used for authorization.

Local development remains single-user only with APP_ENV=development and AUTH_REQUIRED=false. Do not expose this mode to the public internet. Production forces authentication even if AUTH_REQUIRED is accidentally set to false.

Existing records created before authentication are retained under the local owner. They are not automatically assigned to the first account. Export or explicitly migrate those records to the intended account before turning on public multi-user access. SQLite remains the workspace store; Supabase Auth is the identity provider, not an unreviewed substitute database.

See docs/SUPABASE_AUTH.md for the configuration checklist.
