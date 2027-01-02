"""Pictures of every kind for art_test.py, and what they ought to look like when they are small"""
import io
import struct
import zlib

import numpy as np
from PIL import Image, ImageDraw, ImageOps


def scene(w, h, seed=1):
    """As covers are: soft colours, a strong shape, fine grain, letters with hard edges. Not the same mirrored or turned."""
    r = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w].astype(np.float32) / max(w, h, 2)
    a = np.stack([110 + 90 * np.sin(3 * x + seed), 90 + 80 * np.sin(4 * y + 2 * x), 140 + 90 * np.cos(3 * y - x + seed)], -1)
    a += r.normal(0, 9, (h, w, 1))
    im = Image.fromarray(a.clip(0, 255).astype(np.uint8))
    d, k = ImageDraw.Draw(im), max(w, h)
    c = [tuple(int(v) for v in r.integers(0, 256, 3)) for _ in range(5)]
    d.ellipse((.55 * w, .1 * h, .55 * w + .3 * k, .1 * h + .3 * k), fill=c[0])
    d.polygon([(.1 * w, .8 * h), (.35 * w, .25 * h), (.6 * w, .8 * h)], fill=c[1])
    for i in range(5):
        d.rectangle(((.1 + .13 * i) * w, .85 * h, (.18 + .13 * i) * w, .93 * h), fill=(250, 250, 240) if i % 2 else (15, 15, 20))
        d.line((.05 * w, (.05 + .03 * i) * h, .5 * w, (.05 + .05 * i) * h), fill=c[2 + i % 3], width=max(1, k // 80))
    return im


def mean(a, axis, at):
    """The mean of all that lies between these places, which may be inside pixels: running sums"""
    a = np.moveaxis(a, axis, 0)
    s = np.concatenate([np.zeros((1, *a.shape[1:])), np.cumsum(a, 0, dtype=np.float64)])
    i = np.clip(at.astype(int), 0, len(a) - 1)
    e = s[i] + (at - i)[:, None, None] * a[i]
    return np.moveaxis((e[1:] - e[:-1]) / (at[1:] - at[:-1])[:, None, None], 0, axis)


def wanted(a, n):
    """The square in the middle of it with n x n pixels, each the mean of what it covers, and as much sharper as coverdraw.h makes it.
    The cut is at a whole pixel, counted from the left and the top of what is in the file; that may be upside down: so there may be several"""
    def begins(size):
        spare = size * f - n
        o = max(0, int(spare + 1e-4)) // 2
        return {round(o, 3), round(spare - o, 3)}
    h, w = a.shape[:2]
    f, out = n / min(w, h), []
    for y in begins(h):
        for x in begins(w):
            b = mean(mean(a.astype(np.float64), 0, (np.arange(n + 1) + y) / f), 1, (np.arange(n + 1) + x) / f)
            p = np.pad(b @ [.299, .587, .114], 1, mode="edge")
            e = 4 * p[1:-1, 1:-1] - p[:-2, 1:-1] - p[2:, 1:-1] - p[1:-1, :-2] - p[1:-1, 2:]
            out.append((b + (e * 9 / 128)[..., None]).clip(0, 255))
    return np.array(out)


def noise(got, want):
    """in dB, pixel by pixel; and how wrong the worst 4 x 4 pixels are together, of 255: the best of those that would be right"""
    def one(e):
        m, (h, w) = float((e ** 2).mean()), (len(e) // 4, e.shape[1] // 4)
        return 10 * np.log10(255 ** 2 / max(m, 1e-3)), float(np.abs(e.reshape(h, 4, w, 4, 3).mean((1, 3))).max())
    return max(one(got - w) for w in want)


def seen(b):
    """what a program for the computer makes of a JPEG"""
    return np.asarray(ImageOps.exif_transpose(Image.open(io.BytesIO(b))).convert("RGB"))


def jpeg(im, q=88, **k):
    b = io.BytesIO()
    im.save(b, "JPEG", quality=q, **k)
    return b.getvalue()


def exif(turned, thumb=b""):
    """as cameras write it: how it was held, and a small picture"""
    first = struct.pack("<HHHIHH", 1, 0x112, 3, 1, turned, 0)
    at = 8 + len(first) + 4
    second = struct.pack("<H", 3) + struct.pack("<HHII", 0x103, 3, 1, 6) + struct.pack("<HHII", 0x201, 4, 1, at + 42) + struct.pack("<HHII", 0x202, 4, 1, len(thumb)) + bytes(4)
    return b"Exif\0\0" + b"II*\0" + struct.pack("<I", 8) + first + struct.pack("<I", at if thumb else 0) + (second + thumb if thumb else b"")


def bmp(im, bits=24, down=False):
    a = np.asarray(im.convert("RGB"))[..., ::-1]
    h, w = a.shape[:2]
    if bits == 32:
        a = np.concatenate([a, np.full((h, w, 1), 77, np.uint8)], 2)
    a = a.reshape(h, -1)
    a = np.pad(a, ((0, 0), (0, -a.shape[1] % 4)))
    return b"BM" + struct.pack("<IIIIiiHHIIiiII", 54 + a.size, 0, 54, 40, w, -h if down else h, 1, bits, 0, a.size, 0, 0, 0, 0) + (a if down else a[::-1]).tobytes()


# ---- PNG: also the kinds that few programs write

def chunk(kind, b):
    return struct.pack(">I", len(b)) + kind + b + struct.pack(">I", zlib.crc32(kind + b))


def _bytes(a, bits):
    h, w, c = a.shape
    a = a.reshape(h, w * c)
    if bits == 16:
        return a.astype(">u2").view(np.uint8).reshape(h, -1)
    if bits == 8:
        return a.astype(np.uint8)
    k = 8 // bits
    a = np.pad(a, ((0, 0), (0, -a.shape[1] % k))).reshape(h, -1, k).astype(np.uint32)
    return (a << (np.arange(k)[::-1] * bits)).sum(-1).astype(np.uint8)


def _filtered(rows, bpp, how):
    """how: one of the five ways, or None = all of them in turn"""
    out, up = [], np.zeros(rows.shape[1], np.uint8)
    for i, x in enumerate(rows):
        f = i * 7 % 5 if how is None else how
        a, c = (np.concatenate([np.zeros(bpp, np.uint8), v])[:len(x)].astype(int) for v in (x, up))
        b = up.astype(int)
        p = a + b - c
        pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
        guess = (0, a, b, (a + b) // 2, np.where((pa <= pb) & (pa <= pc), a, np.where(pb <= pc, b, c)))[f]
        out.append(bytes([f]) + ((x.astype(int) - guess) & 255).astype(np.uint8).tobytes())
        up = x
    return b"".join(out)


PASSES = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))


def png(im, kind=2, bits=8, laced=0, how=None, idat=8192, level=6, strategy=0, window=15, clear=False, before=b"", on=(0, 0, 0)):
    """kind: as in the file: 0 grey, 2 colours, 3 with a table of them, 4 grey and 6 colours with how much each pixel covers.
    clear: some colours of the table cover little, or with kind 0 and 2 one covers nothing. Returns the file and what it shows on such a ground."""
    im = im.convert("RGB")
    a, (w, h) = np.asarray(im).astype(int), im.size
    on = np.array(on)
    covers = np.clip(np.hypot(*np.meshgrid(np.linspace(-1, 1, w), np.linspace(-1, 1, h))) * -255 + 380, 0, 255).astype(int)[..., None]
    table, most, up = b"", (1 << bits) - 1, 257 if bits == 16 else 1
    if kind in (2, 6):
        n, see = a * up, a
    elif kind in (0, 4):
        n = (np.asarray(im.convert("L")).astype(int)[..., None] * most + 127) // 255
        see = np.repeat(n * (255 / most), 3, 2)
    else:
        q = im.quantize(1 << bits)
        colours = np.array(q.getpalette()[:3 << bits]).reshape(-1, 3)
        n = np.asarray(q)[..., None].astype(int)
        see = colours[n[..., 0]]
        table = chunk(b"PLTE", colours.astype(np.uint8).tobytes())
        if clear:
            of = np.linspace(255, 0, len(colours)).astype(int)
            see = on + (see - on) * (of[n[..., 0]][..., None] / 255)
            table += chunk(b"tRNS", of.astype(np.uint8).tobytes())
    if kind >= 4:
        n, see = np.concatenate([n, covers * up], 2), on + (see - on) * (covers / 255)
    if kind in (0, 2) and clear:  # the colour that most of its pixels have, or one of those
        one = max(map(tuple, n.reshape(-1, n.shape[2])[::97]), key=[tuple(v) for v in n.reshape(-1, n.shape[2])[::97]].count)
        see = np.where((n == one).all(-1)[..., None], on, see)
        table = chunk(b"tRNS", struct.pack(f">{len(one)}H", *one))
    bpp = max(1, bits * n.shape[2] // 8)
    raw = b"".join(_filtered(_bytes(n[y::dy, x::dx], bits), bpp, how) for x, y, dx, dy in (PASSES if laced else ((0, 0, 1, 1),)) if n[y::dy, x::dx].size)
    z = zlib.compressobj(level, 8, window, 9, strategy)
    z = z.compress(raw) + z.flush()
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, bits, kind, 0, 0, laced)) + before + table + \
        b"".join(chunk(b"IDAT", z[i:i + idat]) for i in range(0, len(z), idat)) + chunk(b"IEND", b""), see
