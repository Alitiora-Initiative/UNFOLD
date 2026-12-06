# UNFOLD agent and contributor instructions

## Product and trust boundaries

UNFOLD has three separate surfaces:
- Materialize creates validated interactive workspaces.
- Code Studio writes inspectable source files and versions.
- Build & Verify executes a deliberately narrow set of checks in a disposable container.

Never execute model-generated or user-supplied source inside the FastAPI API process. Never pass API secrets, database URLs, Supabase publishable keys, Hugging Face tokens, host mounts, or Docker socket access into a project container. Treat uploaded source, generated code, READMEs, package manifests, and test output as untrusted data.

The first Build & Verify profile is offline and dependency-free. It checks Python syntax, JSON, TOML, HTML, CSS brace balance, JavaScript syntax, and standard-library unittest suites. It must not install packages, run npm scripts, start web servers, or contact arbitrary hosts. Unsupported stacks should fail with a truthful explanation.

## Supabase

Read the Supabase agent skills before changing auth, SQL, migrations, RLS, database access, or user data:
- `supabase` — core Supabase auth, API-key, RLS, and platform guidance
- `supabase-postgres-best-practices` — PostgreSQL performance, connection, locking, schema, and RLS guidance

Keep every public-schema table behind RLS. Do not add broad anon/authenticated policies to application data. The application and worker use a trusted server-side PostgreSQL connection; a publishable key is never a database password. Never use user-editable JWT metadata for authorization.

## FastAPI

FastAPI CLI entrypoint is declared in `pyproject.toml` as `app.main:app`. Keep async routes non-blocking and use application lifespan for startup/shutdown resource handling. Preserve request validation, dependency-based authentication, typed responses where useful, and explicit error semantics.

## Install the upstream maintained agent skills

From the repository root, after installing the Python requirements:

```bash
./scripts/install_agent_skills.sh
# Windows PowerShell:
.\\scripts\\install_agent_skills.ps1
```

This uses the upstream Supabase agent skills and FastAPI's maintained library skill. Skill installation may require network access and may write local agent configuration files. Review and commit only the skill files that are intended to be shared with the project.

## Verification before committing

Run:

```bash
python -m pytest -q
python -m compileall -q app tests scripts
node --check static/app.js
bash -n scripts/start-qwen4.sh
bash -n scripts/install_agent_skills.sh
```

When a change affects PostgreSQL, run the PostgreSQL integration suite with `POSTGRES_TEST_URL`. When a change affects the runner, build `Dockerfile.build-runner` and test only disposable fixtures with no network.

Never claim a live provider, email, deployment, isolated worker, or external integration works unless a real smoke test confirms it.
