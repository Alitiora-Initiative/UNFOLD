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
- Standard-library Python `unittest` tests in `tests/`
- Dependency-free Node.js `node --test` suites in `tests/*.test.js` or `tests/*.spec.js`
- Explicit Bash test scripts under `tests/**/*.sh`, run in the disposable Linux container with a bounded timeout

A non-empty Python requirements file, Python package dependencies in pyproject.toml, external dependencies in package.json, TypeScript and JSX files are rejected by the default profile. Native C/C++ and .NET are handled by separate prebuilt offline profiles, described below. This is an explicit limitation, not a passing build with skipped package installation.

## Required infrastructure

1. A dedicated server-side PostgreSQL connection string in `DATABASE_URL`, shared by the API and worker. Use a server-side Supabase database connection string with TLS. `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` are Auth configuration only and are not database credentials.
2. A separate dedicated Linux worker VM with Docker Engine and the UNFOLD source checkout.
3. The same code version for the worker and API so both understand the migration and queue schema.

The worker process requires Docker daemon access. That permission is effectively host-level control. Do not place it on the public API host, a shared developer workstation, or a general application server. Keep this worker host isolated and disposable. Do not mount its Docker socket into any project container.

## Build runner image

Build the image on the dedicated worker host:

```bash
docker build -f Dockerfile.build-runner -t unfold-build-runner:1 .
docker build -f Dockerfile.build-runner-native -t unfold-build-runner-native:1 .
docker build -f Dockerfile.build-runner-dotnet -t unfold-build-runner-dotnet:1 .
docker build -f Dockerfile.build-runner-go -t unfold-build-runner-go:1 .
```

The CI pipeline runs a harmless fixture through the same image with the same core isolation flags.

## Start the worker process

Install the app requirements on the separate worker host, then configure environment variables without committing them to source control:

```bash
python -m pip install -r requirements.txt
export APP_ENV=production
export DATABASE_URL='YOUR_SERVER_SIDE_POSTGRES_CONNECTION'
export UNFOLD_BUILD_RUNNER_IMAGE=unfold-build-runner:1
export UNFOLD_BUILD_RUNNER_NATIVE_IMAGE=unfold-build-runner-native:1
export UNFOLD_BUILD_RUNNER_DOTNET_IMAGE=unfold-build-runner-dotnet:1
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
- a 64 MB home tmpfs owned by the unprivileged container UID and mounted `noexec,nosuid,nodev`
- a separate 128 MB build tmpfs owned by the same UID and mounted `exec,nosuid,nodev` so compilers can create and run temporary test binaries without changing the read-only source mount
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


## Supported polyglot profiles

The worker selects a fixed image from the validated snapshot. The project cannot select a Docker image or inject arbitrary Docker arguments.

- **Default profile:** Python syntax and standard-library unittest, Node syntax for dependency-free JavaScript, JSON/TOML, HTML/CSS parsing and Bash syntax checks.
- **Native profile:** Ubuntu 24.04 LTS with GCC/G++, CMake, Ninja and Make. It compiles/runs a single C17/C++20 program, or builds a multi-file C/C++ project with CMake or Make. If CTest or a Makefile test/check target is declared, the runner executes it. Programs run only in the disposable container under the same CPU, memory, process and wall-clock limits.
- **.NET profile:** Microsoft .NET 10 LTS SDK. It builds package-free .NET projects using the SDK's local framework packs. It runs a single declared console executable after a successful build. NuGet package references and package downloads are rejected because these images run offline.

C/C++ dependencies must already exist in the approved native image. Multi-file projects should supply a CMakeLists.txt or Makefile. .NET projects should target net10.0 and avoid PackageReference until a separate dependency profile with a vetted lockfile, package cache and supply-chain checks is approved.

Ubuntu 24.04 LTS is selected as a stable toolchain base; the profile uses its packaged GCC, CMake and Ninja. The .NET image uses Microsoft's official .NET 10 SDK image, which is Ubuntu-based and supported as an LTS SDK. This profile selection is not an endorsement to use arbitrary images supplied by contributors.


## Privileged worker host hardening

The worker process controls the Docker daemon and therefore has host-level authority. Keep it on its own isolated VM with a dedicated OS account and no public API service. Restrict host access, firewall ingress, database privileges and audit logs. Where the selected host and Docker setup support it, evaluate Docker Rootless Mode for the daemon rather than adding the worker account to a rootful docker group. Rootless mode reduces daemon/runtime privilege but has compatibility and networking/storage prerequisites; test the worker, bind mounts and resource limits before switching.

The generated project container uses Docker's default seccomp profile unless the host daemon policy overrides it. Keep the default profile enabled; do not set seccomp=unconfined. Retain --network=none, --cap-drop=ALL, no-new-privileges, unprivileged UID, read-only source/root, bounded tmpfs and resource limits.

## Three image deployment checklist

Build all three trusted images on the same worker VM as the code version:

```bash
docker build -f Dockerfile.build-runner -t unfold-build-runner:1 .
docker build -f Dockerfile.build-runner-native -t unfold-build-runner-native:1 .
docker build -f Dockerfile.build-runner-dotnet -t unfold-build-runner-dotnet:1
```

Set all three image variables in the worker's private environment file. The default example file lists the exact names. Run `python -m scripts.production_preflight --role worker` after the API has applied database migrations; this checks Docker and the configured runner images. Preflight does not run an actual customer build.


Runnable shell and JavaScript tests must live under the project `tests/` directory. The default profile runs up to eight dependency-free Node test files (`*.test.js`, `*.spec.js`) and up to eight Bash scripts under `tests/`; it does not run arbitrary root-level shell scripts. These commands execute inside the disposable no-network container, not on the worker host.


The Go profile uses the official Go 1.27 Bookworm image, requires a root go.mod file, and disables GOPROXY, GOSUMDB, toolchain downloads and workspace mode. It rejects third-party module directives, vendor folders and non-empty go.sum files. It runs standard-library tests and builds offline.

The .NET 10 profile receives a bounded 1 GiB memory limit, 128 PID limit and 1024 open-file limit because the SDK has a larger process footprint than the small Python/Node and native compile profiles. The other two profiles remain at 512 MB, 64 PIDs and 64 open files. All profiles retain one CPU and the same no-network, non-root, read-only-root, dropped-capabilities boundary.
