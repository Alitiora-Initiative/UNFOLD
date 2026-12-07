# UNFOLD internal IPC frame v1

This format is used on Unix-domain streams and internal TCP streams. It is a
binary stream protocol: a read call is not a frame boundary. Receivers must
buffer partial reads and may receive several frames in one read.

## Header (15 bytes, network byte order)

| Offset | Size | Field | Rule |
|---:|---:|---|---|
| 0 | 4 | magic | ASCII `UNFL`, bytes `55 4e 46 4c` |
| 4 | 1 | version | exactly `1` |
| 5 | 2 | service_id | unsigned 16-bit big-endian |
| 7 | 4 | payload_len | unsigned 32-bit big-endian; maximum 4 MiB |
| 11 | 4 | payload_crc32 | CRC-32/ISO-HDLC of payload only, big-endian |

The payload immediately follows the header. Zero-length payloads are valid.
CRC-32/ISO-HDLC uses reflected polynomial `0xedb88320`, initial state
`0xffffffff`, and final XOR `0xffffffff`.

## Service identifiers

| ID | Service |
|---:|---|
| 1 | authentication and gateway |
| 2 | Build & Verify execution |
| 3 | GGUF metadata and tensor descriptor inspection |
| 4 | source ingestion and secret scanning |
| 5 | immutable snapshot and version operations |
| 6 | embeddings and vector search |
| 7 | audit evidence and cryptographic anchoring |
| 8 | health and telemetry |

IDs not registered by a receiver are rejected. The service ID is a routing
hint, never an authorization decision.

## Receiver requirements

1. Read exactly 15 bytes before decoding the header.
2. Reject incorrect magic, versions, unsupported service IDs, and lengths over
   4 MiB before allocating payload memory.
3. Read exactly `payload_len` bytes; preserve any following bytes for the next
   frame.
4. Verify CRC before decoding payload content or dispatching work.
5. Treat a CRC mismatch, truncated frame at EOF, unknown version, and malformed
   payload as a typed failure. Do not dispatch partial data.
6. Use the authenticated principal from the trusted control plane. Never use a
   payload owner ID to override the verified JWT subject.

This frame has no implicit compression, encryption, request identity, or
authentication. Transport security and request identity are supplied by the
Unix socket permissions / mTLS boundary and the authenticated application
protocol respectively.
