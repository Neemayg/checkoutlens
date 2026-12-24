"""The PNG reader and writer behind evidence crops. Chromium is the outside judge: it draws the
same file and reports its pixels. Damaged or unusual files must be refused, never guessed at."""

import base64
import random
import struct
import zlib

import pytest
from playwright.sync_api import Browser

from checkoutlens_evidence import crop_png
from checkoutlens_evidence import png as pnglib
from checkoutlens_evidence.png import Picture, PngError, decode, encode

PIXELS = """async (b64) => {
  const im = new Image(); im.src = 'data:image/png;base64,' + b64; await im.decode();
  const c = document.createElement('canvas'); c.width = im.width; c.height = im.height;
  const x = c.getContext('2d'); x.drawImage(im, 0, 0);
  const d = x.getImageData(0, 0, c.width, c.height).data; let s = '';
  for (let i = 0; i < d.length; i++) if (i % 4 < 3) s += d[i].toString(16).padStart(2, '0');
  return [c.width, c.height, s]; }"""


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def _file(raw: bytes, w: int, h: int, colour: int = 2, depth: int = 8, interlace: int = 0,
          extra: bytes = b"", tail: bytes = b"") -> bytes:
    head = struct.pack(">IIBBBBB", w, h, depth, colour, 0, 0, interlace)
    return (pnglib.SIGNATURE + _chunk(b"IHDR", head) + extra
            + _chunk(b"IDAT", zlib.compress(raw)) + _chunk(b"IEND", b"") + tail)


def _noise(w: int, h: int, channels: int, seed: int = 7) -> Picture:
    r = random.Random(seed)  # noqa: S311 - test data
    return Picture(w, h, channels, tuple(r.randbytes(w * channels) for _ in range(h)))


@pytest.mark.parametrize("channels", [3, 4])
def test_encode_then_decode_gives_the_same_pixels_and_only_pixels(channels: int) -> None:
    pic = _noise(33, 21, channels)
    data = encode(pic)
    assert decode(data) == pic
    assert [k for k, _ in pnglib._chunks(data)] == [b"IHDR", b"IDAT", b"IEND"]
    part = decode(data, (5, 3, 20, 11))
    assert part.rows == tuple(r[5 * channels:20 * channels] for r in pic.rows[3:11])


def _filtered(kind: int, rows: list[bytes], y: int) -> bytes:
    """Apply a row filter to RGBA rows, written from the PNG specification."""
    up, out = rows[y - 1] if y else bytes(len(rows[0])), bytearray()
    for i, v in enumerate(rows[y]):
        a = rows[y][i - 4] if i >= 4 else 0
        b, c = up[i], up[i - 4] if i >= 4 else 0
        p = min((a, b, c), key=lambda q: abs(a + b - c - q))
        out.append((v - (0, a, b, (a + b) // 2, p)[kind]) % 256)
    return bytes(out)


@pytest.mark.parametrize("colour", [2, 6])
def test_every_row_filter_is_read_as_chromium_reads_it(browser: Browser, colour: int) -> None:
    w, h, bpp = 13, 25, 3 if colour == 2 else 4
    r = random.Random(3)  # noqa: S311 - test data
    raw = bytearray(b"".join(bytes([y % 5]) + r.randbytes(w * bpp) for y in range(h)))
    if colour == 6:       # opaque only: a canvas cannot return exact colours under transparency
        opaque = [bytes(b | 255 if i % 4 == 3 else b for i, b in enumerate(r.randbytes(w * 4)))
                  for _ in range(h)]
        raw = bytearray(b"".join(bytes([y % 5]) + _filtered(y % 5, opaque, y) for y in range(h)))
    data = _file(bytes(raw), w, h, colour)
    pic = decode(data)
    rgb = b"".join(x[i:i + 3] for x in pic.rows for i in range(0, len(x), bpp))
    page = browser.new_page()
    assert page.evaluate(PIXELS, base64.b64encode(data).decode()) == [
        w, h, rgb.hex()]
    page.close()


def test_a_crop_of_a_real_screenshot_shows_what_chromium_shows(browser: Browser) -> None:
    ctx = browser.new_context(viewport={"width": 390, "height": 500}, device_scale_factor=3)
    page = ctx.new_page()
    page.set_content("<body style='background:linear-gradient(red,blue);height:1500px'>"
                     "<p style='position:absolute;top:900px;left:40px'>Handling fee ₹49</p>")
    shot = page.screenshot(full_page=True)
    out = crop_png(shot, (40, 900, 150, 20), 3.0)
    assert out is not None
    w, h, crop = page.evaluate(PIXELS, base64.b64encode(out).decode())
    full_w, _, full = page.evaluate(PIXELS, base64.b64encode(shot).decode())
    ctx.close()
    left, top = (40 - 12) * 3, (900 - 12) * 3
    assert (w, h) == ((150 + 24) * 3, (20 + 24) * 3)
    want = "".join(full[((top + y) * full_w + left) * 6:][:w * 6] for y in range(h))
    assert crop == want and len(set(want[i:i + 6] for i in range(0, len(want), 6))) > 20


GOOD = _file(b"".join(b"\0" + bytes(12) for _ in range(4)), 4, 4)


@pytest.mark.parametrize("bad", [
    b"", b"GIF89a", pnglib.SIGNATURE, GOOD[:-1], GOOD[:40], GOOD[:-12], GOOD + b"x",
    GOOD[:45] + bytes([GOOD[45] ^ 1]) + GOOD[46:],                       # one flipped bit
    _file(b"\0" + bytes(12), 4, 4),                                      # rows missing
    _file(b"".join(b"\0" + bytes(12) for _ in range(5)), 4, 4),          # a row too many
    _file(b"".join(b"\0" + bytes(12) for _ in range(4)) + b"\0", 4, 4),
    _file(b"".join(b"\5" + bytes(12) for _ in range(4)), 4, 4),          # unknown filter
    _file(bytes(20), 4, 4, colour=0), _file(bytes(20), 4, 4, colour=3),
    _file(bytes(100), 4, 4, depth=16), _file(bytes(52), 4, 4, interlace=1),
    _file(b"", 0, 4), _file(b"", 200_000, 200_000),
    _file(bytes(52), 4, 4, extra=_chunk(b"PLTE", bytes(3))),
    _file(bytes(52), 4, 4, extra=_chunk(b"tRNS", bytes(6))),
    pnglib.SIGNATURE + _chunk(b"IDAT", b"") + _chunk(b"IEND", b""),
])
def test_damaged_or_unusual_files_are_refused(bad: bytes) -> None:
    with pytest.raises(PngError):
        decode(bad)


def test_an_area_outside_the_picture_is_refused() -> None:
    assert decode(GOOD).height == 4
    for area in ((0, 0, 5, 4), (0, 0, 4, 5), (2, 0, 2, 4), (-1, 0, 4, 4)):
        with pytest.raises(PngError):
            decode(GOOD, area)


def test_a_small_file_that_unpacks_to_far_too_much_is_stopped_early() -> None:
    with pytest.raises(PngError, match="more image data"):
        decode(_file(bytes(80_000_000), 4, 4))
