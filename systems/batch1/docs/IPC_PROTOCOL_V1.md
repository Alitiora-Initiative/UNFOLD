# UNFOLD internal IPC protocol v1

This document is normative for Unix-domain sockets and private TCP links between
UNFOLD backend components. Public HTTP traffic is not wrapped in this frame.

## Frame layout

Every integer is unsigned, network byte order (big-endian). The header is exactly
15 bytes. The payload immediately follows the header.

| Offset | Size | Field | Required value / meaning |
|---:|---:|---|---|
| 0 | 4 | magic | ASCII `UNFL`, hexadecimal `0x554E464C` |
| 4 | 1 | version | `1` |
| 5 | 2 | service_id | non-zero service identifier |
| 7 | 4 | payload_len | payload bytes, 0 through 16,777,216 |
| 11 | 4 | crc32 | CRC-32/ISO-HDLC described below |
| 15 | payload_len | payload | opaque service-specific bytes |

The CRC is CRC-32/ISO-HDLC (reflected polynomial `0xEDB88320`, initial value
`0xFFFFFFFF`, final XOR `0xFFFFFFFF`). It covers header bytes 0 through 10
followed by the payload. The four CRC bytes at offsets 11 through 14 are excluded.
This definition prevents implementations from disagreeing about whether the
checksum includes the checksum field itself.

A receiver must read exactly 15 header bytes, validate magic/version/service ID
and reject a declared payload longer than 16 MiB before allocating. It then reads
exactly `payload_len` bytes and verifies the checksum before exposing the payload.
EOF, short frames, unknown versions, zero service IDs, oversized frames and CRC
mismatches are errors; partial data is never dispatched. Stream transports may
deliver partial reads, so implementations must use a bounded read-exact loop.

## Service identifiers

| ID | Hex | Contract |
|---:|---:|---|
| 1 | `0x0001` | gateway authentication decision |
| 2 | `0x0002` | rate-limit decision |
| 3 | `0x0003` | immutable snapshot metadata |
| 4 | `0x0004` | Build & Verify job lifecycle |
| 5 | `0x0005` | redacted telemetry event |
| 6 | `0x0006` | component health probe |

IDs are stable once published. An unknown service ID must be rejected by the
receiving service; it is not a default route.

## Trust and transport rules

- Bind filesystem sockets inside a service-owned directory with restrictive mode
  and verify peer credentials (UID/GID) before dispatch.
- Bind internal TCP only to an explicitly configured private interface. Use
  authenticated transport when traffic leaves a single trusted host.
- A frame is transport, not authorization. Each service re-checks owner scope and
  job identity against its durable source of truth.
- Correlation IDs, idempotency keys and snapshot digests belong in the typed
  service payload, not in untrusted frame metadata.
- Do not log frame payloads. Logs may contain service ID, bounded length, CRC
  outcome and correlation ID only.
