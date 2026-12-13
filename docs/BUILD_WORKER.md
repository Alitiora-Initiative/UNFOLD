# UNFOLD Build & Verify worker

## What is implemented

Build & Verify uses a durable PostgreSQL queue. The API creates a job from the exact validated source snapshot and project version visible to that owner. At queue time it also stores a canonical, versioned build manifest and its SHA-256 digest. The manifest records the project/version, exact source-snapshot digest, per-file hashes and sizes, selected trusted runner profile, configured runner image reference and declared offline limitations. When a project includes `unfold.project.toml`, the manifest also embeds the validated descriptor digest and a derived `unfold.environment.lock` document; a committed `unfold.environment.lock.json` must match the same trusted declaration and registry exactly. The job also stores bounded logs, terminal status and a bounded JSON execution-evidence record. The worker claims jobs transactionally with `FOR UPDATE SKIP LOCKED`. A stale worker lease may be reclaimed once; a final stale attempt is failed. Users can inspect only their own jobs and request cancellation. A user cancellation, worker lease loss or worker database outage is reported as `cancelled`; a worker deadline is reported as `timed_out` even though the worker sends a native cancellation request to terminate the running process. The daemon result carries separate `cancelled` and `timed_out` flags, so a cancelled child is not misreported as an ordinary non-zero exit.

Every job response exposes a SHA-256 digest of the exact stored `source_json` snapshot. On completion, the worker records the selected profile, execution backend, project version, worker attempt, start time and relevant execution limits. For Docker, it first resolves the configured local image tag to a `sha256:` image ID and runs that ID with `--pull=never`. If the configured image is missing, the job fails closed; it never downloads an image during a customer build.

Before executing a new-format job, the worker parses the stored manifest, reconstructs it from the immutable source JSON and project/version fields, recomputes the canonical SHA-256, and checks the persisted runner profile and image reference. It also requires the worker's configured runner reference to match the queue-time value. Any partial manifest, digest mismatch, source change or configuration mismatch fails closed before user code runs. Rows created before manifests were introduced have an empty manifest; they may continue through the legacy source-driven registry path, and their evidence is labelled `legacy_unmanifested` rather than being retroactively presented as locked.

The environment lock binds the declared project target and offline dependency policy to a trusted runner profile/reference. The worker resolves and records the local image ID at execution time. It is not a complete OS/package lockfile and does not prove that two hosts have identical installed toolchains. The execution-evidence record is an integrity/provenance aid, not a digital signature, trusted timestamp, SBOM or security certification. The native core-daemon backend currently does not return its provisioned rootfs image digest, and its evidence explicitly records that identity as unavailable. The FastAPI server never executes project source. The worker invokes a fixed command on a separate host, and the disposable project container is deliberately much less privileged than the worker host.

## Current verification profile

The runner is intentionally offline. It uses seven operator-built toolchain images and does not install packages inside project jobs. It currently supports:

- Python AST syntax, standard-library `unittest`, JSON/TOML, basic HTML/CSS and dependency-free JavaScript/Node tests
- C17/C++20 with GCC/G++, CMake, Ninja and Make
- Go 1.27 standard-library projects with module downloads disabled
- Package-free .NET 10 console projects
- Rust 1.100 with a fixed offline vendor set for SHA-2, SHA-3/Keccak, Ed25519 verification and zeroize
- TypeScript 7.0.2 / Node.js 26 with strict compilation and built-in Web Crypto tests
- Solidity 0.8.39 / Foundry 1.10.1 with local-EVM tests

A non-empty Python requirements file, external dependencies in package.json, third-party Go modules, unapproved Cargo crates, NuGet packages and external Solidity libraries are rejected. React/JSX, arbitrary packages, remote imports, server hosting, RPC endpoints and transaction operations remain disabled. Unsupported dependencies fail explicitly; they are never silently skipped.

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
docker build -f Dockerfile.build-runner-rust -t unfold-build-runner-rust:1 .
docker build -f Dockerfile.build-runner-typescript -t unfold-build-runner-typescript:1 .
docker build -f Dockerfile.build-runner-solidity -t unfold-build-runner-solidity:1 .
```

The CI pipeline runs harmless fixtures against the reviewed runner images and checks the language-specific test paths. Customer jobs do not pull from a registry. The worker requires all configured runner images to exist on the worker host before accepting jobs.

## Start the worker process

Install the app requirements on the separate worker host, then configure environment variables without committing them to source control:

```bash
python -m pip install -r requirements.txt
export APP_ENV=production
export DATABASE_URL='YOUR_SERVER_SIDE_POSTGRES_CONNECTION'
export UNFOLD_BUILD_RUNNER_IMAGE=unfold-build-runner:1
export UNFOLD_BUILD_RUNNER_NATIVE_IMAGE=unfold-build-runner-native:1
export UNFOLD_BUILD_RUNNER_DOTNET_IMAGE=unfold-build-runner-dotnet:1
export UNFOLD_BUILD_RUNNER_GO_IMAGE=unfold-build-runner-go:1
export UNFOLD_BUILD_RUNNER_RUST_IMAGE=unfold-build-runner-rust:1
export UNFOLD_BUILD_RUNNER_TYPESCRIPT_IMAGE=unfold-build-runner-typescript:1
export UNFOLD_BUILD_RUNNER_SOLIDITY_IMAGE=unfold-build-runner-solidity:1
python -m app.build_worker
```

The worker does not need `HF_TOKEN`, `SUPABASE_PUBLISHABLE_KEY`, or a browser API key. It does need the backend database connection to claim jobs and write their status. The API host separately needs its own Hugging Face and Supabase Auth variables.

For one-job diagnostics:

```bash
python -m app.build_worker --once
```

The worker only claims a job if a PostgreSQL connection and Docker daemon are available.

## Container boundary

The worker uses a fixed argument array; it does not interpolate user strings into a shell command. The project container is started with profile-specific but bounded memory/process/tmpfs budgets, and always with:

- `--network=none`
- read-only root filesystem and read-only source mount
- a separate 40 MiB `noexec,nosuid,nodev` artifact tmpfs owned by the unprivileged UID; it is not a host bind mount, so generated code cannot fill the worker host disk through the artifact path
- the host copies this tmpfs from the stopped container with `docker cp`, validates the archive, and removes the stopped container; no artifact bytes are read from a still-running process
- `--cap-drop=ALL` and `no-new-privileges`
- a non-root UID
- one CPU; default profiles use 512 MB/64 processes, TypeScript uses 768 MB/96 processes, and Rust/Solidity/.NET use at most 1 GiB/128 processes
- a 64 MB home tmpfs owned by the unprivileged container UID and mounted `noexec,nosuid,nodev`
- a separate 128 MB build tmpfs owned by the same UID and mounted `exec,nosuid,nodev` so compilers can create and run temporary test binaries without changing the read-only source mount
- bounded wall-clock time and captured output
- no application secrets or database connection passed into the container

The source is re-validated against the same Pydantic project schema before it is staged. The host's temporary snapshot folder is unique per run and deleted afterwards. Old containers sharing a job name are removed before a retry so a crashed worker does not leave an orphaned container behind.

## Build evidence and image identity

The PostgreSQL migrations `008_build_evidence.sql`, `009_build_manifest.sql` and `010_build_artifacts.sql` add bounded execution evidence, queue-time manifest fields and the separate artifact archive table. Migration 010 enables row-level security on `build_artifacts` and revokes direct access from PUBLIC and any configured Supabase client roles. Every artifact lookup is additionally scoped by both job ID and owner ID in the server-side queue module. Existing SQLite installations create the equivalent local artifact table additively when the queue is opened; existing queued jobs and immutable source snapshots are preserved. Legacy jobs have an empty manifest and no artifact record; they are not retroactively described as if a manifest or output archive had been recorded.

The public job record exposes:

- `source_sha256`: SHA-256 of the exact immutable `source_json` text stored when the job was queued.
- `build_manifest`: versioned `unfold.build-manifest` object containing project ID/version, source snapshot SHA-256, per-file SHA-256/size records, runner profile, configured image reference and offline limitations.
- `build_manifest_sha256`: SHA-256 of canonical JSON serialization of `build_manifest` (format version 1).
- `runner_profile` and `runner_image_reference`: the values selected from the trusted capability registry at queue time.
- `build_evidence.schema_version`: execution-evidence JSON schema version (currently 1).
- `project_version`, `runner_profile`, `execution_backend`, `started_at` and `worker_attempt`.
- Docker-specific `runner_image` and `runner_image_id`, when the worker successfully inspects the local image.
- Bounded `execution_limits` and `security_boundary` fields for the Docker backend.
- When a successful Docker build emits registered outputs, `build_evidence.artifacts` records the SHA-256, compressed size, file count and expanded bytes of the validated artifact ZIP. The archive is stored separately from the log row in `build_artifacts`; ordinary job-status responses never include the binary payload.

Evidence serialization is capped at 16 KiB, rejects non-JSON values and non-finite numbers, and is updated only by the worker that currently owns the job lease. Job reads remain owner-scoped through the existing API queries. The source and manifest digests make accidental or post-queue changes detectable and bind the recorded runner choice to the queued snapshot. The worker recomputes this contract and rejects new-format jobs if the configured image reference has drifted since queue time. They do not prove source authorship, compiler correctness, sandbox escape resistance, exact dependency reproducibility or release signing. The Docker image ID identifies the local image config used by that run; it is not a signature or a registry publisher attestation.

The native core-daemon backend records its profile, backend, source digest and requested limits, but the daemon does not yet return a content digest for the provisioned rootfs. Do not represent a native-daemon evidence record as having an image digest until the daemon exposes and verifies one.

## API endpoints

All endpoints require the authenticated owner identity when production auth is enabled:

- `POST /api/projects/{project_id}/build` — queue the current immutable version
- `GET /api/projects/{project_id}/environment-lock` — download the generated lock for a project with a valid `unfold.project.toml`
- `GET /api/projects/{project_id}/builds` — list the latest ten jobs for that project
- `GET /api/build-jobs/{job_id}` — read one job, manifest digest and owner-scoped execution evidence
- `GET /api/build-jobs/{job_id}/download` — download a deterministic ZIP result bundle after the job reaches a terminal status
- `POST /api/build-jobs/{job_id}/cancel` — cancel a queued job or signal a running worker

The result bundle contains the exact queued source under `source/`, the queue-time build manifest, execution evidence, bounded build logs, a result summary and `SHA256SUMS.txt`. On a successful Docker-backed build, it also includes `artifacts/build-artifacts.zip`, a nested deterministic archive containing only registered toolchain outputs. The artifact archive has its own manifest and checksums; the outer result checksum file also covers the nested ZIP. Artifact collection is bounded to 100 files, 16 MiB per file, 32 MiB total expanded content and 20 MiB compressed archive. The runner writes only to a 40 MiB `noexec` tmpfs inside the disposable container; the host copies from the stopped container and rejects symlinks, special files, hard-linked files, path traversal, duplicate ZIP entries, malformed metadata and digest mismatches before persistence. The worker never treats arbitrary workspace files as compiled outputs. The native core-daemon backend does not yet export compiled artifacts, so those jobs remain source/evidence bundles.

The result bundle also caps its total source payload at 220,000 bytes, canonical evidence JSON at 64 KiB, and the UTF-8 log tail at 24,000 bytes; truncation is byte-based and never cuts a multibyte UTF-8 sequence. The checksum file covers every archive entry except itself, while `X-UNFOLD-Bundle-SHA256` covers the complete ZIP response. These are integrity checks, not publisher signatures. The response includes `X-UNFOLD-Bundle-Format: unfold.build-result.v1` and `X-UNFOLD-Bundle-SHA256`, the digest of the complete ZIP response bytes. It is not a signed attestation. A running/queued job returns HTTP 409; another owner receives HTTP 404. Queue and result downloads are disabled in SQLite mode and return HTTP 503. A queued build remains queued until a worker is online. The application must not pretend that a queued job has passed.

## Operational release gate

The code and CI tests do not provision the Supabase database password, hosting environment, worker VM, local runner images, backups or SMTP delivery. End-to-end production status remains pending until the operator configures the database connection, deploys the separate worker, builds and preloads all required runner images, and runs real jobs through the deployed API. Package-based Python, React/Vite and server runtimes require reviewed, pinned prebuilt runner profiles before they can be enabled. Hostile sandbox escape tests, independent security review, signed provenance and clean-machine release tests remain separate release gates.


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

## Runner image deployment checklist

Build all seven trusted images on the same worker VM as the code version:

```bash
docker build -f Dockerfile.build-runner -t unfold-build-runner:1 .
docker build -f Dockerfile.build-runner-native -t unfold-build-runner-native:1 .
docker build -f Dockerfile.build-runner-dotnet -t unfold-build-runner-dotnet:1 .
docker build -f Dockerfile.build-runner-go -t unfold-build-runner-go:1 .
docker build -f Dockerfile.build-runner-rust -t unfold-build-runner-rust:1 .
docker build -f Dockerfile.build-runner-typescript -t unfold-build-runner-typescript:1 .
docker build -f Dockerfile.build-runner-solidity -t unfold-build-runner-solidity:1 .
```

Set all seven image variables in the worker's private environment file. Run `python -m scripts.production_preflight --role worker` after the API has applied database migrations; in Docker mode this checks the Docker daemon and verifies every configured runner reference resolves locally to an immutable image ID without pulling. Preflight does not run an actual customer build.

## Optional native core-daemon backend

Docker remains the default. The native backend is an opt-in Linux deployment path and must run on a dedicated host with the core daemon and worker under the same service account (the IPC socket is owner-only). It does not require Docker once the trusted rootfs trees are provisioned. Start with the default cgroup root and set the variables in both the daemon and worker service environments:

```bash
UNFOLD_BUILD_EXECUTION_BACKEND=core-daemon
UNFOLD_CORE_SOCKET=/run/unfold/unfold.sock
UNFOLD_CGROUP_ROOT=/sys/fs/cgroup/unfold-core
UNFOLD_SANDBOX_ROOTFS_DEFAULT=/var/lib/unfold-core/rootfs/default
UNFOLD_SANDBOX_ROOTFS_NATIVE=/var/lib/unfold-core/rootfs/native
UNFOLD_SANDBOX_ROOTFS_GO=/var/lib/unfold-core/rootfs/go
UNFOLD_SANDBOX_ROOTFS_DOTNET=/var/lib/unfold-core/rootfs/dotnet
UNFOLD_SANDBOX_ROOTFS_RUST=/var/lib/unfold-core/rootfs/rust
UNFOLD_SANDBOX_ROOTFS_TYPESCRIPT=/var/lib/unfold-core/rootfs/typescript
UNFOLD_SANDBOX_ROOTFS_SOLIDITY=/var/lib/unfold-core/rootfs/solidity
UNFOLD_SANDBOX_UID=65534
UNFOLD_SANDBOX_GID=65534
```

Provision the rootfs trees from the reviewed images with `sudo env UNFOLD_ROOTFS_DIR=/var/lib/unfold-core/rootfs bash scripts/provision_core_rootfs.sh`. Ensure the cgroup-v2 subtree is delegated to the daemon service account and exposes `cpu`, `memory` and `pids`; do not point the setting at the host root cgroup. `UNFOLD_CGROUP_ROOT` must be absolute and must resolve to the same delegated directory used by the daemon. The daemon also requires `UNFOLD_SANDBOX_EXEC` to point to its matching `unfold-sandbox-exec` binary and `UNFOLD_CORE_DATABASE` to a writable owner-only local database path.

After the daemon has started and the worker account can access its IPC socket, run `python -m scripts.production_preflight --role worker`. In native mode the preflight verifies the live daemon ping, every registered rootfs interpreter/runner entrypoint and required mountpoints/devices, and the delegated cgroup-v2 controllers. It does not perform hostile escape testing, certify the sandbox or verify a rootfs image digest. Keep Docker as the default until the native host has passed the separate real-host sandbox, PTY, cancellation and resource-exhaustion release gates.


Runnable shell and JavaScript tests must live under the project `tests/` directory. The default profile runs up to eight dependency-free Node test files (`*.test.js`, `*.spec.js`) and up to eight Bash scripts under `tests/`; it does not run arbitrary root-level shell scripts. These commands execute inside the disposable no-network container, not on the worker host.


The Go profile uses the official Go 1.27 Bookworm image, requires a root go.mod file, and disables GOPROXY, GOSUMDB, toolchain downloads and workspace mode. It rejects third-party module directives, vendor folders and non-empty go.sum files. It runs standard-library tests and builds offline.

The Rust, Solidity and .NET profiles receive a bounded 1 GiB memory limit, 128 PID limit and 1024 open-file limit. TypeScript receives 768 MB and 96 PIDs. Smaller profiles remain at 512 MB and 64 PIDs. All profiles retain one CPU and the same no-network, non-root, read-only-root, dropped-capabilities boundary.

## Rust, TypeScript and Solidity profiles

- **Rust 1.100:** Cargo.toml projects are checked with cargo fmt, cargo test, cargo build and cargo clippy. The image contains an offline vendor directory for the exact approved versions of sha2, sha3, ed25519-dalek and zeroize. Direct dependencies must be pinned exactly. Git dependencies, alternate registries, custom Cargo configuration, workspaces, custom build scripts and other crates are rejected. The job can generate a lockfile from the local vendor source when none is supplied.

- **TypeScript 7.0.2 / Node 26 LTS:** .ts files are compiled in strict mode. Runnable *.test.ts and *.spec.ts files are emitted into the build tmpfs and executed using Node. Web Crypto is built into the runtime for hashing and ECDSA tests. No npm installation is allowed; .tsx and React/Vite are not part of this profile yet.

- **Solidity 0.8.39 / Foundry 1.10.1:** Solidity projects require foundry.toml. forge build and forge test use the compiler binary already in the image with offline mode enabled. Local relative imports and local EVM tests are supported. External libraries, remappings, Foundry FFI, filesystem permissions, RPC endpoints, chain forks, deployment and transaction broadcasts are disabled.

The toolchain image build may download pinned upstream compiler/runtime artifacts and verifies the Foundry archive SHA-256. This happens while trusted images are built in CI or by the operator. The per-project container itself has no network and does not download compilers, crates, npm packages, Solidity libraries or other dependencies.

The profiles are development/test environments, not wallet custody or production transaction systems. Never put a seed phrase, private key, wallet file, RPC credential or signing secret in a project file. This runner does not expose user secrets to project containers. Real key storage, transaction signing, RPC access and deployment require separate security review, OS-backed secret storage and explicit owner authorization.
