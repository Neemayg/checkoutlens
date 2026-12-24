"""Read, cut and write the PNG screenshots our own browser takes. Standard library only.

It replaces an image library that was used for one crop. It is strict on purpose: 8-bit RGB or
RGBA, not interlaced, every checksum right and no missing or extra data. Anything else raises
PngError, so a damaged screenshot can never become a wrong picture attached to a finding.
"""

import struct
import zlib
from collections.abc import Iterator
from dataclasses import dataclass

SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_PIXELS = 178_956_970        # about 1170 x 150,000: far beyond any page we capture
_CHANNELS = {2: 3, 6: 4}        # PNG colour type -> bytes per pixel
_READ = 1 << 20                 # decompress at most this much at a time


class PngError(ValueError):
    """The file is not a PNG this module accepts."""


@dataclass(frozen=True)
class Picture:
    width: int
    height: int
    channels: int               # 3 = RGB, 4 = RGBA
    rows: tuple[bytes, ...]

    def pixel(self, x: int, y: int) -> tuple[int, ...]:
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise IndexError((x, y))
        return tuple(self.rows[y][x * self.channels:(x + 1) * self.channels])


def _chunks(png: bytes) -> Iterator[tuple[bytes, bytes]]:
    if not png.startswith(SIGNATURE):
        raise PngError("not a PNG file")
    at = len(SIGNATURE)
    while at < len(png):
        if at + 12 > len(png):
            raise PngError("truncated chunk")
        (length,) = struct.unpack_from(">I", png, at)
        kind, end = png[at + 4:at + 8], at + 8 + length
        if end + 4 > len(png):
            raise PngError("truncated chunk")
        if struct.unpack_from(">I", png, end)[0] != zlib.crc32(png[at + 4:end]):
            raise PngError("chunk checksum does not match")
        yield kind, png[at + 8:end]
        at = end + 4
        if kind == b"IEND":
            if at != len(png):
                raise PngError("data after the end of the image")
            return
    raise PngError("no end marker")


def _paeth(a: int, b: int, c: int) -> int:
    pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
    return a if pa <= pb and pa <= pc else b if pb <= pc else c


class _Unfilter:
    """Undo the per-row PNG filters (PNG specification, section 9)."""

    def __init__(self, stride: int, bpp: int) -> None:
        self.bpp, self.stride = bpp, stride
        self.prev = bytes(stride)
        self.low = int.from_bytes(b"\x7f" * stride, "big")
        self.high = int.from_bytes(b"\x80" * stride, "big")

    def row(self, kind: int, data: bytes) -> bytes:
        bpp, prev = self.bpp, self.prev
        if kind == 0:
            out = data
        elif kind == 2:     # Up, the one Chromium writes: add whole rows, byte by byte, at once
            a, b = int.from_bytes(data, "big"), int.from_bytes(prev, "big")
            total = ((a & self.low) + (b & self.low)) ^ ((a ^ b) & self.high)
            out = total.to_bytes(self.stride, "big")
        elif kind in (1, 3, 4):
            cur = bytearray(data)
            for i in range(self.stride):
                left = cur[i - bpp] if i >= bpp else 0
                if kind == 1:
                    add = left
                elif kind == 3:
                    add = (left + prev[i]) >> 1
                else:
                    add = _paeth(left, prev[i], prev[i - bpp] if i >= bpp else 0)
                cur[i] = (cur[i] + add) & 255
            out = bytes(cur)
        else:
            raise PngError(f"unknown row filter {kind}")
        self.prev = out
        return out


def _header(data: bytes) -> tuple[int, int, int]:
    if len(data) != 13:
        raise PngError("bad image header")
    width, height, depth, colour, *other = struct.unpack(">IIBBBBB", data)
    if depth != 8 or colour not in _CHANNELS or any(other):   # compression, filter, interlace
        raise PngError("only 8-bit RGB or RGBA PNGs without interlacing are accepted")
    if not width or not height or width * height > MAX_PIXELS:
        raise PngError(f"image size not accepted: {width} x {height}")
    return width, height, _CHANNELS[colour]


def size(png: bytes) -> tuple[int, int]:
    """Width and height, from the header alone."""
    kind, data = next(_chunks(png), (b"", b""))
    if kind != b"IHDR":
        raise PngError("no image header")
    return _header(data)[:2]


def decode(png: bytes, area: tuple[int, int, int, int] | None = None) -> Picture:
    """The picture, or only its (left, top, right, bottom) area. The whole file is checked
    either way, but only the rows of the area are kept in memory."""
    parts = list(_chunks(png))
    if parts[0][0] != b"IHDR" or any(k == b"IHDR" for k, _ in parts[1:]):
        raise PngError("no image header, or more than one")
    for kind, _ in parts:
        if not kind[0] & 0x20 and kind not in (b"IHDR", b"IDAT", b"IEND"):
            raise PngError(f"unexpected chunk {kind!r}")
        if kind == b"tRNS":
            raise PngError("transparent-colour images are not accepted")
    width, height, bpp = _header(parts[0][1])
    left, top, right, bottom = area or (0, 0, width, height)
    if not (0 <= left < right <= width and 0 <= top < bottom <= height):
        raise PngError("the area is outside the image")

    line = width * bpp + 1
    unfilter = _Unfilter(line - 1, bpp)
    rows: list[bytes] = []
    pending, y = b"", 0
    inflate = zlib.decompressobj()
    try:
        for data in (d for k, d in parts if k == b"IDAT"):
            while data and not inflate.eof:
                pending += inflate.decompress(data, _READ)
                data = inflate.unconsumed_tail
                full = len(pending) // line
                if y + full > height:
                    raise PngError("more image data than the header says")
                for n in range(full):
                    if y < bottom:
                        at = n * line
                        row = unfilter.row(pending[at], pending[at + 1:at + line])
                        if y >= top:
                            rows.append(row[left * bpp:right * bpp])
                    y += 1
                pending = pending[full * line:]
            if data or inflate.unused_data:
                raise PngError("data after the compressed image")
        pending += inflate.flush()
    except zlib.error as e:
        raise PngError(f"image data cannot be read: {e}") from None
    if y != height or pending or not inflate.eof:
        raise PngError("the image data is incomplete or too long")
    return Picture(right - left, bottom - top, bpp, tuple(rows))


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def encode(pic: Picture) -> bytes:
    """A plain PNG with nothing in it but the pixels: no text, time or colour-profile data."""
    if len(pic.rows) != pic.height or any(len(r) != pic.width * pic.channels for r in pic.rows):
        raise PngError("rows do not match the picture size")
    colour = {3: 2, 4: 6}[pic.channels]
    header = struct.pack(">IIBBBBB", pic.width, pic.height, 8, colour, 0, 0, 0)
    body = zlib.compress(b"".join(b"\0" + r for r in pic.rows), 9)
    return SIGNATURE + _chunk(b"IHDR", header) + _chunk(b"IDAT", body) + _chunk(b"IEND", b"")


def blank(width: int, height: int, colour: tuple[int, int, int]) -> Picture:
    return Picture(width, height, 3, (bytes(colour) * width,) * height)
