# Phase 7 — cryptography and smart-contract toolchains

## Purpose

Phase 7 makes cryptography development a real part of UNFOLD's project and
Build & Verify system. The Rust, TypeScript and Solidity profiles compile and
test code inside operator-owned, network-disabled Ubuntu containers. The
repository also includes a Solana Anchor example program.

These are development and verification tools. They are not a wallet, custody
service, key vault, trading system or public-chain deployment service.

## Supported cryptography toolchains

| Profile | Pinned toolchain | What the current profile tests |
|---|---|---|
| Rust | Rust 1.100.1 / Cargo | SHA-256, Keccak-256, Ed25519 signature verification and zeroizing buffers |
| TypeScript | Node.js 26 LTS / TypeScript 7.0.2 | SHA-256 and P-256 ECDSA using the built-in Web Crypto API |
| Solidity | Solidity 0.8.39 / Foundry 1.10.1 | Keccak-256 and the EVM `ecrecover` entry point in a local Forge test |
| Solana Anchor | Anchor 1.2.2 / Solana CLI 4.1.2 | A sample wallet-owned PDA profile program, with typed TypeScript client |

### Rust

The trusted Rust image pre-vendors a small, fixed crate allowlist:

- `sha2 = 0.11.3` — SHA-2 hashing
- `sha3 = 0.12.0` — SHA-3 and Keccak hashing
- `ed25519-dalek = 3.0.0` — Ed25519 verification
- `zeroize = 1.9.1` — clearing sensitive temporary buffers

The template under `ci/build_runner_rust_template` has known-answer SHA-256
and Keccak-256 tests, an RFC 8032 Ed25519 verification test and a zeroize
wrapper test. The runner rejects Git dependencies, alternate registries,
custom Cargo configuration, workspaces, custom build scripts and any direct
dependency outside that exact allowlist. The image vendors these crates while
the trusted image is built. Project builds then use Cargo offline and locked.

### TypeScript

The TypeScript runner uses the pinned global TypeScript compiler and Node.js
Web Crypto. The fixture in `ci/build_runner_typescript_fixture` checks the
SHA-256 known-answer vector and generates an ephemeral P-256 key pair to
exercise ECDSA signing and verification. No npm package is installed inside
a project job. React/JSX and arbitrary npm dependencies remain disabled.

### Solidity

The Solidity runner uses solc 0.8.39 and Foundry 1.10.1. The Foundry archive
and compiler binary are SHA-256 checked when the trusted image is assembled.
The fixture includes a local Keccak known-answer test and an `ecrecover`
entry point test. Only relative project-local Solidity imports are allowed.
Foundry FFI, filesystem permissions, external libraries, RPC endpoints,
chain forks, deployment scripts, signing and transaction broadcasts are
disabled.

### Solana Anchor example

The example at `examples/anchor/unfl_identity` demonstrates a wallet-owned
Program Derived Address (PDA) profile with create, update and close
instructions. It checks the signer, PDA seeds and stored owner, restricts
profile field sizes and permits only HTTPS or IPFS metadata URIs. It does not
hold funds, store private keys, issue tokens or sign transactions on behalf
of users. It is a starter example, not an audited identity protocol.

## Isolation model

Build & Verify continues to validate the source snapshot before selecting a
fixed profile. Generated code is never run by the FastAPI process. Project
containers have:

- no network, read-only root filesystem and read-only project source mount
- non-root UID/GID, dropped Linux capabilities and no-new-privileges
- bounded CPU, memory, PID count, file descriptors, temporary build space,
  output and execution time
- no Docker socket, cloud credential, database URL, wallet key or provider
  secret

Toolchains and approved dependencies are fetched only while the trusted
images are built. Customer project containers cannot choose their image,
change Docker arguments or download arbitrary packages.

## Build the runner images

On the dedicated Build & Verify worker host, from the repository root:

```bash
bash scripts/build_runner_images.sh
```

Configure the three additional image names in the worker's private
environment if using non-default tags:

- `UNFOLD_BUILD_RUNNER_RUST_IMAGE`
- `UNFOLD_BUILD_RUNNER_TYPESCRIPT_IMAGE`
- `UNFOLD_BUILD_RUNNER_SOLIDITY_IMAGE`

The same code version and matching images must be present on the API's
separate Build & Verify worker. Do not expose Docker daemon access to the
public API container or to project containers.

CI builds the images and runs harmless fixtures. A successful fixture is
evidence that the example compiles or tests inside that image; it is not an
independent audit of user code or cryptographic design.

## What is not enabled

This phase does not provide:

- general third-party Rust crates, arbitrary npm dependencies or external
  Solidity libraries
- public RPC access, chain forks, contract deployment or transaction
  broadcasting
- seed phrase creation, wallet import/export, custody, key recovery or
  persistent signing keys
- automatic signing, unattended transactions or production wallet access
- formal verification, audit certification or a guarantee that a passing
  contract is safe

A future wallet/signing phase needs a separate design with OS credential
storage, explicit owner approval, transaction previews and simulation,
network/contract allowlists, nonce and replay protection, spending limits,
an audit trail and an independent security review. Build & Verify must never
receive a user's wallet secret.
