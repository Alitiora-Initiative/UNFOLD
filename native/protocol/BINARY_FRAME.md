# UNFOLD binary IPC frame, version 1

Every internal Unix-domain socket and TCP message is one frame. The fixed header is **15 bytes**. Integers in the header are unsigned and big-endian.

| Offset | Width | Field | Required value / meaning |
|---:|---:|---|---|
| 0 | 4 | magic | `0x554E464C` (`UNFL`) |
| 4 | 1 | version | `1` |
| 5 | 2 | service_id | Assigned by the service registry |
| 7 | 4 | payload_len | Payload byte count, `0..16,777,216` |
| 11 | 4 | crc32 | IEEE CRC-32 of payload bytes only |

Service identifiers: `1` gateway control, `2` build/verify runner, `3` inference transport, `4` snapshot transport, `5` telemetry. Unassigned values must be rejected by a service that does not explicitly register them.

CRC-32 uses the reflected IEEE polynomial `0xEDB88320`, initial value `0xFFFFFFFF`, final XOR `0xFFFFFFFF`. Empty payload CRC is zero. Header bytes are not included in the checksum.

Receivers must read the complete fixed header before reading a payload, validate magic/version/length/service registration, then read exactly `payload_len` bytes and compare CRC. A short read, EOF mid-frame, invalid field or checksum failure closes the connection; receivers must not attempt stream resynchronization. Zero-length payloads are valid and carry CRC `0`.

Writers must encode the header in the order above and write the header and payload completely, handling partial writes. A connection carries a sequence of frames with no padding between frames. Protocol version changes require a new negotiated version; version 1 receivers reject every other version.
