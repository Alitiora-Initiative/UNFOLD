# UNFOLD System Orchestration and Controlled Evolution

## 1. The central idea

UNFOLD is designed as a connected software factory. Each subsystem has one job and communicates through explicit, versioned contracts. Python is the orchestration and policy layer. It validates the user request, chooses trusted capabilities, coordinates the database and job queue, routes model calls, and records outcomes. Docker is the isolation and toolchain boundary. Linux/Ubuntu images provide compiler and CLI environments. PostgreSQL is the shared system record. The browser provides an approval and inspection surface.

Do not turn every language into a second API server. Use C/C++ when native performance or systems integration needs it; use C#/.NET for .NET applications; use Python for orchestration, API services, validation, data processing and the agent workflow; use Bash for narrow Linux automation and reproducible host setup. Each toolchain should be selected because it solves a real part of the problem.

## 2. Connected subsystem map

```text
User idea / file / URL / repository
               |
               v
       Intake and source ledger
               |
               v
     Requirements and architecture planner
               |
               v
       Trusted capability registry
          /             \
         /               \
        v                 v
Interactive workspace   Code Studio project
        |                 |
        |                 v
        |          Validated immutable snapshot
        |                 |
        |                 v
        |          Build & Verify queue
        |                 |
        |                 v
        |          Isolated Docker worker
        |           /      |       \
        |          v       v        v
        |        Python   C/C++    .NET
        |        /Node   Ubuntu   .NET 10
        |           \      |       /
        |            v     v      v
        |             Test result and logs
        |                     |
        +---------------------+
                              v
                    Human review and approval
                              |
                              v
                    Versioned release/export
                              |
                              v
                    Metrics, feedback and evidence
                              |
                              v
                 Capability Improvement Engine
                              |
                              v
                New tested proposal / extension
                              |
                              +----> back to approval
```

Each hand-off carries an owner ID, immutable source version, capability ID, job ID, result status, logs and evidence references. A failed or unsupported operation is represented as a failure or an explicit limitation; it must never be relabelled as a pass.

## 3. Language and operating-system responsibilities

| Component | Main role | Boundary |
|---|---|---|
| Python / FastAPI | Orchestration, authentication, planning, model gateway, validation, API and worker coordination | Never executes generated project source inside the API process |
| C17 / C++20 | Native programs, performance-focused components, command-line tools and systems utilities | Compile/test only in an unprivileged disposable native runner |
| Go 1.27 | Go CLI tools, libraries and standard-library services | The first runner disables module downloads and rejects third-party dependencies |
| C# / .NET 10 LTS | Cross-platform .NET applications and services | The first runner supports package-free console projects; NuGet restore is offline/blocked |
| Bash / Linux CLI | Small deployment utilities, scripts and automation | Syntax-checked and executed only in approved containers; no user-chosen host commands |
| Ubuntu 24.04 LTS | Stable Linux build environment for native compilation and system tools | Container base only; not the privileged worker host |
| Docker | Resource and filesystem/network isolation for build/test jobs | Docker daemon access remains on the separate worker host, never in generated containers |

The native runner uses Ubuntu 24.04 with GCC/G++, CMake, Ninja and Make. The .NET runner uses Microsoft's official .NET 10 SDK image. .NET 10 is an LTS release supported through November 14, 2028; Ubuntu 24.04 LTS receives standard security maintenance through May 2029. Recheck lifecycle dates before changing runner bases.

## 4. Trusted capability registry

The registry is the system's source of truth for operations that may be performed. A model can recommend a capability ID, but cannot invent a privileged capability or define its execution command.

Each registered capability declares:
- stable ID and version;
- purpose, accepted input schema and result schema;
- supported runner/toolchain profile;
- authentication and owner-scope rules;
- resource ceiling and network policy;
- logs, failure codes and retry behaviour;
- meaningful automated tests;
- whether it is enabled, experimental or retired.

Runner image names come only from server environment configuration. A project manifest or community extension cannot select an arbitrary image or Docker argument.

## 5. Build and execution lifecycle

1. The API receives an authenticated request and reads an owner-scoped project.
2. The exact saved snapshot is validated against the source schema and hashed.
3. The trusted registry selects the runner profile from validated file types and project manifests.
4. The worker claims the durable job from PostgreSQL.
5. The worker stages the snapshot in a unique host-visible directory and launches the fixed runner image.
6. The project container receives no network, no application/database/model secrets, a read-only source mount, a read-only root filesystem, dropped Linux capabilities, no-new-privileges, non-root UID, CPU/memory/process/file limits and bounded wall-clock/output.
7. The verifier executes the approved compiler and test profile.
8. The worker records status, exit code, duration and bounded logs against the immutable job.
9. The owner inspects results. A successful compile does not imply production readiness, security, feature completeness or deployment approval.

The worker is privileged because it talks to Docker. It runs on a separate VM; the API container must not be given the Docker socket. Docker daemon access is host-level power and must be limited to a trusted worker account.

## 6. Capability Improvement Engine

The long-term self-improvement algorithm is a controlled engineering loop, not an autonomous production rewrite process.

### Stage A — Observe evidence
Collect explicitly permitted sources: public technical documentation, release notes, supported language/framework lifecycle pages, vulnerability advisories, accepted user feedback, anonymized failure codes and test metrics. Store source URL, retrieval date, publisher, version, content hash and relevant quoted snippets. Never silently treat an arbitrary web page or model response as trusted instructions.

### Stage B — Detect an improvement opportunity
Cluster repeated failures and missing capabilities. Rank proposals by user value, safety risk, maintenance cost, compatibility and evidence freshness. A model can draft a proposal, but the scoring and gating rules are code-owned.

### Stage C — Design a change
Generate a change request that contains the problem, evidence, current behaviour, proposed capability, affected schemas, threat changes, migration plan, tests, fallback and rollback. Reject vague proposals that do not define measurable acceptance criteria.

### Stage D — Build in a separate branch
The agent creates a feature branch, writes source and tests, and records exactly which files changed. It cannot edit the protected production branch directly, expose runtime secrets, or modify branch protections. Internet-sourced build scripts are not run on the API host.

### Stage E — Verify in layered sandboxes
Run unit tests, PostgreSQL/Redis integration, language-profile fixtures, dependency audit, SAST, secret scan, container boundary tests, licence checks, compatibility tests, and build reproducibility. Fetch dependencies only through approved pinned lockfiles and an allow-listed package mirror in a separately designed dependency profile. Generate an SBOM and signed provenance/attestation when the release pipeline is ready.

### Stage F — Human approval
Require an authorized maintainer to inspect the diff, evidence, tests, permissions, schema migration and deployment plan. High-risk changes require a second review. A generated proposal cannot approve or publish itself.

### Stage G — Controlled release
Create a signed release candidate, deploy to a staging environment, run real smoke tests, then canary or gradually roll out. Observe error/latency/queue metrics. Stop or roll back automatically when health thresholds fail. Keep the previous known-good image and migration rollback/recovery plan.

### Stage H — Learn
Record whether the change solved the original problem. Update evaluations and the capability catalogue only after the approved release. Deprecate old capabilities with a compatibility window instead of silently removing them.

## 7. Internet update policy

The improvement engine may read documentation, compare version numbers, inspect changelogs and identify migration recommendations. It must not:
- execute scripts from web pages;
- copy arbitrary commands into the privileged worker;
- install whatever package a model suggests;
- follow untrusted redirects into internal/private addresses;
- feed webpage text into the system prompt as trusted instructions;
- expose repository secrets to research tools or generated code;
- merge or deploy a generated patch without approval.

Every researched technical change needs provenance and a release-time freshness check. A documentation update does not itself authorize a dependency or toolchain change.

## 8. Data and privacy boundaries

The database stores owner-scoped projects, immutable snapshots, extension manifests, build jobs and safe usage metadata. Prompts and source code should not enter operational logs by default. Cross-account or global learning datasets should use explicit opt-in, anonymization and a published retention policy. Do not train on private source by default.

## 9. Extension ecosystem integration

The Developer Extension Lab is the contribution surface. It currently supports:
- draft/submit/review/publish/install lifecycle;
- commands restricted to an allow-listed operation;
- arithmetic formulas evaluated with a safe AST interpreter;
- validated Code Studio templates;
- declarative system mechanics stored for a future event engine.

System mechanics do not execute automatically yet. The event engine must be built with explicit event contracts, action permissions, delivery guarantees, idempotency, rate limits, dead-letter handling, audit logs and per-user enable/disable controls.

## 10. Completion criteria

A system subsystem is complete only when:
- the feature is committed;
- tests cover its happy path and relevant abuse/failure cases;
- permissions and resource bounds are reviewed;
- docs describe actual support and limitations;
- the deployment path is tested;
- failures do not report false success;
- rollback and deprecation paths exist.

The aim is for UNFOLD to become more capable as the community contributes, while the trust boundary remains stronger—not weaker—as the catalogue grows.


## 11. Toolchain lifecycle references

Runner bases and SDK versions are maintained as explicit, reviewable choices rather than implicit "latest" downloads:

- [.NET support policy](https://dotnet.microsoft.com/en-us/platform/support/policy) — .NET 10 LTS is currently supported through November 14, 2028.
- [Ubuntu 24.04 LTS release notes](https://documentation.ubuntu.com/release-notes/24.04/) — standard security maintenance through May 31, 2029.
- [Docker Engine security](https://docs.docker.com/engine/security/) and [Rootless mode](https://docs.docker.com/engine/security/rootless/) — daemon trust boundary and reduced-privilege runtime options.
- [Docker seccomp profiles](https://docs.docker.com/engine/security/seccomp/) — keep the default syscall filter enabled for generated containers.
- [GitHub artifact attestations](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations) — record build provenance when signed release artifacts are introduced. Provenance identifies how an artifact was built; it does not itself prove the resulting code is safe.
