import struct
import zlib

import pytest

from app import core_ipc


def test_binary_frame_uses_shared_big_endian_header_and_crc():
    encoded = core_ipc.encode_frame(core_ipc.SANDBOX_EXECUTE, {"request_id": "build-1"})
    magic, version, message_type, payload_length, checksum = core_ipc.HEADER.unpack_from(encoded)
    payload = encoded[core_ipc.HEADER_SIZE:]
    assert magic == 0x554E464C
    assert version == 1
    assert message_type == 2
    assert payload_length == len(payload)
    assert checksum == zlib.crc32(payload) & 0xFFFFFFFF
    decoded_type, decoded_payload = core_ipc.decode_frame(encoded)
    assert decoded_type == core_ipc.SANDBOX_EXECUTE
    assert decoded_payload == {"request_id": "build-1"}


def test_binary_frame_rejects_bad_crc_and_truncated_payload():
    encoded = core_ipc.encode_frame(core_ipc.PING, {"nonce": "nonce"})
    corrupted = bytearray(encoded)
    corrupted[-1] ^= 1
    with pytest.raises(ValueError, match="CRC-32"):
        core_ipc.decode_frame(bytes(corrupted))
    with pytest.raises(ValueError, match="length"):
        core_ipc.decode_frame(encoded[:-1])


def test_binary_frame_rejects_unknown_type_and_bad_magic():
    encoded = core_ipc.encode_frame(core_ipc.PING, {"nonce": "nonce"})
    invalid_magic = bytearray(encoded)
    invalid_magic[0] = 0
    with pytest.raises(ValueError, match="magic"):
        core_ipc.decode_frame(bytes(invalid_magic))
    invalid_type = bytearray(encoded)
    invalid_type[6] = 99
    with pytest.raises(ValueError, match="message type"):
        core_ipc.decode_frame(bytes(invalid_type))
