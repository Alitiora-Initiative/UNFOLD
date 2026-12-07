# UNFL Identity — Anchor starter

This is a real Anchor/Solana program starter for UNFOLD. It creates one
program-derived-address (PDA) profile per wallet authority. The owner can
create, update and close that profile.

## On-chain behaviour

- The PDA is derived from the fixed `profile` seed and the signing authority.
- Anchor verifies the authority signer, PDA seeds, stored owner and System
  Program account before the instruction runs.
- Profile text fields have strict byte limits.
- Metadata links accept only `https://` and `ipfs://`.
- The owner is the only signer allowed to update or close the profile.
- The profile account is closed back to its owner; there is no admin backdoor.

The example does not custody funds, store private keys, issue tokens, or
authorize transfers. It is a starter program, not an audited production
identity protocol.

## Pinned development tools

- Anchor CLI and `anchor-lang`: 1.2.2
- Solana CLI: 4.1.2
- TypeScript Anchor client: `@anchor-lang/core` 1.2.2

These versions follow the current Anchor 1.2.2 release guidance. See the
official [Anchor installation instructions](https://www.anchor-lang.com/docs/installation)
and [TypeScript client guide](https://www.anchor-lang.com/docs/clients/typescript).

## Build and test locally

From this directory, with Rust, Solana CLI 4.1.2, Anchor CLI 1.2.2, Node.js 26 and npm installed:

```bash
anchor --version
solana --version
npm install
anchor keys sync
anchor build
npm run typecheck
anchor test
```

The Anchor test script uses Node's native test runner and tsx to exercise the
profile lifecycle against a local validator. Use a disposable development
keypair and local validator first. Do not deploy this sample to mainnet without
a separate security review, explicit program-upgrade policy, and tested client.
