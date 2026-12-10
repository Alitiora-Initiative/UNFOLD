# UNFOLD engineering governance

These rules apply to every contributor, generated change and automated agent.

## Product and trust boundaries
- Preserve the existing Materialize, Code Studio, Build & Verify, identity, persistence and extension workflows.
- The FastAPI process must never execute generated or user-supplied project source. Only a separately operated, disposable runner may execute it.
- Keep the core engine independent of browser UI code. Browser assets remain in `static/`; core business logic remains in `app/`.
- Never claim an external provider, deployment, email workflow, runner host or backup restore works without a real smoke test.

## Ten non-negotiable engineering laws
1. **Zero placeholders:** no TODO-only code, unimplemented production methods, empty bodies, fabricated data or simulated production success.
2. **Brownfield preservation:** replace behavior alongside the legacy path, prove parity with regression tests, then remove legacy code in a separate verified change.
3. **Atomic files:** new and refactored source files must remain at or below 250 lines. Split responsibilities before a file reaches the limit.
4. **Frontend independence:** core modules must not import browser DOM, HTML, CSS, React or UI frameworks. Cross-boundary data uses validated DTOs.
5. **Typed failures:** expected operational failures return `Success[T]` or `Failure` from `app.core.result`; errors include code, safe message, severity and correlation ID.
6. **Zero-trust input:** validate environment, CLI, HTTP, IPC, event, plugin, database and file inputs before use.
7. **Bounded resources:** cap payloads, file sizes, output, concurrency, retries, memory, cache lifetime and execution time. Stream large inputs.
8. **Crash-consistent persistence:** use transactions, idempotency, checksums and atomic temporary-file replacement for durable state.
9. **Observable execution:** use structured secret-redacting logs, correlation IDs and the bounded flight recorder. Never log prompts, credentials or private source.
10. **Automated verification:** add unit and failure-path tests; add real database/bridge integration tests and fault-injection tests for critical boundaries.

## Directory and dependency rules
- Product domains live in `app/domains/<domain>/`; shared primitives live in `app/core/`.
- Bootstrap and lifecycle code lives in `app/bootstrap/`; diagnostics in `app/observability/`.
- Domain A must never import Domain B's repository or query its tables. Use B's public service contract or typed events.
- Dependencies must be acyclic and flow toward shared core and infrastructure.
- A domain's `index.py` is its public barrel. Export public types, enums, service interfaces, events and its registration hook only.
- Domain registration wires migrations, commands, event listeners and health checks through the runtime registry.
- Never use wildcard imports across domains. Do not expose private repositories through a barrel.

## Python and file conventions
- Python 3.12 is the repository baseline; use type annotations, strict boundary validation and explicit resource ownership. Keep `pyproject.toml`, `uv.lock` and the pip-compatible `requirements.txt` in sync; CI checks the lock before tests.
- Use Pydantic v2 for untrusted structured payloads and parameterized SQL for database access.
- Keep database SQL in repositories/migrations, business rules in services, transport handling in handlers.
- Use UUID identifiers for new cross-process records. Never use floats for money or precision-sensitive values.
- Do not use shell interpolation. Invoke subprocesses with explicit argv, fixed executable selection, bounded timeout and sanitized environment.
- Keep secrets in host-managed environment/secret stores; commit only variable names and safe examples.

## Verification before a commit
Run:
```bash
python -m pytest -q
python -m compileall -q app tests scripts
node --check static/app.js
node --check static/extensions.js
bash -n scripts/start-qwen4.sh
bash -n scripts/install_agent_skills.sh
```
When affected, also run the PostgreSQL suite with `POSTGRES_TEST_URL`, shared Redis tests, and disposable Docker runner fixtures. Never report a skipped check as passed.

## Branch and review policy
- `main` is production-ready; `develop` is the integration branch; use `feature/<short-name>` for isolated work.
- Never force-push or rewrite shared history. Protect `main` with required CI checks and reviewed pull requests where repository administration permits.
- Make small atomic commits with clear scope. Keep generated artefacts and secrets out of Git.

## CI execution
- Feature branches are validated by pull-request workflows; a feature-branch push does not launch a duplicate full push matrix.
- Push-triggered full CI runs on `main`; changes to workflow definitions must retain pull-request coverage.
- Runs use workflow/PR concurrency groups so superseded branch runs are cancelled in favour of the newest commit. Only the latest head commit's completed checks are authoritative.
- A queued job is not a pass. Report a check as passed only after its conclusion is `success`; report skipped, cancelled, queued and failed states distinctly.

## Language runners and extensions
- The initial runner profiles are deliberately offline and constrained. C/C++ use Ubuntu 24.04 with GCC/G++, CMake, Ninja and Make; C# uses package-free .NET 10; Go uses standard-library-only Go 1.27; Python/Node checks are dependency-free.
- New package-enabled profiles require pinned dependencies, approved mirrors/caches, SBOM and vulnerability checks, resource limits and separate security review.
- Community extensions are declarative data until an independently reviewed permission sandbox exists. No community package may inject a Docker image, command, environment variable, mount or network rule.
- The self-improvement engine may propose and test changes in isolated branches. Production code, privileged mechanics, migrations and deployments require authorized review and a rollback plan.
