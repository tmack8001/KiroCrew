#!/usr/bin/env python3
"""Prototype: flag PR screenshots whose caption says dark/light but whose pixels disagree.

Luminance = average brightness of an image, 0 (black) to 255 (white).
Measured on real PR images: dark shots ~25-40, light shots ~190-253.

Usage:
  screenshot_theme_check.py CAPTION=FILE.png [CAPTION=FILE.png ...]
  screenshot_theme_check.py --self-test

Exit 0 when nothing contradicts, 1 when a caption contradicts its image.
Captions that name no theme are skipped. Only 8-bit, non-interlaced PNG is read.

Prototype for discussion, not wired into CI. Stdlib only.
shortcut: PNG only, no interlace or 16-bit; a real version would sit beside
.github/scripts/pr-attachment-evidence.sh and use its downloaded files.
"""
import re
import struct
import sys
import tempfile
import zlib
from pathlib import Path

DARK_MAX = 90    # mean luminance below this counts as dark
LIGHT_MIN = 160  # mean luminance above this counts as light
CHANNELS = {0: 1, 2: 3, 4: 2, 6: 4}  # PNG colour type -> bytes per pixel


def mean_luminance(path):
    data = Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, hdr = 8, b"", None
    while pos < len(data):
        n, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        if kind == b"IHDR":
            hdr = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat += body
        pos += 12 + n
    w, h, depth, ctype, _, _, interlace = hdr
    if depth != 8 or interlace or ctype not in CHANNELS:
        raise ValueError("unsupported PNG (need 8-bit, non-interlaced, grey/RGB/alpha)")
    bpp = CHANNELS[ctype]
    stride = w * bpp
    raw = zlib.decompress(idat)
    prev = bytearray(stride)
    total = count = 0
    step = max(1, h // 200)  # sample rows to stay fast on large shots
    for y in range(h):
        off = y * (stride + 1)
        f, line = raw[off], bytearray(raw[off + 1:off + 1 + stride])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if f == 1:
                line[i] = (line[i] + a) & 255
            elif f == 2:
                line[i] = (line[i] + b) & 255
            elif f == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 255
        prev = line
        if y % step:
            continue
        for x in range(0, w, 4):
            px = line[x * bpp:x * bpp + bpp]
            if ctype in (0, 4):
                lum = px[0]
            else:
                lum = 0.299 * px[0] + 0.587 * px[1] + 0.114 * px[2]
            total += lum
            count += 1
    return total / max(count, 1)


def claimed_theme(caption):
    c = caption.lower()
    d, l = re.search(r"\bdark\b", c), re.search(r"\blight\b", c)
    if d and not l:
        return "dark"
    if l and not d:
        return "light"
    return None  # no theme, or both named: nothing to check


def check(caption, path):
    lum = mean_luminance(path)
    claim = claimed_theme(caption)
    if claim == "dark" and lum >= LIGHT_MIN or claim == "light" and lum <= DARK_MAX:
        return f"MISMATCH: caption says {claim} but luminance is {lum:.0f}: {caption} ({path})"
    return None


def _png(path, grey):
    row = b"\x00" + bytes([grey]) * 8
    raw = row * 8
    def chunk(k, b):
        return struct.pack(">I", len(b)) + k + b + struct.pack(">I", zlib.crc32(k + b))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 0, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def self_test():
    with tempfile.TemporaryDirectory() as d:
        dark, light = Path(d, "dark.png"), Path(d, "light.png")
        _png(dark, 26)
        _png(light, 252)
        assert check("Close dialog in the dark theme", dark) is None
        assert check("Close dialog in the light theme", light) is None
        assert check("Close dialog in the dark theme", light)
        assert check("Panel in the light theme", dark)
        assert check("Stale-session preview", light) is None
    print("self-test ok")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["--self-test"]:
        self_test()
        sys.exit(0)
    bad = 0
    for a in args:
        cap, _, f = a.rpartition("=")
        msg = check(cap, f)
        if msg:
            print(msg)
            bad = 1
    sys.exit(bad)
