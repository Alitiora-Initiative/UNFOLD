"""Generate the simple source-controlled UNFOLD desktop icon using stdlib only."""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

SIZE = 256
BACKGROUND = (11, 13, 24, 255)
MARK = (139, 124, 255, 255)
ACCENT = (48, 220, 190, 255)


def chunk(kind: bytes, data: bytes) -> bytes:
    payload = kind + data
    return struct.pack(">I", len(data)) + payload + struct.pack(">I", zlib.crc32(payload) & 0xFFFFFFFF)


def main() -> None:
    rows = []
    for y in range(SIZE):
        row = bytearray([0])
        for x in range(SIZE):
            in_left = 66 <= x <= 91 and 55 <= y <= 184
            in_right = 165 <= x <= 190 and 55 <= y <= 184
            in_bottom = 66 <= x <= 190 and 159 <= y <= 184
            in_dot = (x - 128) ** 2 + (y - 126) ** 2 <= 12 ** 2
            color = ACCENT if in_dot else MARK if (in_left or in_right or in_bottom) else BACKGROUND
            row.extend(color)
        rows.append(bytes(row))
    raw = b"".join(rows)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )
    destination = Path("desktop/src-tauri/icons/icon.png")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(png)


if __name__ == "__main__":
    main()
