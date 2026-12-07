# UNFOLD Developer Extension Ecosystem

## Purpose

The Developer Extension Lab gives contributors a structured place to add reusable building blocks to UNFOLD. Its first package types are:

- **Commands** — named actions routed to an allow-listed built-in operation.
- **Formulas** — bounded mathematical expressions evaluated by a safe interpreter.
- **Templates** — validated Code Studio project documents that create ordinary owner-owned projects.
- **System mechanics** — declarative event, condition and action definitions intended for the future event engine.

An extension is a versioned manifest, not a Python file, shell script, DLL, executable, or arbitrary server plugin.

## Package lifecycle

1. A signed-in contributor creates a draft in Developer Extension Lab.
2. The API validates the JSON schema, type-specific payload, size, package slug and semantic version.
3. UNFOLD stores canonical JSON and a SHA-256 digest with an immutable package identity for that owner/slug/version.
4. The contributor submits the draft.
5. An account listed in the API deployment's `UNFOLD_EXTENSION_REVIEWER_IDS` can inspect the queue and publish or reject the submission.
6. A published extension can be installed by another account.
7. An installed formula can be evaluated; an installed template can instantiate a project; an installed command can route to an existing built-in operation.
8. Contributors make improvements as a new version, rather than silently replacing a published version.

The reviewer configuration is a comma- or semicolon-separated list of trusted Supabase user UUIDs on the API host. Do not put reviewer IDs in browser code or accept them from a request body.

## Manifest examples

### Formula

```json
{
  "schema_version": 1,
  "slug": "net-margin",
  "name": "Net margin",
  "version": "1.0.0",
  "summary": "Calculates revenue less costs.",
  "kind": "formula",
  "payload": {
    "expression": "revenue - costs",
    "inputs": ["revenue", "costs"]
  }
}
```

The formula parser uses Python's AST as a parser only. It does not call `eval`, import modules, resolve attributes, read files, or execute arbitrary Python. Supported operations are numeric constants, declared input names, arithmetic operators, and the small fixed function set `min`, `max`, `round`, and `abs`. Expressions are limited by length, AST node count, exponent range and numeric value bounds.

### Command

```json
{
  "schema_version": 1,
  "slug": "run-build-checks",
  "name": "Run build checks",
  "version": "1.0.0",
  "summary": "Queues an owner's project in isolated Build and Verify.",
  "kind": "command",
  "payload": {
    "operation": "project.run_checks",
    "inputs": [
      { "name": "project_id", "type": "string" }
    ]
  }
}
```

The command catalogue currently exposes only `project.run_checks`. The dispatcher uses the authenticated owner's project ID and queues an immutable snapshot. It does not run a shell command supplied by an extension. New operation IDs require code, schema, authorization checks, tests and review.

### Template

A template payload has `template_type: "code_project"` and a complete `project` object matching UNFOLD's Code Studio schema. File paths, source size, unsupported files and credential-looking strings are validated. Instantiation creates a normal project owned by the installing user; it does not copy another user's project record.

### System mechanic

```json
{
  "schema_version": 1,
  "slug": "notify-on-build-success",
  "name": "Notify on build success",
  "version": "1.0.0",
  "summary": "A declarative notification rule for completed builds.",
  "kind": "mechanic",
  "payload": {
    "trigger": "project.build.completed",
    "conditions": [
      { "field": "status", "operator": "equals", "value": "succeeded" }
    ],
    "actions": [
      { "type": "notify_owner", "value": "Your build completed successfully." }
    ]
  }
}
```

Mechanics are stored and validated declarations only. The event engine is not yet enabled; publishing a mechanic does not currently cause background actions. That separation prevents an unreviewed package from gaining access to lifecycle events or performing side effects.

## API surface

- `GET /api/extensions` — published catalogue, own packages, installed packages and reviewer capability.
- `POST /api/extensions` — create a draft.
- `DELETE /api/extensions/{id}` — delete an owned draft or rejected item.
- `POST /api/extensions/{id}/submit` — submit an owned draft or rejected version for review.
- `GET /api/extensions/review-queue` — reviewer-only queue.
- `POST /api/extensions/{id}/review` — reviewer-only publish/reject.
- `POST /api/extensions/{id}/install` and `/uninstall` — account-specific installation.
- `POST /api/extensions/{id}/evaluate` — evaluate an installed formula.
- `POST /api/extensions/{id}/instantiate` — instantiate an installed project template.
- `POST /api/extensions/{id}/run` — run the one allow-listed build-check command.
- `GET /api/capabilities` — inspect the public list of built-in runner profiles, commands and extension types.

All private package operations use the authenticated owner. Published packages are immutable; package versions are unique per owner, slug and version string.

## Security requirements for future extension types

No extension may:
- supply Docker images, Docker arguments, shell commands or environment variables;
- import Python modules into the API process;
- access the host filesystem, private environment variables, another tenant's data or cloud metadata;
- install packages or fetch dependencies at runtime;
- bypass the current owner's project scope or existing rate limits;
- mark its own package as reviewed or published;
- execute system mechanics until the event dispatcher has a separate capability and authorization review.

Future extension releases need package provenance, a publisher identity, compatibility range, dependency inventory, signed release metadata, automated compatibility tests, moderation/reporting tools and a rollback/deprecation policy.


## Local development and reviewers

The API environment variable `UNFOLD_EXTENSION_REVIEWER_IDS` is a comma- or semicolon-separated list of trusted authenticated user UUIDs. If it is blank, contributors can still create and submit drafts, but no account can publish packages. This is deliberate fail-closed behaviour.

For local testing, use a private development database and a test account ID; never configure an arbitrary public account as a reviewer on production.

## Code Studio toolchain profiles

The trusted server capability registry also exposes pinned offline project
build profiles. Phase 7 adds Rust 1.100.1, TypeScript 7.0.2 and Solidity
0.8.39/Foundry 1.10.1 alongside the existing Python, C/C++, Go and .NET
profiles.

A project type being listed as build-ready means its approved isolated runner
can perform the documented checks. It does not mean arbitrary dependencies
can be installed. Rust third-party crates and npm packages remain blocked in
this first iteration; Solidity external libraries, FFI, filesystem access and
remote RPC are also disabled. The extension catalog cannot add new Docker
images or shell commands by publishing a manifest.

