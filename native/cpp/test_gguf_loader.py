#!/usr/bin/env python3
import pathlib
import struct
import subprocess
import tempfile

def pack_string(value: str) -> bytes:
    encoded = value.encode("utf-8")
    return struct.pack("<Q", len(encoded)) + encoded

def build_gguf(offset: int = 0, magic: bytes = b"GGUF") -> bytes:
    content = bytearray(magic)
    content += struct.pack("<IQQ", 3, 1, 1)
    content += pack_string("general.alignment")
    content += struct.pack("<II", 4, 32)
    content += pack_string("blk.0.attn_q.weight")
    content += struct.pack("<IQQIQ", 2, 4, 4, 0, offset)
    content += bytes((-len(content)) % 32)
    content += bytes(4 * 4 * 4)
    return bytes(content)

def run(executable: pathlib.Path, model: pathlib.Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(executable), str(model)], capture_output=True, text=True, check=False)

def main() -> int:
    executable = pathlib.Path(__file__).with_name("build") / "gguf-mmap-loader"
    if not executable.is_file():
        raise SystemExit("build the C++ loader before running this test")
    with tempfile.TemporaryDirectory(prefix="unfold-gguf-check-") as directory:
        root = pathlib.Path(directory)
        valid = root / "valid.gguf"
        valid.write_bytes(build_gguf())
        result = run(executable, valid)
        if result.returncode != 0 or "tensor blk.0.attn_q.weight type=0 shape=4x4" not in result.stdout:
            raise SystemExit(f"valid GGUF was not parsed: {result.stderr}")
        malformed = [
            ("truncated.gguf", build_gguf()[:28]),
            ("magic.gguf", build_gguf(magic=b"NOPE")),
            ("offset.gguf", build_gguf(offset=64)),
        ]
        for name, raw in malformed:
            path = root / name
            path.write_bytes(raw)
            rejected = run(executable, path)
            if rejected.returncode == 0:
                raise SystemExit(f"malformed GGUF accepted: {name}")
    print("GGUF mmap parser tests passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
