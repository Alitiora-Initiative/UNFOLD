"""Unix-domain IPC client for the UNFOLD core daemon."""

from __future__ import annotations

import os
import socket
import struct
import tempfile
import zlib
from typing import Any

import msgpack

MAGIC = 0x554E464C
VERSION = 1
HEADER = struct.Struct(">IBHII")
HEADER_SIZE = HEADER.size
MAX_PAYLOAD = 16 * 1024 * 1024

PING = 1
SANDBOX_EXECUTE = 2
CANCEL_EXECUTION = 13
ERROR = 12
REGISTERED_MESSAGES = frozenset(range(1, 14))


class CoreIPCError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def encode_frame(message_type: int, payload: dict[str, Any]) -> bytes:
    if message_type not in REGISTERED_MESSAGES:
        raise ValueError("Unregistered UNFOLD IPC message type.")
    packed = msgpack.packb(payload, use_bin_type=True)
    if len(packed) > MAX_PAYLOAD:
        raise ValueError("UNFOLD IPC payload exceeds 16 MiB.")
    checksum = zlib.crc32(packed) & 0xFFFFFFFF
    return HEADER.pack(MAGIC, VERSION, message_type, len(packed), checksum) + packed


def decode_frame(frame: bytes) -> tuple[int, dict[str, Any]]:
    if len(frame) < HEADER_SIZE:
        raise ValueError("Truncated UNFOLD IPC frame header.")
    magic, version, message_type, payload_length, checksum = HEADER.unpack_from(frame)
    if magic != MAGIC:
        raise ValueError("Invalid UNFOLD IPC frame magic.")
    if version != VERSION:
        raise ValueError("Unsupported UNFOLD IPC protocol version.")
    if message_type not in REGISTERED_MESSAGES:
        raise ValueError("Unregistered UNFOLD IPC message type.")
    if payload_length > MAX_PAYLOAD:
        raise ValueError("UNFOLD IPC payload exceeds 16 MiB.")
    if len(frame) != HEADER_SIZE + payload_length:
        raise ValueError("UNFOLD IPC frame length does not match its header.")
    payload_bytes = frame[HEADER_SIZE:]
    if (zlib.crc32(payload_bytes) & 0xFFFFFFFF) != checksum:
        raise ValueError("UNFOLD IPC payload CRC-32 mismatch.")
    value = msgpack.unpackb(
        payload_bytes,
        raw=False,
        strict_map_key=False,
        max_str_len=MAX_PAYLOAD,
        max_bin_len=MAX_PAYLOAD,
        max_array_len=1_000_000,
        max_map_len=1_000_000,
        max_ext_len=MAX_PAYLOAD,
    )
    if not isinstance(value, dict):
        raise ValueError("UNFOLD IPC payload must be a MessagePack map.")
    return message_type, value


def _recv_exact(connection: socket.socket, length: int) -> bytes:
    result = bytearray()
    while len(result) < length:
        chunk = connection.recv(length - len(result))
        if not chunk:
            raise EOFError("UNFOLD core daemon closed the IPC connection mid-frame.")
        result.extend(chunk)
    return bytes(result)


def request(
    message_type: int,
    payload: dict[str, Any],
    *,
    expected_response: int | None = None,
    timeout: float = 10.0,
    socket_path: str | None = None,
) -> dict[str, Any]:
    if os.name != "posix":
        raise OSError("The Python Build & Verify IPC client currently requires a Unix-domain socket worker host.")
    path = socket_path or os.getenv("UNFOLD_CORE_SOCKET") or os.path.join(tempfile.gettempdir(), "unfold.sock")
    outbound = encode_frame(message_type, payload)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(timeout)
        connection.connect(path)
        connection.sendall(outbound)
        header_bytes = _recv_exact(connection, HEADER_SIZE)
        magic, version, response_type, payload_length, checksum = HEADER.unpack(header_bytes)
        if magic != MAGIC:
            raise ValueError("Invalid UNFOLD IPC response magic.")
        if version != VERSION:
            raise ValueError("Unsupported UNFOLD IPC response version.")
        if response_type not in REGISTERED_MESSAGES:
            raise ValueError("Unregistered UNFOLD IPC response type.")
        if payload_length > MAX_PAYLOAD:
            raise ValueError("UNFOLD IPC response exceeds 16 MiB.")
        response_bytes = _recv_exact(connection, payload_length)
        if (zlib.crc32(response_bytes) & 0xFFFFFFFF) != checksum:
            raise ValueError("UNFOLD IPC response CRC-32 mismatch.")
        response = msgpack.unpackb(
            response_bytes,
            raw=False,
            strict_map_key=False,
            max_str_len=MAX_PAYLOAD,
            max_bin_len=MAX_PAYLOAD,
            max_array_len=1_000_000,
            max_map_len=1_000_000,
            max_ext_len=MAX_PAYLOAD
        )
        if not isinstance(response, dict):
            raise ValueError("UNFOLD IPC response must be a MessagePack map.")
        if response_type == ERROR:
            raise CoreIPCError(
                str(response.get("code", "core_error")),
                str(response.get("message", "UNFOLD core daemon returned an error.")),
            )
        if expected_response is not None and response_type != expected_response:
            raise ValueError(
                f"UNFOLD core daemon returned message type {response_type}; expected {expected_response}."
            )
        return response


def ping(*, timeout: float = 5.0, socket_path: str | None = None) -> dict[str, Any]:
    return request(
        PING,
        {"nonce": "unfold-build-worker"},
        expected_response=PING,
        timeout=timeout,
        socket_path=socket_path,
    )


def execute_sandbox(
    payload: dict[str, Any],
    *,
    timeout: float,
    socket_path: str | None = None,
) -> dict[str, Any]:
    return request(
        SANDBOX_EXECUTE,
        payload,
        expected_response=SANDBOX_EXECUTE,
        timeout=timeout,
        socket_path=socket_path,
    )


def cancel_execution(
    request_id: str,
    *,
    timeout: float = 3.0,
    socket_path: str | None = None,
) -> dict[str, Any]:
    return request(
        CANCEL_EXECUTION,
        {"request_id": request_id},
        expected_response=CANCEL_EXECUTION,
        timeout=timeout,
        socket_path=socket_path,
    )
