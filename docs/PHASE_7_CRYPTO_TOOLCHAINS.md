# Phase 7 — cryptography, smart contracts and local developer tools

## Purpose

Phase 7 extends UNFOLD with dedicated Rust, TypeScript and Solidity
Build & Verify profiles, an example Solana Anchor program, and an optional
local Ubuntu terminal prototype for the installed desktop application.

The language profiles run in separate operator-owned Docker images. The
interactive terminal is a distinct local-desktop feature with a separate
container image and security boundary. Neither feature gives generated
projects access to the FastAPI process, desktop sidecar secrets or host
Docker socket.

## Cryptography Build & Verify profiles

| Profile | Pinned tools | Validation |
|---|---|---|
| Rust | Rust 1.100.1 / Cargo | Formatting, Clippy, release build, tests; approved offline crypto crates |
| TypeScript | Node.js 26 LTS / TypeScript 7.0.2 | Strict type-check and local tests using built-in Web Crypto |
| Solidity | solc 0.8.39 / Foundry 1.10.1 | Contract compilation and local-EVM Foundry tests |
| Go | Go 1.27 | Offline stdlib tests/build |
| .NET | .NET 10 | Package-free console builds |
| C/C++ | Ubuntu GCC/CMake | Native build and local tests |

### Rust cryptography

The trusted Rust image pre-vendors a limited, pinned set:

- `sha2 = 0.11.3` — SHA-2 hashing
- `sha3 = 0.12.0` — SHA-3 and Keccak hashing
- `ed25519-dalek = 3.0.0` — Ed25519 signature verification
- `zeroize = 1.9.1` — clearing temporary secret buffers

The CI fixture checks SHA-256 and Keccak-256 known-answer vectors, verifies
an RFC 8032 Ed25519 test vector and exercises a zeroizing buffer wrapper.
Direct dependencies must use the exact allowlisted versions. Git dependencies,
alternate registries, custom Cargo configuration, workspaces, custom build
scripts and other crates are rejected. Trusted images vendor the dependencies
before project jobs run; project jobs use Cargo offline and locked.

### TypeScript cryptography

The pinned TypeScript compiler and Node.js Web Crypto API support strict
compilation and local tests for hashing and ECDSA signing/verification. The CI
fixture checks a SHA-256 vector and performs an ephemeral P-256 sign/verify
round trip. The current runner supports plain TypeScript only. It does not
install arbitrary npm packages or build React/JSX projects.

### Solidity and smart contracts

The Solidity profile uses solc 0.8.39 and Foundry 1.10.1. The compiler and
Foundry archives are SHA-256 verified during trusted image construction.
The fixture checks the Keccak-256 empty-input vector and the EVM
`ecrecover` entry point inside a local Forge test.

Only relative imports inside the submitted project are allowed. External
libraries, remappings, Foundry FFI, filesystem permissions, RPC endpoints,
chain forks, deployment, signing and transaction broadcasts are disabled.
Compiling and passing tests is not a smart-contract security audit.

### Solana Anchor example

`examples/anchor/unfl_identity` is a starter example of a wallet-owned
Program Derived Address profile with create, update and close instructions.
It demonstrates signer/owner checks and bounded profile fields. It is not
audited, deployed or connected to a live network. The standard Build & Verify
Rust allowlist does not include Anchor dependencies. The optional terminal
image includes Anchor tooling, but its no-network environment does not
guarantee every Anchor dependency is pre-cached; do not treat the sample as a
verified, one-click Anchor build yet.

## Build isolation

Build & Verify selects images from a trusted, fixed capability registry.
Projects cannot select Docker images, arguments or environment variables.
Each project job uses:

- no network access and a read-only root filesystem
- a read-only source mount and bounded writable tmpfs build locations
- a non-root UID, dropped Linux capabilities and no-new-privileges
- bounded CPU, memory, PIDs, file descriptors, runtime and output
- no Docker socket, user home directory, database URL, cloud credential,
  provider key or wallet secret

Use `bash scripts/build_runner_images.sh` on the dedicated Docker worker
host to assemble the seven trusted Build & Verify images. The image build
may retrieve the pinned compiler/runtime artifacts and pre-vendor the
approved dependencies; customer jobs remain offline.

## UNFL Terminal prototype

The separate first-party terminal prototype is documented in
[Terminal architecture](TERMINAL_ARCHITECTURE.md). It is provided only
inside the installed Tauri desktop app and requires Docker Engine or Docker
Desktop on the user's machine. It runs a fixed Ubuntu image with a PTY,
non-root user, disabled network, read-only container root, no added
capabilities and bounded CPU/memory/process/file descriptors. A 16 MiB output
cap stops unusually noisy sessions.

The terminal uses a persistent Docker volume and seeds a per-workspace offline
npm cache with the pinned Anchor TypeScript client packages. It currently has
no enforced per-user disk quota, no automatic session idle timeout, and its
xterm renderer is fetched from a pinned CDN. The image must be built manually. It is a
local single-user prototype, not a hosted/multi-tenant terminal service.
These constraints remain release gates.

## What Phase 7 does not provide

No wallet custody, seed-phrase creation/recovery, persistent signing key,
hardware-wallet support, real transaction signing, RPC connectivity,
deployment, transaction broadcasting, automated trading or formal contract
verification is enabled.

A future online chain integration must be designed separately around
OS-backed credential storage, explicit owner approval, transaction previews
and simulation, network/contract allowlists, nonce/replay controls, spending
limits, audit records, emergency disablement and independent security review.
Build & Verify containers must never receive wallet secrets.

## Verification and rollout

CI must build and exercise each runner image with harmless fixtures under
the same no-network, non-root container restrictions used in production.
Desktop-host compilation must also pass after Tauri/terminal changes. The
production worker needs all seven matching runner images built and configured
before the new project stack choices are operational there.

Windows/macOS native installers, clean-machine Docker integration, signed
images/installers, OS credential-manager integration, encrypted local storage,
workspace-volume quotas, complete lockfiles, and a signed rollback-capable
updater remain separate release acceptance work.
