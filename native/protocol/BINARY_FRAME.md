# UNFOLD binary IPC frame, version 1

The standalone daemon, CLI client and UNFOLD backend use one length-prefixed frame for Unix-domain sockets and Windows named pipes. The fixed header is **15 bytes**. Header integers are unsigned big-endian.

| Offset | Width | Field | Required value / meaning |
|---:|---:|---|---|
| 0 | 4 | magic | `0x554E464C` (`UNFL`) |
| 4 | 1 | version | `1` |
| 5 | 2 | msg_type | Registered message type listed below |
| 7 | 4 | payload_len | Payload byte count, `0..16,777,216` |
| 11 | 4 | crc32 | IEEE CRC-32 of payload bytes only |

CRC-32 uses reflected polynomial `0xEDB88320`, initial value `0xFFFFFFFF`, final XOR `0xFFFFFFFF`. Empty payload CRC is zero. Header bytes are not included in the checksum. Payloads are MessagePack maps encoded with named fields by the Rust `rmp-serde` codec.

## Message registry

| ID | Message | Direction / meaning |
|---:|---|---|
| 1 | Ping | Client health probe |
| 2 | SandboxExecute | Request one isolated process execution |
| 3 | ShellExecute | Execute one parsed shell command or structured pipeline |
| 4 | SnapshotCreate | Store an immutable directory snapshot |
| 5 | SnapshotRestore | Restore a verified snapshot atomically |
| 6 | PtyOpen | Open a sandboxed PTY session |
| 7 | PtyInput | Send bytes to the PTY |
| 8 | PtyResize | Resize the PTY |
| 9 | PtyClose | Terminate and close the PTY session |
| 10 | PtyOutput | Bytes emitted by the PTY |
| 11 | PtyExit | PTY process completion status |
| 12 | Error | Structured request or execution error |
| 13 | CancelExecution | Set cancellation flag for an active sandbox execution by request ID |
| 14 | Shutdown | Request daemon shutdown; the daemon sends an acknowledgement before leaving its accept loop |

## Receiver requirements

A receiver reads the complete fixed header before reading a payload, validates magic/version/message type/length, then reads exactly `payload_len` bytes and compares CRC. A short read, EOF mid-frame, unregistered type, invalid field or checksum failure closes the connection; receivers must not attempt stream resynchronization. Zero-length payloads are valid and carry CRC `0`.

Writers must encode the header in the order above and write the header and payload completely, handling partial writes. A byte-mode connection carries consecutive frames with no padding. The initial daemon connection accepts one request and emits one response. A Shutdown request is accepted only on the local IPC endpoint and the daemon signals its accept loop only after the acknowledgement frame has been written. SandboxExecute and ShellExecute operations are tracked under one admission lock; clients should provide a unique 1–128 character request_id for either operation. ShellExecute generates a per-process request ID when an older client omits it. A separate CancelExecution connection may set the matching operation's cancellation flag while its execution connection remains open. The daemon rejects new work after the shutdown barrier, cancels registered process operations, notifies PTY session handlers, and joins IPC connection handlers for a bounded period. A PTY connection remains open until PtyClose, peer disconnect or daemon shutdown. A protocol version change requires negotiation outside version 1; version 1 receivers reject every other version.

## Endpoints and permissions

- Linux/macOS: Unix-domain socket, default `/tmp/unfold.sock`, created with owner-only mode `0600`.
- Windows: byte-mode named pipe, default `\\.\pipe\unfold-core`, first-instance ownership enabled by the daemon.
- Linux/macOS socket paths are local IPC only. The Rust client library exposes bounded frame read/write routines for internal TCP links, but no public TCP listener is enabled by the daemon.
- Tauri desktop host: creates a fresh Unix socket under a per-launch 0700 runtime directory, or a unique per-launch Windows named pipe. It checks the daemon with a random-nonce Ping before opening the main window. The host requests Shutdown on application exit; the daemon acknowledges before leaving its accept loop.
