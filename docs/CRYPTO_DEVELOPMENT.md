# UNFOLD cryptography development workspace

UNFOLD supports creating and testing cryptography-focused source projects inside its offline Build & Verify system. This is a development environment; it is not a wallet, custody service, trading bot, blockchain RPC gateway or contract deployment service.

## Supported profiles

| Stack | Toolchain | What the isolated job does |
|---|---|---|
| Rust | Rust 1.100 | Format, strict Clippy, release build and tests; pre-vendored approved RustCrypto crates |
| TypeScript | TypeScript 7.0.2 and Node.js 26 LTS | Strictly compile plain TypeScript and run local tests with the Node Web Crypto API |
| Solidity | solc 0.8.39 and Foundry 1.10.1 | Compile contracts and run tests in a local EVM |

### Rust cryptography

The first offline profile includes these exact direct dependencies:

- `sha2 = 0.11.3` for SHA-2 hashing
- `sha3 = 0.12.0` for SHA-3 and Keccak hashing
- `ed25519-dalek = 3.0.0` for Ed25519 signature verification
- `zeroize = 1.9.1` for clearing sensitive temporary buffers

All approved crates and their transitive sources are vendored into the trusted toolchain image. Project jobs cannot download crates. Direct dependencies must be pinned to the exact approved versions. Git dependencies, arbitrary registry dependencies, Cargo workspaces, custom Cargo configuration and build scripts are disabled in this first profile.

### TypeScript cryptography

The TypeScript profile compiles plain `.ts` source with strict type checking and exposes the Node.js Web Crypto API. It is suitable for hash, signature, encoding and cryptographic protocol tests. The profile currently rejects JSX/TSX and external npm dependencies. React/Vite and arbitrary Node packages need a separate reviewed image and lockfile policy.

### Solidity smart contracts

The Solidity profile pins solc 0.8.39 and Foundry 1.10.1. Foundry can compile contracts and run local EVM tests. Only relative imports within the project workspace are accepted. Foundry FFI, external libraries, remappings, RPC endpoints, chain forks, filesystem permissions, deployment scripts, transaction broadcasting and private key use are disabled.

## Isolation boundary

All three project profiles run in disposable Ubuntu-based containers with:

- No network access during the customer build.
- Non-root UID and no application/database credentials.
- Read-only root filesystem and read-only project source mount.
- Linux capabilities dropped and no-new-privileges enabled.
- One CPU, bounded memory, process count, open files and temporary build storage.
- Bounded wall-clock time and captured output.

Toolchains are fetched only when trusted images are built by CI or the operator. The Solidity Foundry archive is SHA-256 checked. The Rust dependency allowlist is vendored at image build time. A project container cannot change its image, install arbitrary packages or choose Docker arguments.

## What this does not do

This phase does not generate, store or recover wallet seed phrases; it does not load wallet files; it does not sign real transactions; it does not use RPC endpoints; it does not deploy contracts; and it does not broadcast transactions. A test that verifies a public-key signature or compiles a smart contract is not the same as a secured wallet-signing system.

A future online chain-integration phase must be separately designed around OS credential-manager storage, secure key import/generation, explicit owner approval for signing, transaction preview and simulation, chain/network allowlists, anti-replay and nonce handling, spending limits, audit records, emergency disablement and an independent security review. User secrets must never be passed to Build & Verify containers.

## Current readiness status

The runner code, capability catalogue, Code Studio stack guidance, test fixtures and CI container jobs are committed to the Phase 7 development branch. A profile is not considered operational until its Docker image build and fixture tests pass in GitHub Actions and the isolated production worker has all seven trusted images configured. Production worker activation remains a separate infrastructure task.
