# UNFOLD Build & Verify worker

## What is implemented

Build & Verify uses a durable PostgreSQL queue. The API creates a job from the exact source snapshot and version visible to that owner. It stores bounded output and status, and the worker claims jobs transactionally with `FOR UPDATE SKIP LOCKED`. A stale worker lease may be reclaimed once; a final stale attempt is failed. Users can inspect their own job and request cancellation.

The FastAPI server never executes project source. The worker invokes a fixed Docker command on a separate host, and the disposable project container is deliberately much less privileged than the worker host.

## Current verification profile

The runner is intentionally offline and does not install dependencies. It currently checks:

- Python syntax using the AST parser
- JSON and TOML validity
- JavaScript syntax with Node
- Basic HTML parsing and CSS brace balance
- Standard-library Python `unittest` tests, when a `tests/` directory exists

A non-empty Python requirements file, Python package dependencies in pyproject.toml, or external dependencies in package.json are rejected. TypeScript and JSX files are not supported in this first profile. This is an explicit limitation, not a passing build with skipped package installation.

## Required infrastructure

1. A dedicated server-side PostgreSQL connection string in `DATABASE_URL`, shared by the API and worker. Use a server-side Supabase database connection string with TLS. `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` are Auth configuration only and are not database credentials.
2. A separate dedicated Linux worker VM with Docker Engine and the UNFOLD source checkout.
3. The same code version for the worker and API so both understand the migration and queue schema.

The worker process requires Docker daemon access. That permission is effectively host-level control. Do not place it on the public API host, a shared developer workstation, or a general application server. Keep this worker host isolated and disposable. Do not mount its Docker socket into any project container.

## Build runner image

Build the image on the dedicated worker host:

```bash
docker build -f Dockerfile.build-runner -t unfold-build-runner:1 .
```

The CI pipeline runs a harmless fixture through the same image with the same core isolation flags.

## Start the worker process

Install the app requirements on the separate worker host, then configure environment variables without committing them to source control:

```bash
python -m pip install -r requirements.txt
export APP_ENV=production
export DATABASE_URL='YOUR_SERVER_SIDE_POSTGRES_CONNECTION'
export UNFOLD_BUILD_RUNNER_IMAGE=unfold-build-runner:1
python -m app.build_worker
```

The worker does not need `HF_TOKEN`, `SUPABASE_PUBLISHABLE_KEY`, or a browser API key. It does need the backend database connection to claim jobs and write their status. The API host separately needs its own Hugging Face and Supabase Auth variables.

For one-job diagnostics:

```bash
python -m app.build_worker --once
```

The worker only claims a job if a PostgreSQL connection and Docker daemon are available.

## Container boundary

The worker uses a fixed argument array; it does not interpolate user strings into a shell command. The project container is started with:

- `--network=none`
- read-only root filesystem and read-only source mount
- `--cap-drop=ALL` and `no-new-privileges`
- a non-root UID
- 512 MB memory, one CPU, 64 processes and 64 open files
- a 64 MB `/tmp` tmpfs mounted `noexec,nosuid`
- bounded wall-clock time and captured output
- no application secrets or database connection passed into the container

The source is re-validated against the same Pydantic project schema before it is staged. The host's temporary snapshot folder is unique per run and deleted afterwards. Old containers sharing a job name are removed before a retry so a crashed worker does not leave an orphaned container behind.

## API endpoints

All endpoints require the authenticated owner identity when production auth is enabled:

- `POST /api/projects/{project_id}/build` — queue the current immutable version
- `GET /api/projects/{project_id}/builds` — list the latest ten jobs for that project
- `GET /api/build-jobs/{job_id}` — read one job
- `POST /api/build-jobs/{job_id}/cancel` — cancel a queued job or signal a running worker

The queue is disabled in SQLite mode and returns HTTP 503. A queued build remains queued until a worker is online. The application must not pretend that a queued job has passed.

## Operational release gate

The code and CI tests do not provision the Supabase database password, hosting environment, worker VM, Docker daemon, backups, or SMTP delivery. End-to-end production status remains pending until the operator configures the database connection, deploys the separate worker, and runs a real job through the deployed API. Package-based Python, React/Vite, and server runtimes require reviewed, pinned prebuilt runner profiles before they can be enabled.


## systemd example for a dedicated worker VM

The repository includes `deploy/unfold-build-worker.service.example` and `deploy/worker.env.example`. These are templates, not a hosted deployment. On a dedicated Linux VM:

1. Create a dedicated `unfold` operating-system account and grant it Docker access only on this isolated worker host. Docker group membership is effectively host-level privilege.
2. Check out the same UNFOLD commit as the API into `/opt/unfold`, create the virtual environment at `/opt/unfold/.venv`, and install `requirements.txt`.
3. Build `Dockerfile.build-runner` locally on this worker VM.
4. Copy the environment template to `/etc/unfold/worker.env`, replace the database placeholder with the real TLS connection URL, and restrict the file to the worker account (for example, mode 0600). Do not commit the populated file.
5. Install the service template as `/etc/systemd/system/unfold-build-worker.service`, reload systemd, enable and start the service, then inspect its journal.

Keep this VM separate from the public API host. Do not expose the Docker socket to the API service or to any generated project container. The service file is a starting point; adapt paths and OS hardening to the VM image before enabling it.


### Docker-visible temporary directory requirement

The worker staging directory must be visible to the host Docker daemon because Docker performs the bind mount from the host filesystem. The example systemd unit therefore sets `TMPDIR=/var/lib/unfold-worker/tmp`, allows writes only under `/var/lib/unfold-worker`, and does not enable systemd `PrivateTmp`.

Before enabling the unit, create the directory with the worker account as owner:

```bash
sudo install -d -o unfold -g docker -m 0750 /var/lib/unfold-worker/tmp
```

Do not change TMPDIR to a systemd-private `/tmp` path; Docker would not be able to resolve that source path when creating the project container.
