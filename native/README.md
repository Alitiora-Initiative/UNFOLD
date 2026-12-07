# UNFOLD native systems foundation — Batch 1

This batch adds independent, executable backend components. They do not replace the Python application or execute user projects inside FastAPI. The Rust gateway is a separately configured network service; the C sandbox launcher is intended for a dedicated disposable Linux runner; the C++ GGUF utility reads model metadata directly from a read-only mapping; Zig opens every path component relative to a pinned root directory descriptor with `O_NOFOLLOW`, rejects all symlinks (a stricter policy than only rejecting escaping links), and scans credential patterns; x86-64 assembly supplies the embedding cosine kernel.

## Shared binary frame

`protocol/BINARY_FRAME.md` is the canonical version-1 contract for Unix-domain sockets and internal TCP links. The fixed header is 15 bytes, network byte order, and CRC-32/IEEE covers payload bytes only. Receivers reject malformed, unregistered, truncated, oversized and checksum-invalid frames. The document defines service IDs and a 16 MiB payload ceiling.

## Components

| Language | Source | Runtime responsibility |
|---|---|---|
| Rust | `rust/src/bin/gateway_auth_limiter.rs` | RS256 or HS256 JWT verification, per-subject atomic token bucket, bounded HTTP reverse proxy |
| C++20 | `cpp/gguf_mmap_loader.cpp` | POSIX `open`/`fstat`/`mmap`, GGUF v3 metadata and tensor descriptor validation, zero-copy tensor views |
| C11 | `c/sandbox_seccomp_runner.c` | Mount/network/PID namespace setup, inherited-FD closure, privilege drop, seccomp denial of networking and process creation |
| Zig 0.13 | `zig/path_secret_scanner.zig` | Lexical path validation, component-by-component `openat(O_NOFOLLOW)` confinement (rejecting symlinks and traversal races), finite-state credential scan |
| x86-64 | `x86_64/avx2_cosine_sim.s` | System V AMD64 AVX2/FMA dot product and L2 norms with scalar tail handling |

## Build and verification

From this directory:

```sh
make c
make cpp
make asm
cargo test --manifest-path rust/Cargo.toml
zig test zig/path_secret_scanner.zig
zig build-exe -O ReleaseSafe zig/path_secret_scanner.zig
```

`make c`, `make cpp`, and `make asm` use GCC/G++, CMake and the host CPU. The C++ test generates a small valid GGUF v3 fixture and verifies malformed magic, truncation and out-of-range offsets are rejected. The AVX2 executable must only run on an x86-64 processor with AVX2 and FMA enabled. Rust dependencies are exact-version pinned in `rust/Cargo.toml`; CI compiles and tests the pinned dependency graph. A reviewed `Cargo.lock` must be retained before treating the gateway as a release artifact. Zig is pinned to 0.13 for this first batch.

## Rust gateway configuration

Required: `AUTH_JWT_ISSUER`, `UNFOLD_UPSTREAM`, and exactly one of `AUTH_JWT_RSA_PUBLIC_KEY` (filesystem path to an RSA public-key PEM) or `AUTH_JWT_HS256_SECRET` (at least 32 bytes). `AUTH_JWT_AUDIENCE` defaults to `authenticated`; `GATEWAY_BIND` defaults to `127.0.0.1:8080`; `GATEWAY_RATE_PER_SECOND` defaults to `10`; `GATEWAY_BURST` defaults to `30`. It rejects algorithm/key mismatches and non-`authenticated` roles (including `service_role`), validates issuer/audience/expiry/not-before, strips hop-by-hop and client-supplied forwarding headers, bounds request and response bodies, and returns fail-closed errors when authentication, rate limiting or the upstream fails. Tokio uses its epoll-backed Linux reactor.

The gateway uses a static RSA PEM or a configured HS256 secret; it does not fetch or refresh Supabase JWKS keys. Production key rotation therefore requires an operational key-roll procedure or a later JWKS cache module. Never place an HS256 secret in the repository or client environment.

## Linux sandbox boundary

The C launcher requires Linux x86-64 and permission to create mount, network and PID namespaces. It intentionally exits with status 125 when namespace or seccomp setup fails. The build command must be an absolute executable path. After namespace creation it closes inherited descriptors, drops root to UID/GID 65534 (or locks the existing non-root identity), applies resource limits, then installs a seccomp filter denying network syscalls, fork/vfork/clone/clone3, namespace changes, mount operations and selected kernel escape surfaces. `execve` remains available for the single initial job image; the process cannot create another process after the filter is installed.

This helper is an additional control, not a substitute for the outer disposable container. Run it only inside the dedicated build-runner container with no host credentials, no Docker socket, a restricted read/write job mount owned by the dropped identity, cgroup CPU/memory/PID limits, and an external wall-clock timeout. It does not itself construct a new root filesystem. The current execution environment denied `unshare(CLONE_NEWNS|CLONE_NEWNET|CLONE_NEWPID)` with `EPERM`; the binary compiled successfully and its fail-closed behavior was observed, but a successful namespace execution must be tested on the actual runner host.

## Current integration status

These components are source-complete for their stated contracts, but only compilation and tests described in the current CI run can certify them. The C launcher is not yet wired into the existing Python worker claim lifecycle, the Rust gateway is not yet deployed in front of FastAPI, and the SIMD routine is not yet called by the embedding index. Those integrations require separate configuration, service ownership and end-to-end tests; the existence of these files must not be presented as proof that those runtime paths are active.
