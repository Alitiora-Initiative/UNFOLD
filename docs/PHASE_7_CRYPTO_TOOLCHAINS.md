# Phase 7 — offline cryptography and smart-contract toolchains

## Goal

Phase 7 adds first-class Build & Verify profiles for Rust, TypeScript and
Solidity. It extends the trusted capability registry and bounded Docker
runner; it does not execute generated code inside the FastAPI process or grant
projects access to the host.

This is developer tooling for building and testing cryptographic software.
It is not a wallet, custody service, key vault, trading system or blockchain
deployment service.

## Pinned toolchains

| Profile | Toolchain | Initial build policy |
|---|---|---|
| Rust | Rust 1.100.1 / Cargo | Standard library only; Cargo.lock is mandatory; `--offline --locked` |
| TypeScript | Node.js 26 LTS / TypeScript 7.0.2 | Strict type-check only; external npm dependencies and install scripts blocked |
| Solidity | Solidity 0.8.39 / Foundry 1.10.1 | Forge tests offline; compiler and Foundry archives are SHA-256 verified |

Tool versions are pinned in the runner Dockerfiles, not selected by project
content. Solidity and Foundry binaries are verified against fixed release
hashes while the trusted image is built. Runner containers have no network.

## Isolation

All three profiles use the existing disposable Build & Verify container
boundary:

- `--network=none`, read-only root filesystem and read-only source snapshot
- unprivileged UID/GID 65534
- all Linux capabilities dropped and `no-new-privileges`
- bounded CPU, memory, PID count, file descriptors, temporary storage, logs
  and runtime
- no Docker socket, host home directory, provider secrets or wallet keys
- compiler caches and generated artifacts go to bounded tmpfs locations

Solidity projects must pin `solc_version = "0.8.39"` in
`[profile.default]`. Foundry FFI, filesystem permissions, external dependency
declarations and RPC endpoint declarations are rejected. The Forge command
runs tests only; no Anvil RPC is exposed and no transaction is broadcast.

Rust projects must provide a root Cargo.toml and Cargo.lock with only the root
package. Third-party crates, build dependencies and workspace dependencies
are rejected until a curated, pinned crate cache and lockfile review flow are
available.

TypeScript projects are checked with the image's pinned `tsc`; package.json
must not declare external dependencies. JSX/React and runtime npm installation
remain unavailable in this initial profile.

## Project types exposed to Code Studio

- `Rust 1.100.1 systems / cryptography library`
- `TypeScript 7.0.2 application`
- `Solidity 0.8.39 smart contract`

Each profile is included in `/api/capabilities` and is selected from validated
project source paths by the trusted server-side registry. User-authored files
cannot choose a Docker image, command line, environment variable or callback.

## Worker installation

On the dedicated Build & Verify worker host, install Docker and build the
operator-owned runner images from the repository root:

```bash
bash scripts/build_runner_images.sh
```

The worker must use PostgreSQL and the same migrations as the API. Configure
the `UNFOLD_BUILD_RUNNER_RUST_IMAGE`,
`UNFOLD_BUILD_RUNNER_TYPESCRIPT_IMAGE` and
`UNFOLD_BUILD_RUNNER_SOLIDITY_IMAGE` variables only when overriding the
default trusted local image tags. Do not expose the Docker daemon to the API
container or to generated project containers.

CI builds each image and runs a small package-free fixture with networking
disabled. CI success proves that these fixtures compile/test in the runner;
it is not an independent audit of arbitrary user contracts or cryptographic
implementations.

## Not included yet

- Third-party Rust crates such as Alloy, or TypeScript packages such as viem
- React/JSX application builds and audited npm dependency installation
- Solidity contract audit, formal verification or gas/security certification
- Deployment to public testnets/mainnets, RPC access, wallets, private-key
  generation, transaction signing or broadcast
- Persistent signing keys, hardware wallet integration or OS credential
  manager
- Interactive PTY/Ubuntu desktop terminal, session broker or host shell
- Cross-platform signed desktop installers and a signed updater

A contract that compiles and passes tests may still be unsafe. The test runner
is a build boundary, not a security audit. Any future transaction capability
must require an explicit owner review, show exact network/contract/calldata/
value, apply a policy check, and use a separately designed signer boundary.
