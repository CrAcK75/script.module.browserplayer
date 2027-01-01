"""Write ``src/resources/black.avi``, the video that Kodi plays while the browser shows the real one.

It is black, small and without sound: 10 minutes of MS RLE frames, almost all of which only say that nothing has changed.
Run it again only to change the video: ``python tools/make_black_video.py``.
"""

from __future__ import annotations

import struct
from pathlib import Path

TARGET = Path(__file__).resolve().parents[1] / "src" / "resources" / "black.avi"
FRAMES_PER_SECOND = 5
SECONDS = 600
KEY_FRAME_SECONDS = 10
WIDTH, HEIGHT = 64, 36
END_OF_FRAME = b"\0\1"
KEY_FRAME_FLAG = HAS_INDEX_FLAG = 0x10


def _chunk(name: bytes, data: bytes) -> bytes:
    """Return a chunk of the RIFF format, padded to an even length."""
    return name + struct.pack("<I", len(data)) + data + b"\0" * (len(data) % 2)


def build() -> bytes:
    """Return the content of the video."""
    frames = FRAMES_PER_SECOND * SECONDS
    # Each row is one run of pixels of the first colour of the palette, followed by the end of the row
    key_frame = b"".join(bytes((WIDTH, 0, 0, 0)) for _ in range(HEIGHT)) + END_OF_FRAME

    movie, index = b"", b""
    for number in range(frames):
        is_key = number % (FRAMES_PER_SECOND * KEY_FRAME_SECONDS) == 0
        name, data = (b"00db", key_frame) if is_key else (b"00dc", END_OF_FRAME)
        index += struct.pack("<4s3I", name, KEY_FRAME_FLAG if is_key else 0, len(b"movi") + len(movie), len(data))
        movie += _chunk(name, data)

    main_header = struct.pack("<14I", 1_000_000 // FRAMES_PER_SECOND, 0, 0, HAS_INDEX_FLAG, frames, 0, 1, len(key_frame), WIDTH, HEIGHT, 0, 0, 0, 0)
    stream_header = struct.pack("<4s4sIHHIIIIIIII4H", b"vids", b"mrle", 0, 0, 0, 0, 1, FRAMES_PER_SECOND, 0, frames, len(key_frame), 0xFFFFFFFF, 0, 0, 0, WIDTH, HEIGHT)
    # BITMAPINFOHEADER with BI_RLE8 compression and a palette of one colour, black
    stream_format = struct.pack("<IiiHHIIiiII", 40, WIDTH, HEIGHT, 1, 8, 1, WIDTH * HEIGHT, 0, 0, 1, 1) + b"\0" * 4
    stream = _chunk(b"LIST", b"strl" + _chunk(b"strh", stream_header) + _chunk(b"strf", stream_format))
    headers = _chunk(b"LIST", b"hdrl" + _chunk(b"avih", main_header) + stream)
    return _chunk(b"RIFF", b"AVI " + headers + _chunk(b"LIST", b"movi" + movie) + _chunk(b"idx1", index))


if __name__ == "__main__":
    TARGET.write_bytes(build())
