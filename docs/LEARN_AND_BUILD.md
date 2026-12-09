# Engineering Lab: languages, runtimes and systems development

## Purpose

UNFOLD is a cross-platform systems engineering workbench. Engineering Lab exposes registered project types through concrete Code Studio starters. It is designed for systems developers, software engineers, open-source contributors, security and cryptography learners, students, educators and technical makers.

The catalogue is a gateway into UNFOLD's engineering lifecycle. It is not a general no-code application builder, a course platform, or a promise that every compiler, operating system or runtime is already production-certified.

## Start a project

1. Open `/static/learn.html` from the workspace sidebar.
2. Choose a language or systems track.
3. Open it in Code Studio and review the complete project brief.
4. Edit requirements before submitting the generation request. A configured model provider is required.
5. For build-ready tracks, the trusted backend appends `unfold.project.toml` after validating the generated source; the model cannot choose runner images, commands or network policy. Inspect the descriptor with the source, README and tests.
6. Download the derived `unfold.environment.lock.json` from `GET /api/projects/{project_id}/environment-lock` to keep the trusted profile/target declaration with your project. A committed lock is checked against the current descriptor and runner registry.
7. Run Build & Verify only when the relevant registered profile, PostgreSQL queue and isolated worker are configured.
8. Inspect the build result and logs, refine the project, preserve a new immutable version and export the project ZIP.

Existing source projects can be imported without running them. Upload a ZIP created by UNFOLD's project export endpoint to `POST /api/projects/import`. The importer verifies the export manifest, each source-file SHA-256 and the `SHA256SUMS.txt` coverage before saving a new owner-scoped project at version 1. It rejects path traversal, duplicate paths, symlinks, encrypted archives, unexpected entries, invalid source files and modified checksums. Import preserves source files such as `unfold.project.toml` and `unfold.environment.lock.json`; it does not import the old project's version history, build jobs, compiled binaries or execution evidence. Import is source materialization only, never code execution.

## Registered engineering tracks

| Track | Registered project type | Runner / verification scope |
|---|---|---|
| C17 native utility | C (C17) native project | Ubuntu native runner; C compilation and tests |
| C++ systems library | C++ (C++20) native project | Ubuntu native runner; CMake/CTest or Make |
| Rust systems component | Rust crypto project | Offline Cargo; approved vendored dependencies only |
| Concurrent worker service | Go 1.27 CLI application | Go standard library; offline tests/build |
| Desktop support utility | C# / .NET 10 console application | Package-free .NET profile; NuGet downloads disabled |
| Developer automation CLI | Python CLI tool | Python syntax and standard-library unittest |
| Cryptographic verification | TypeScript cryptography project | Strict TypeScript and built-in Node Web Crypto; no npm packages |
| Smart-contract test project | Solidity smart contract project | Offline Solidity/Foundry build and local-EVM tests |
| Linux environment diagnostics | Ubuntu / Linux Bash CLI tool | Bash syntax and explicit shell tests in the default runner |
| Engineering dashboard frontend | Vanilla HTML, CSS and JavaScript | Static HTML/CSS/JS checks; sandbox preview supports classic scripts |

The current capability registry is authoritative. React/Vite and Python/FastAPI generation tracks do not yet have an approved dependency-enabled build profile. Do not describe them as build-ready until a reviewed frontend or Python-package runner exists. Build-ready registered tracks receive a server-generated environment descriptor; React/Vite and Python/FastAPI generation-only tracks do not receive a false build lock.

## How UNFOLD connects the systems layers

- Python/FastAPI coordinates workspace, Code Studio, API and application workflows.
- Rust owns the shared native-core direction: local IPC, PTY, process lifecycle, snapshots and sandbox integration.
- C/C++ implement selected low-level algorithms and native modules.
- Go, .NET, Rust, TypeScript and Solidity use distinct registered build profiles with their own offline dependency policy.
- Docker remains the default Build & Verify execution backend.
- The Rust core-daemon backend is opt-in and requires a dedicated, provisioned Linux host with cgroup v2 and profile root filesystems.
- Tauri is the desktop host direction; bundling and supervising the Rust daemon end-to-end remains a release gate.

This is a connected architecture with explicit boundaries. It does not mean that C++, Rust, Go, .NET and Python are dynamically loaded into a single executable or share unrestricted process memory.

## Cross-platform target and verification truth

UNFOLD targets Windows, macOS and Linux. The shared Rust core has CI compilation paths for all three operating-system families, but compile success is not proof of real-host sandbox isolation. Linux namespace/cgroup behavior, macOS Seatbelt and Windows AppContainer require dedicated real-host tests. Desktop installers, signing, notarization, upgrade/rollback and native daemon lifecycle integration remain release gates.

## Trust and safety boundaries

- Code generation is not successful compilation.
- Static analysis is not runtime verification.
- A passing container test is not a complete security audit.
- Docker remains the default Build & Verify backend; the native daemon is not a general-purpose desktop terminal yet.
- Rust and Solidity tracks do not create wallets, connect to RPC, deploy contracts or broadcast transactions.
- Never put secrets, API keys, recovery phrases or private credentials in prompts, source files or logs.
- A future encrypted vault, project publishing, collaboration and hackathon system must be separately implemented and reviewed.

## Extensions, games and community

The Developer Extension Lab supports reviewed declarative contributions. Future game-engine and downloadable asset support should begin with reproducible Godot project builds and explicit asset licence/provenance manifests. Community discussion, mentoring, hackathons and student challenges should be organised around building and reviewing real software. They are future ecosystem layers—not substitutes for the systems engineering workbench.
