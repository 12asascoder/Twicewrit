"""Join same-size PNG screenshots into one animated PNG.  python -m scripts.apng out.png frame*.png
Standard library only; GitHub plays APNG like a GIF."""

from __future__ import annotations

import struct
import sys
import zlib
from collections.abc import Iterator
from pathlib import Path

SIGNATURE = b"\x89PNG\r\n\x1a\n"


def chunks(data: bytes) -> Iterator[tuple[bytes, bytes]]:
    i = len(SIGNATURE)
    while i < len(data):
        n = struct.unpack(">I", data[i : i + 4])[0]
        yield data[i + 4 : i + 8], data[i + 8 : i + 8 + n]
        i += n + 12


def chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def join(frames: list[bytes], seconds: float = 2.0) -> bytes:
    headers = {dict(chunks(f))[b"IHDR"] for f in frames}
    if len(headers) != 1:
        raise ValueError("frames differ in size or colour type")
    ihdr = headers.pop()
    width, height = struct.unpack(">II", ihdr[:8])
    out = [SIGNATURE, chunk(b"IHDR", ihdr), chunk(b"acTL", struct.pack(">II", len(frames), 0))]
    seq = 0
    for n, frame in enumerate(frames):
        out.append(chunk(b"fcTL", struct.pack(">IIIIIHHBB", seq, width, height, 0, 0, int(seconds * 100), 100, 0, 0)))
        seq += 1
        pixels = b"".join(body for kind, body in chunks(frame) if kind == b"IDAT")
        if n == 0:
            out.append(chunk(b"IDAT", pixels))
        else:
            out.append(chunk(b"fdAT", struct.pack(">I", seq) + pixels))
            seq += 1
    return b"".join([*out, chunk(b"IEND", b"")])


if __name__ == "__main__":
    out, *inputs = sys.argv[1:]
    Path(out).write_bytes(join([Path(p).read_bytes() for p in inputs]))
