# UNFOLD Batch 1 — backend systems components

This directory contains executable first-batch systems components for UNFOLD. The shared
IPC frame is specified in [IPC_PROTOCOL_V1.md](docs/IPC_PROTOCOL_V1.md). These are
backend utilities and worker components; they do not add a browser interface.

## Shared IPC v1

The 15-byte big-endian header and CRC-32/ISO-HDLC rules are normative in
`docs/IPC_PROTOCOL_V1.md`. The canonical C codec is
`include/unfold_ipc.h`; byte-identical copies are placed with the isolated C and C++
fixtures so each component can compile from its own read-only source mount. CI compares
the copies and executes the C, C++ and Rust known-answer tests. The CRC covers header
bytes 0–10 followed by the payload; the checksum field is excluded.

## Components

### Rust — JWT verification, rate limiting and sidecar gateway

Source: `rust_gateway/`

- Parses bounded compact JWTs and strictly parses JSON claims. Duplicate JSON keys,
  unsupported algorithms, unknown header parameters, padding and invalid base64url
  encodings are rejected.
- Verifies RS256 and ES256 signatures with OpenSSL 3. RSA keys below 2048 bits and EC
  keys not on P-256 are rejected. ES256 JOSE signatures are converted from raw
  `r || s` to DER before verification.
- Requires an exact issuer, the configured audience, a non-empty subject and an
  unexpired `exp` claim. Optional `nbf` and `iat` are checked.
- Uses a bounded, mutex-protected fixed-point token bucket keyed by the verified JWT
  subject. Capacity exhaustion is an error; it does not fall back to an unmetered path.
- Uses Linux epoll to accept connections and a bounded worker queue to verify bearer
  tokens, rate-limit owners and forward HTTP/1.1 requests to a loopback FastAPI upstream.

The gateway is an optional local sidecar, not a replacement for the existing FastAPI or
Supabase Auth path. It binds only to loopback and its upstream must also be loopback.
Terminate TLS before this sidecar. The current key configuration is one PEM public key;
key rotation/JWKS selection and distributed quota coordination remain separate integration
work. The local rate limiter must not replace UNFOLD's PostgreSQL usage ledger or Redis
request limiter.

Run the package on a Linux host with Rust 1.100 and OpenSSL 3 development files:

```sh
cargo test --locked
cargo fmt --all -- --check
cargo clippy --locked --all-targets -- -D warnings
cargo build --release --locked
UNFOLD_JWT_PUBLIC_KEY_FILE=/etc/unfold/auth-public.pem \
UNFOLD_JWT_ISSUER=https://auth.example.invalid \
UNFOLD_JWT_AUDIENCE=authenticated \
UNFOLD_GATEWAY_LISTEN=127.0.0.1:8088 \
UNFOLD_API_UPSTREAM=127.0.0.1:8000 \
./target/release/unfold-rust-gateway
```

Use the issuer and audience configured by the actual Supabase project; the example issuer
above is documentation text, not a production value.

### C++ — mmap-backed GGUF v3 parser

Source: `cpp/`

- Opens model files read-only with `O_NOFOLLOW`, checks regular-file type and a 1 TiB
  maximum, then memory maps without copying the tensor data.
- Parses the GGUF v3 header, metadata key/value types, alignment, tensor names, ranks,
  dimensions, quantization types and relative data offsets.
- Bounds strings, item counts, nesting, dimensions, arithmetic and tensor ranges. Duplicate
  metadata/tensor names, unsupported quantization layouts, overlaps, unaligned offsets
  and out-of-file tensor ranges fail closed.
- Reports tensor metadata and file offsets; it does not allocate or decode tensor payloads
  or start llama.cpp.

Run:

```sh
make -C systems/batch1/cpp test
```

The test emits a small known-answer GGUF binary to scratch storage and invokes the actual
mmap CLI against that file.

### C — Linux namespaces and seccomp-BPF sandbox launcher

Source: `c/`

- Maps the calling host UID/GID into a new user namespace, then creates mount, network
  and PID namespaces.
- Makes the operator-supplied root filesystem a read-only bind mount and overlays a
  bounded writable tmpfs at `/tmp`.
- Applies CPU, address-space, file-descriptor and core-dump limits; clears the child
  environment; and validates the dynamic ELF, interpreter and required bootstrap before
  launching the target.
- Installs the default-kill seccomp-BPF filter from a trusted `LD_PRELOAD` constructor
  before the program's ordinary constructors and `main`. The filter allows only a
  reviewed runtime syscall set; sockets, fork/clone, execve, mount, ptrace and unlisted
  syscalls are killed. The launcher rejects ELF pre-initializers and IFUNC symbols so
  target-provided early code cannot run before the bootstrap constructor.
- The parent enforces a 35-second wall-clock limit.

Build the bootstrap library and install it into an operator-built root filesystem:

```sh
make -C systems/batch1/c all
make -C systems/batch1/c install-rootfs ROOTFS=/srv/unfold/rootfs
make -C systems/batch1/c test
```

Run an isolated dynamic executable:

```sh
sandbox-seccomp-runner --rootfs /srv/unfold/rootfs -- /usr/bin/program --version
```

The root filesystem must contain the executable, its ELF interpreter, required shared
libraries and `/lib/libunfold-seccomp.so`. The launcher requires Linux `openat2`,
unprivileged user namespaces and mount-namespace support; it fails closed when these
kernel facilities are unavailable. The bootstrap is a backend primitive and has not yet
replaced the current Docker-based Build & Verify worker.

### Zig — path canonicalizer and credential scanner

Source: `zig/path_secret_scanner.zig`, `zig/safe_path.zig` and `zig/src/main.zig`

- Normalizes relative POSIX paths; rejects absolute paths, NULs, backslashes, parent
  traversal and overlong path components.
- Walks existing path components through directory file descriptors with `openat` and
  `O_NOFOLLOW`, rejecting symlinks instead of trusting string-prefix checks.
- Scans bounded source content for Hugging Face, OpenAI, AWS, GitHub and PEM private-key
  markers. Findings contain only the pattern type and byte range, never the credential.
- The Zig runner disallows user-defined build scripts and package installation.

Run using the pinned Zig runner:

```sh
docker build -f Dockerfile.build-runner-zig -t unfold-build-runner-zig:1 .
docker run --rm --network=none --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --user 65534:65534 \
  --tmpfs /sandbox-tmp:rw,noexec,nosuid,nodev,size=64m \
  --tmpfs /build-tmp:rw,exec,nosuid,nodev,size=256m \
  -e HOME=/sandbox-tmp -e TMPDIR=/build-tmp \
  -v "$PWD/systems/batch1/zig:/workspace:ro" \
  unfold-build-runner-zig:1
```

The scanner opens the final file through the verified directory descriptor; it does not
re-open a canonicalized string path. It is currently a standalone toolchain component;
it is not yet wired into every API upload or materialization route.

### x86-64 Assembly — AVX2/FMA cosine similarity

Source: `asm/`

- Exposes the System V AMD64 ABI function
  `float unfold_avx2_dot_cosine(const float *a, const float *b, size_t n)`.
- Processes eight floats per iteration using AVX2 loads and FMA dot/norm accumulators,
  horizontally reduces the vector lanes, and handles a scalar tail.
- Returns zero for a zero-norm input. The C wrapper enforces the 1024-element embedding
  length, finite inputs and AVX2/FMA CPU support before reporting a cosine result.

Run:

```sh
make -C systems/batch1/asm test
```

This component is x86-64-only and requires AVX2 and FMA. It is an optimized kernel, not a
replacement for the existing semantic-search provider or database index.

## Verification and integration truth

The dedicated workflow `.github/workflows/batch1-systems.yml` builds the isolated images
and runs the Rust, Zig, C, C++ and assembly fixtures with read-only source mounts, no
network, an unprivileged UID and bounded resources. A source file is not treated as
verified until the current workflow reports success.

These components are now implemented as real source packages and commands. The Rust
gateway, GGUF reader, C namespace launcher, Zig scanner and assembly kernel are not yet
all wired into UNFOLD's live API/data paths. The existing FastAPI, PostgreSQL, Redis,
Supabase Auth and Docker worker paths remain authoritative until each replacement has
owner-scoped end-to-end tests and a reviewed rollout.
