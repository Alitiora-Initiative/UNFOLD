# Portable project environments

UNFOLD uses a small declarative project descriptor to make the selected build
profile and its current execution target explicit. It is a systems-workbench
contract, not a shell script, Docker Compose replacement or package installer.

## Project descriptor

Add `unfold.project.toml` to a Code Studio project:

```toml
format = "unfold.project"
format_version = 1

[project]
name = "Rust fixture"
stack = "Rust"

[environment]
runner_profile = "rust"
target = "linux-x86_64"
dependency_policy = "registered-profile"
```

The project identity must exactly match the saved Code Studio project. The
runner profile must match the source-detected profile in UNFOLD's trusted
capability registry. The current target is `linux-x86_64` because the
seven existing Build & Verify images run as Linux containers on x86-64 workers.
A native Windows or macOS desktop application does not mean the current
container toolchains build Windows/macOS targets.

The schema is deliberately closed. It rejects unknown fields and does not allow
user-supplied executable commands, shell launchers, Docker images, image tags,
mounts, host paths, environment secrets, network permissions or package-source
configuration. Verification commands remain fixed and owned by the registered
runner profile.

## Generated environment lock

Download the environment lock for an owned saved project:

```http
GET /api/projects/{project_id}/environment-lock
```

The route requires the current authenticated project owner. It returns
`unfold.environment.lock.json`, containing the descriptor digest,
target OS/architecture, trusted runner profile/reference, the profile's declared
limitations, offline dependency policy and fixed verification plan. Its
`X-UNFOLD-Environment-Lock-SHA256` header is the canonical semantic
lock digest; `X-UNFOLD-Environment-Lock-File-SHA256` hashes the exact
downloaded JSON bytes.

The lock binds the project declaration to the configured trusted runner
reference. The actual local OCI image/config ID is not known to the API at queue
time; the dedicated worker inspects the preloaded image and records its resolved
`sha256:` identity in execution evidence. Missing or changed runner
configuration fails closed. The lock explicitly marks image identity as
worker-resolved rather than inventing a digest.

A project may commit `unfold.environment.lock.json` beside the
descriptor. At build queue and worker validation time, UNFOLD reconstructs the
expected lock and requires the committed JSON object to match it. Duplicate
JSON object keys, non-finite values, unknown fields, a stale lock, unknown
profile or policy change are rejected rather than silently normalized. The file is not required: when
absent, the build manifest stores a deterministic queue-time derived lock and
labels it `derived_at_queue_time`. When present and exact, it is
labelled `committed_and_verified`.

## Build and result evidence

For projects with a descriptor, the versioned build manifest stores:
- the exact descriptor SHA-256;
- the environment-lock SHA-256 and lock document;
- the trusted runner profile and configured image reference;
- the target and dependency/verification policy.

The worker recomputes these values from the immutable job source before running
the verifier. It rejects a changed descriptor, lock, profile, image reference
or worker configuration. Older projects without a descriptor remain supported
with the previous source/profile manifest fields; they are not retroactively
described as environment-locked.

Completed Build & Verify result bundles include a standalone
`unfold.environment.lock.json` file when the job had a descriptor. The
bundle checksum list covers that file too.

## Portable source export and import

Download a deterministic source archive for the current saved project with
`GET /api/projects/{project_id}/download`. Import the same archive into the
current owner account using multipart upload:

```http
POST /api/projects/import
Content-Type: multipart/form-data

file=<UNFOLD source ZIP>
```

The importer validates the ZIP structure, export format/version, declared
manifest path, source paths, UTF-8 contents, each source size/hash and the
complete `SHA256SUMS.txt` coverage before writing anything to storage. It
rejects traversal paths, duplicate ZIP entries, symlinks and other special-file
entries, encrypted/unsupported compression, ambiguous manifest JSON (duplicate
object keys or non-finite constants), unexpected entries and modified source/checksum metadata. ZIP
central-directory sizes are treated as untrusted: each entry is streamed with
a hard cap on the bytes actually decompressed, and the actual byte count must
match the declared size. Archive uploads are limited to 1 MB, source files to
50 KB each and 220 KB total, and metadata entries to 32 KB. The importer
requires integer format versions and validates the final source document
against the same cross-platform file-path rules as Code Studio. The imported
descriptor and committed environment lock remain ordinary project source
files and are validated again when a build is queued.

An import creates a **new project at version 1** for the requesting owner. It
does not import the source project's earlier version history, build queue,
compiled binaries, run logs or execution evidence. A source ZIP is not a
signed publisher identity or an executable package. Import never runs code;
Build & Verify is a separate owner-approved action through a registered
isolated runner.

## Current limitations

This first schema does not yet implement:
- OCI digest resolution at project-save or build-queue time;
- complete OS/package dependency graphs or pinned package mirrors;
- Nix, Dev Containers, Compose, npm/pnpm/yarn, Python package, NuGet or
  arbitrary third-party dependency restoration;
- Windows/macOS cross-compilation or multi-architecture targets;
- signed attestations or independent bit-for-bit reproducibility verification.

A lock is therefore a verifiable profile/reference lock, not proof that two
machines have identical packages or will produce byte-identical output. Those
are later portability/reproducibility milestones and must be verified
independently before UNFOLD makes that claim.
