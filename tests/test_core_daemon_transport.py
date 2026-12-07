import socket
import struct
import threading
import zlib

import pytest

from app import build_worker


def test_core_ipc_frame_uses_the_shared_15_byte_big_endian_header():
    payload = {"request_id": "job-17", "workspace": "/work/source"}
    encoded = build_worker._core_frame(build_worker.CORE_MSG_SANDBOX_EXEC, payload)

    assert len(encoded) > build_worker.CORE_HEADER.size
    magic, version, message_type, payload_length, checksum = build_worker.CORE_HEADER.unpack(
        encoded[: build_worker.CORE_HEADER.size]
    )
    body = encoded[build_worker.CORE_HEADER.size :]

    assert build_worker.CORE_HEADER.size == 15
    assert magic == 0x554E464C
    assert version == 1
    assert message_type == 2
    assert payload_length == len(body)
    assert checksum == zlib.crc32(body) & 0xFFFFFFFF


def test_core_ipc_receiver_handles_fragmented_stream_reads():
    left, right = socket.socketpair()
    try:
        left.settimeout(0.01)
        encoded = build_worker._core_frame(
            build_worker.CORE_MSG_SANDBOX_EXEC,
            {"request_id": "job-18", "limits": {"timeout_ms": 90000}},
        )

        def send_fragments():
            for offset in range(0, len(encoded), 3):
                right.sendall(encoded[offset : offset + 3])

        sender = threading.Thread(target=send_fragments)
        sender.start()
        message_type, payload = build_worker._core_recv_frame(left)
        sender.join(timeout=2)

        assert not sender.is_alive()
        assert message_type == build_worker.CORE_MSG_SANDBOX_EXEC
        assert payload["request_id"] == "job-18"
        assert payload["limits"]["timeout_ms"] == 90000
    finally:
        left.close()
        right.close()


def test_core_ipc_receiver_rejects_crc_corruption_before_decoding():
    left, right = socket.socketpair()
    try:
        encoded = bytearray(build_worker._core_frame(build_worker.CORE_MSG_SANDBOX_EXEC, {"request_id": "job-19"}))
        encoded[-1] ^= 0x80
        right.sendall(encoded)
        with pytest.raises(ValueError, match="CRC-32"):
            build_worker._core_recv_frame(left)
    finally:
        left.close()
        right.close()


def test_core_ipc_receiver_rejects_invalid_version_and_oversized_lengths():
    left, right = socket.socketpair()
    try:
        invalid_version = build_worker.CORE_HEADER.pack(
            build_worker.CORE_MAGIC, 2, build_worker.CORE_MSG_PING, 0, 0
        )
        right.sendall(invalid_version)
        with pytest.raises(ValueError, match="protocol header"):
            build_worker._core_recv_frame(left)
    finally:
        left.close()
        right.close()

    left, right = socket.socketpair()
    try:
        oversized = build_worker.CORE_HEADER.pack(
            build_worker.CORE_MAGIC,
            build_worker.CORE_VERSION,
            build_worker.CORE_MSG_PING,
            build_worker.CORE_MAX_PAYLOAD + 1,
            0,
        )
        right.sendall(oversized)
        with pytest.raises(ValueError, match="oversized"):
            build_worker._core_recv_frame(left)
    finally:
        left.close()
        right.close()


def test_build_worker_rejects_unregistered_execution_backends(monkeypatch):
    monkeypatch.setenv("UNFOLD_BUILD_EXECUTION_BACKEND", "unknown")
    job = {
        "id": "job-20",
        "source_json": '{"name":"sample","summary":"sample","stack":"Python","files":[]}',
    }
    result = build_worker.run_isolated(job, "worker")
    assert result["status"] == "failed"
    assert result["error_code"] == "execution_backend_invalid"
