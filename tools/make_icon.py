"""Generate the DeskPack application icon without third-party dependencies.

Renders a rounded green square with a 2x2 grid of white rounded tiles
(representing packaged desktop workspaces) and writes a multi-resolution
.ico plus a 256px .png. Run from the repository root:

    python tools/make_icon.py
"""
from __future__ import annotations

import math
import struct
import sys
import zlib
from pathlib import Path

GREEN = (31, 107, 79)
WHITE = (255, 255, 255)
SIZES = (16, 24, 32, 48, 64, 128, 256)


def _tile_distance(x: float, y: float, cx: float, cy: float, half: float, radius: float) -> float:
    dx = abs(x - cx) - (half - radius)
    dy = abs(y - cy) - (half - radius)
    return math.hypot(max(dx, 0.0), max(dy, 0.0)) + min(max(dx, dy), 0.0) - radius


def _coverage(distance: float) -> float:
    return max(0.0, min(1.0, 0.5 - distance))


def _render(size: int) -> bytearray:
    pixels = bytearray(size * size * 4)
    half = size / 2.0
    bg_half = half - size * 0.015
    bg_radius = size * 0.235
    tile_half = size * 0.155
    tile_radius = size * 0.045
    gap = size * 0.145
    centers = (
        (half - gap, half - gap), (half + gap, half - gap),
        (half - gap, half + gap), (half + gap, half + gap),
    )
    for y in range(size):
        for x in range(size):
            px, py = x + 0.5, y + 0.5
            bg = _coverage(_tile_distance(px, py, half, half, bg_half, bg_radius))
            tile = max(
                _coverage(_tile_distance(px, py, cx, cy, tile_half, tile_radius))
                for cx, cy in centers
            )
            alpha = max(bg, tile)
            if alpha <= 0.0:
                continue
            r = GREEN[0] + (WHITE[0] - GREEN[0]) * tile
            g = GREEN[1] + (WHITE[1] - GREEN[1]) * tile
            b = GREEN[2] + (WHITE[2] - GREEN[2]) * tile
            index = (y * size + x) * 4
            pixels[index] = int(round(r))
            pixels[index + 1] = int(round(g))
            pixels[index + 2] = int(round(b))
            pixels[index + 3] = int(round(alpha * 255))
    return pixels


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data)) + tag + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def _encode_png(size: int, pixels: bytearray) -> bytes:
    raw = bytearray()
    stride = size * 4
    for y in range(size):
        raw.append(0)
        raw.extend(pixels[y * stride:(y + 1) * stride])
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + _png_chunk(b"IEND", b"")
    )


def _encode_ico(images) -> bytes:
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = bytearray()
    blobs = bytearray()
    for size, data in images:
        dimension = 0 if size >= 256 else size
        entries.extend(struct.pack("<BBBBHHII", dimension, dimension, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
        blobs.extend(data)
    return header + bytes(entries) + bytes(blobs)


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    assets = root / "assets"
    assets.mkdir(exist_ok=True)
    images = [(size, _encode_png(size, _render(size))) for size in SIZES]
    (assets / "deskpack.ico").write_bytes(_encode_ico(images))
    (assets / "deskpack.png").write_bytes(dict(images)[256])
    print(f"wrote {assets / 'deskpack.ico'} and {assets / 'deskpack.png'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
