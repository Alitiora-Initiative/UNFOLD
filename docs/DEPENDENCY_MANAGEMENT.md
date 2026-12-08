# Python dependency and runtime management

This repository uses **Python 3.12** as its single supported baseline for local development, CI, Docker and the Vercel deployment.

## Sources of truth

- `pyproject.toml` declares the application name, runtime range and direct production dependencies.
- `uv.lock` records the complete resolved dependency graph, exact versions, platform markers and package hashes. Vercel installs this locked graph.
- `requirements.txt` remains the pip-compatible dependency list used by Docker, standalone worker hosts and existing operator instructions.
- `requirements-dev.txt` layers test and analysis tools over the production requirements for CI and local development.

The manifests intentionally describe the same direct production dependencies. When adding, removing or changing an application dependency, update both `pyproject.toml` and `requirements.txt`; do not edit `uv.lock` by hand.

## Local setup

Using uv:

```sh
python --version
python -m pip install uv==0.13.9
uv sync --locked --no-dev
```

For contributors who use pip:

```sh
python -m venv .venv
# Activate .venv using the command for your operating system.
python -m pip install -r requirements-dev.txt
```

Use Python 3.12 for both paths. The project intentionally does not claim compatibility with the previous Python 3.11.18 pin on the hosted Vercel runtime.

## Updating dependencies

1. Edit the direct dependency in `pyproject.toml` and the matching line in `requirements.txt`.
2. Resolve and update the lockfile with `uv lock --python 3.12`.
3. Verify the resolved environment with `uv sync --no-dev --locked --no-install-project`.
4. Run the normal Python tests and the isolated runner fixtures.
5. Commit the manifest changes and `uv.lock` together.

CI installs the pinned uv release and runs `uv lock --check` plus the same locked production sync. A stale lockfile fails CI before the application test suite. Vercel also uses `uv sync --locked`; never disable its lockfile check to get a deployment through.

## Why the lock is committed

The lockfile makes CI, local production installs and Vercel resolve the same dependency versions, and preserves hashes for downloaded packages. It reduces unexpected dependency changes between two deployments. It is not a substitute for reviewing dependency updates, running vulnerability scans, or keeping runtime images current.
