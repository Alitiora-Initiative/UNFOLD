# UNFOLD unified polyglot backend architecture

## Purpose and delivery truth

UNFOLD uses one backend control plane with independently isolated execution families. The
100-language assignment list is maintained as data in
`config/polyglot-languages.json`; `app/polyglot_registry.py` validates that catalogue
and `app.capabilities.public_capabilities()` exposes its versioned, non-secret view.

A catalogue entry is an architectural assignment, not evidence that a compiler, daemon,
database, license, host or security review is already available. Two statuses are kept
separate:

- `stage` records runner/toolchain readiness: `active`, `ci_pending` or `planned`.
- `subsystem_status` records whether the exact assigned backend component is integrated:
  `integrated` or `planned`.

At this revision, 7 language toolchain/runtime capabilities from the 100-language
catalogue are available, 3 (Rust, Solidity and Zig) are awaiting their current
image/fixture CI, and 90 are planned. Only Python (FastAPI orchestration), SQL/PLpgSQL
(PostgreSQL persistence, RLS and transaction procedures), and Bash (operator automation)
are marked as integrated for their exact catalogue subsystem assignments. UNFOLD also
has a separate TypeScript runner profile from the earlier Phase 7 work; TypeScript is
additional to, and not counted among, the 100 languages in this catalogue. C/C++, Go
and C# have isolated Build & Verify language profiles; this does not mean the requested
C sandbox daemon, C++ inference bridge, Go queue coordinator or Roslyn analyzer have
already been integrated into the live API data paths. Batch 1 now has executable source
packages for Rust, C++, C, Zig and x86-64 Assembly under `systems/batch1/`. The Rust
gateway, mmap parser, namespace launcher and SIMD kernel remain optional/standalone
components until each is connected to its assigned UNFOLD service and passes owner-
scoped end-to-end tests. The Zig runner is registered as CI-pending; its subsystem
remains planned until the scanner is wired into ingestion/materialization.

## One control plane, multiple worker families

The services are grouped by shared operational and security boundary, not by making
100 separately privileged network services. A 100-process topology would multiply
failure modes, secrets, deployment cost and network attack surface without improving
language isolation.

1. **Control plane:** FastAPI validates identity, owner scope, schemas, budgets, project
   snapshots and job requests. Python remains the orchestration implementation until a
   replacement gateway proves parity. Rust is the planned memory-safe gateway and
   security-critical transport implementation; it must not become a second authorization
   source.
2. **Durable data plane:** PostgreSQL is the shared production source of truth. SQLite
   remains a local single-user backend. Migrations, advisory locks, RLS, transaction
   boundaries, the usage ledger, immutable snapshot rows and the durable Build & Verify
   queue stay in one governed schema. Workers use narrow server-side database roles.
3. **Queue and event plane:** the existing queue is the authoritative job state machine.
   Go is the planned distributed scheduler/worker coordinator. Erlang/Elixir/Gleam/Pony/
   Occam/Limbo are specialized supervisor, event, routing and IPC adapters behind
   versioned contracts; they do not create competing queues or ledgers. Database outbox
   records provide durable event publication and idempotent consumers.
4. **Execution plane:** a separate worker host claims an owner-scoped immutable job and
   starts a disposable, non-root, network-disabled container from a fixed operator-owned
   image. The core API never executes submitted source. Each language adapter receives
   only the staged source, a bounded scratch filesystem and a fixed verifier command.
5. **Inference plane:** the existing explicit Hugging Face provider route and local
   llama.cpp endpoint remain the only model-routing authorities. C++/Carbon/Mojo/Assembly
   and numerical workers can optimize local inference and embeddings behind a stable
   request/response contract; they cannot silently select providers, change tenant
   budgets or fabricate a response when a provider fails.
6. **Analysis and proof plane:** parser, linter, taint, schema, dependency and formal
   verification workers return structured evidence. A missing toolchain, unavailable
   proof checker or unsupported language is a failed/unsupported check, never a
   successful no-op.

## How the language families complement one another

| Tier | Shared responsibility | Languages and assigned components |
|---|---|---|
| 1 | API security, isolated runtime, inference, ingestion, snapshot integrity and numeric kernels | Rust, C++, C, Zig, Assembly, Ada, D, Nim, Odin, V, Carbon, Mojo, C3, Hare, Forth, Fortran, Pascal, Object Pascal, Modula-2, Oberon |
| 2 | Queue scheduling, supervision, event delivery, distributed indexing and IPC | Go, Erlang, Elixir, Gleam, Pony, Crystal, Scala, Java, Kotlin, Clojure, Ballerina, Occam, Chapel, X10, Limbo |
| 3 | Project analyzers, language adapters, enterprise ingestion, metadata and local worker integration | C#, F#, Visual Basic .NET, Groovy, JRuby, Jython, Ceylon, Fantom, Gosu, Swift, Objective-C, Vala, Genie, Haxe, Dart |
| 4 | Static security, schema contracts, proof checking, policy evaluation and logic resolution | Haskell, OCaml, Standard ML, ReasonML, ReScript, Elm, PureScript, Idris, Agda, Coq, Lean 4, Racket, Scheme, Common Lisp, Emacs Lisp, Prolog, Mercury, Datalog |
| 5 | Embedding analytics, anomaly detection, latency prediction, cost modeling and telemetry | Python, Julia, R, MATLAB, GNU Octave, Wolfram Language, SAS, SPSS Syntax, Stan, J, APL, K (kdb+) |
| 6 | Host automation, migration orchestration, credential scrubbing, ingestion and embedded rules | Bash, Zsh, PowerShell, Perl, Raku, Ruby, PHP, Lua, Luau, Tcl, AWK, Sed |
| 7 | Primary relational database, enterprise connectors, knowledge graphs, audit anchoring and hardware hashing | SQL/PLpgSQL, T-SQL, PL/SQL, Cypher, SPARQL, Solidity, Vyper, Verilog |

The JSON catalogue is the authoritative per-language map for the exact component name and
assignment. This table describes integration families; it does not imply every language
runs in one executable or shares a process.

## Source materialization versus executable verification

Code Studio's ProjectFile path allowlist accepts source-file extensions for all 100
language families so those files can be generated, persisted in immutable versions and
exported without pretending that a runner is present. This is a storage/materialization
capability only. The isolated Build & Verify worker independently checks a narrower
operator-reviewed suffix/profile allowlist. Unsupported or mixed-language source projects
fail closed; they are not silently marked successful and their code is never executed by
FastAPI. A language becomes executable only after its compiler, analyzer, pinned image,
offline dependency policy, test fixture and sandbox checks are all provisioned.


## Merge duplicate concerns into common services

The following responsibilities intentionally share contracts and durable state:

- **Parsing and normalization:** D, Pascal, Genie, Emacs Lisp and Standard ML are adapters
  to one ingestion pipeline. Each produces normalized, bounded text segments with source
  provenance; the ingestion service owns chunk IDs and deduplication.
- **Static analysis and schema checks:** Nim, C#, F#, Haskell, OCaml, Jython, JRuby,
  ReScript, ReasonML and Dart are analyzer adapters. They return a common finding DTO
  (rule ID, severity, path, byte/line range, safe message, tool version). No analyzer writes
  directly to project tables.
- **Formal assurance:** Idris, Agda, Coq and Lean verify separate invariants in one
  evidence pipeline. A proof result is bound to the exact schema, migration or snapshot
  digest and toolchain version; a timeout or missing proof is not a proof.
- **Identity and policy:** Rust JWT verification, Datalog policy evaluation, Gosu quota
  rules and Haskell allow-list compilation contribute evidence to one authorization
  decision. Supabase JWT signature/issuer/audience/expiry verification and the database
  owner predicates remain the authority; a policy adapter cannot broaden access.
- **Queue and event delivery:** Go, Erlang, Elixir, Gleam, Pony and Limbo share a single
  job/event schema. The PostgreSQL queue and outbox remain durable truth; brokers are
  delivery accelerators, not a second system of record.
- **Inference and vector work:** C++, Mojo, Assembly, Carbon, Fortran and Julia share one
  embedding/model request contract. The API owns reservation, provider selection and
  output validation. Numerical components return bounded vectors or scores and cannot
  commit workspace snapshots.
- **Usage and telemetry:** Ada/Pony/APL/J/Stan/R/MATLAB/Octave/Wolfram/SAS/SPSS/Kdb
  components consume derived or owner-scoped metrics. The transactional usage ledger
  remains the accounting source; analytics never mutate balances or authorize requests.
- **Enterprise databases and graphs:** T-SQL and PL/SQL are read-only ingestion adapters
  unless a tenant explicitly authorizes a separately reviewed write connector. Cypher and
  SPARQL project relationships from versioned events; they do not replace PostgreSQL
  ownership checks.
- **Cryptographic anchoring:** Solidity and Vyper can anchor a digest of an already
  committed snapshot/audit batch. The chain transaction is an external attestation only;
  it is not the primary database, a rollback mechanism or proof that the source is safe.
  Verilog acceleration is an optional hash/scanning implementation and must pass the same
  software known-answer vectors before it is trusted.

## Cross-language contract

All worker families use a versioned job envelope with these logical fields:

- `contract_version`, `job_id`, `owner_id`, `project_id`, `project_version`,
  and the immutable `snapshot_digest`
- the fixed `runner_profile`, `language_id`, `component_id`, `toolchain_id` and
  the declared check stage
- bounded source manifest, resource policy, deadline and cancellation/lease token
- a correlation ID and idempotency key

Results contain a typed status, tool and version, bounded findings, bounded redacted logs,
exit code, duration and the same snapshot digest. UNFOLD stores a result digest over the
contract version, job ID, owner, project, immutable version, snapshot digest, runner profile
and terminal result fields. The caller verifies the worker lease, job owner, digest and
terminal-state transition before persisting a result. Workers cannot
choose Docker images, commands, mounts, host paths, environment variables or network
rules from project input. Contract evolution is additive and versioned; unknown versions
fail closed.

Use the existing PostgreSQL queue and outbox as the canonical coordination path. When a
message broker is introduced, publish from the outbox, deduplicate on event ID, and keep
the database transaction and job transition authoritative. Never hold a tenant quota lock
while waiting for inference or a compiler process.

## Security and data invariants

- **No API execution:** FastAPI validates and enqueues; only the separate Build & Verify
  worker host controls Docker. The Docker socket is never mounted into a project container.
- **Container boundary:** no network, no credentials, read-only root and source mounts,
  non-root UID, dropped capabilities, no-new-privileges, seccomp, bounded tmpfs, CPU,
  memory, PIDs, file descriptors, wall time and output.
- **Tenant boundary:** the verified JWT subject supplies owner identity. Every project,
  version, build-job, usage and embedding-cache read/write is scoped to that owner.
  PostgreSQL RLS and revoked public table privileges remain enabled. Worker operations
  use explicit owner IDs from the durable job, never caller-supplied source metadata.
- **Budget boundary:** reserve tokens/requests before paid inference using the existing
  per-owner atomic database reservation. Settle actual/estimated usage once with an
  idempotency key. Provider errors release or reconcile the reservation and return a
  typed failure. Analytics workers cannot change the ledger.
- **Snapshot boundary:** a successful, validated model result creates a new immutable
  version with its content digest. An inference failure creates no saved snapshot.
  Restoring an earlier version materializes a new version and preserves all intervening
  history.
- **Key boundary:** no signing key, provider credential, database URL or host secret enters
  a worker's project environment. Solidity/Vyper verification in Build & Verify has no
  RPC, deployment, wallet or transaction-signing permission.
- **Audit boundary:** every build, proof, schema migration and optional external anchor is
  correlated to an immutable source version and toolchain. Logs are redacted and bounded.

## Rollout and merge gates

1. Keep the existing Python, PostgreSQL and Docker worker paths as the compatibility
   baseline. Do not replace them with a second gateway or queue until parity tests pass.
2. Treat Rust and Solidity image builds as CI-pending until each trusted image
   builds and its fixture passes in the same CI run.
3. Integrate one worker family at a time. Each family needs a pinned toolchain, image digest,
   SBOM, vulnerability scan, offline dependency cache, fixture, timeout/output/resource
   tests, cancellation tests and a security review.
4. Provision production worker hosts separately from the public API and run a real,
   owner-scoped end-to-end job before marking a profile production-ready.
5. Apply database migrations only through the versioned migration runner. Backups,
   restore rehearsals and cross-tenant negative tests are release gates.
6. Merge the polyglot foundation only when the current PR head has green required CI
   checks. A passing Python suite alone is insufficient when an isolated runner image failed.

## Current scope boundary

This defines backend services, persistence, worker execution and cross-language
contracts. The next implementation increments should target the shared worker contract,
SQL/tenant negative tests, proof/result provenance and the first genuinely integrated
language-specific subsystem; the remaining catalogue entries stay explicitly planned
until implemented and tested.
