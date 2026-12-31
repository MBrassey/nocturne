#!/usr/bin/env python3
"""The program Photos: every kind of picture against the exact mean of its pixels, damaged files, and the program in the simulator.

  photos_test.py [pictures | ways | grid | damaged | speed | program]...       REAL=dir: `pictures` looks at the photos of that folder, too

What the display shows is compared with the original scaled down exactly (each pixel the mean of the area it covers). A perfect
picture in 16 bits with the ordered dither has a noise of 37 to 40 dB; the copy in memory is limited to about 3 bits a pixel, which
costs photos some more. So a photo has to reach 29.5 dB pixel by pixel (25 where each pixel of the file is one of the display), and 36 dB for the means of 4 x 4 pixels, where the dither
does not count and every wrong colour, shift or missing piece does. (One pixel beside: 25 dB.) Around it lies its light, which is compared
with a model of it. The first look of each, right after the key, is measured, too: it may be soft, but its colours are right."""
import io, os, shutil, struct, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from itertools import groupby
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
import fat
from rows import ENTRY, ROW

HERE = Path(__file__).resolve().parent
JOBS = int(os.environ.get("JOBS", 8))
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "MTOOLS_SKIP_CHECK": "1", "LC_ALL": "C.UTF-8"}
bad = 0


def check(name, ok, out=""):
    global bad
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else "\n" + str(out)[-1500:]), flush=True)
    bad |= not ok


def scene(w, h, seed=1):
    """A picture as from a camera: soft sky, hills, fine leaves, sharp edges, strong colours. Not the same mirrored or turned."""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w].astype(np.float32) / max(w, h)
    sky = np.stack([90 + 150 * y, 140 + 90 * y, 235 - 40 * y], -1)
    hill = .35 + .1 * np.sin(5 * x + 1) + .03 * np.sin(23 * x)
    leaves = Image.fromarray(rng.integers(0, 256, (h, w)).astype(np.uint8)).filter(ImageFilter.GaussianBlur(max(w, h) / 400))
    leaves = np.asarray(leaves, np.float32) - 128
    leaves = leaves / (leaves.std() + 1e-6)
    ground = np.stack([70 + 60 * x + 22 * leaves, 110 - 50 * x + 25 * leaves, 40 + 14 * leaves], -1)
    im = Image.fromarray(np.where((y > hill * h / max(w, h) * 1.3)[..., None], ground, sky).clip(0, 255).astype(np.uint8))
    d, k = ImageDraw.Draw(im), max(w, h)
    d.ellipse((.7 * w, .1 * h, .7 * w + .1 * k, .1 * h + .1 * k), fill=(255, 220, 90))
    d.rectangle((.12 * w, .45 * h, .3 * w, .85 * h), fill=(200, 40, 35))
    d.polygon([(.1 * w, .45 * h), (.21 * w, .3 * h), (.32 * w, .45 * h)], fill=(60, 30, 30))
    d.rectangle((.17 * w, .55 * h, .22 * w, .65 * h), fill=(250, 250, 240))
    for i in range(6):
        d.line((.45 * w, (.5 + .05 * i) * h, .9 * w, (.6 + .05 * i) * h), fill=(20 * i, 30, 255 - 40 * i), width=max(1, k // 150))
    return im


def mean(a, tw, th):
    """Exact: running sums, read between the pixels as well"""
    for axis, n in ((0, th), (1, tw)):
        a = np.moveaxis(a, axis, 0)
        s = np.concatenate([np.zeros((1, *a.shape[1:])), np.cumsum(a, 0, dtype=np.float64)])
        at = np.arange(n + 1) * (len(a) / n)
        i = np.minimum(at.astype(int), len(a) - 1)
        e = s[i] + (at - i)[:, None, None] * a[i]
        a = np.moveaxis((e[1:] - e[:-1]) * (n / len(a)), 0, axis)
    return a


UPRIGHT = [None, None, Image.FLIP_LEFT_RIGHT, Image.ROTATE_180, Image.FLIP_TOP_BOTTOM, Image.TRANSPOSE, Image.ROTATE_270, Image.TRANSVERSE, Image.ROTATE_90]


def wanted(im, turns=0, down=160, orientation=1):
    """What the display ought to show: the picture upright, turned by quarters, in the middle; down: so many rows are free. It begins with an even
    column, and one as high as the display has an even number of them."""
    im = im.convert("RGB")
    im = im.transpose(UPRIGHT[orientation]) if orientation > 1 else im
    for _ in range(turns):
        im = im.transpose(Image.ROTATE_270)
    w, h = im.size
    if w * down > h * 128:
        if w > 128: w, h = 128, max(1, (h * 128 + w // 2) // w)
    elif h > down: w, h = max(1, (w * down + h // 2) // h + 1 & ~1), down
    a = np.zeros((160, 128, 3))
    x, y = (128 - w) // 2 & ~1, (160 - h) // 2
    a[y:y + h, x:x + w] = mean(np.asarray(im, np.float32), w, h)
    return light(a, (x, y, w, h)), (x, y, w, h)


def light(a, area):
    """The light of a photo in the dark around it: the colours of its edge (16 fields on each side, of 8 x 4 pixels) go on outwards. They flow into
    each other, more so with each pixel, and get darker: from 0.62 to 0.10 at the end of the display, 32 pixels away at least."""
    x0, y0, w, h = area
    inner = a[y0:y0 + h, x0:x0 + w]

    def fields(rim):
        """of a strip along the edge: (length, 4, 3)"""
        n = -(-len(rim) // 8)
        return [rim[(i := (2 * f + 1) * n // 32) * 8:i * 8 + 8].mean((0, 1)) for f in range(16)]
    side = inner.transpose(1, 0, 2)
    ring = np.array([*fields(side[:, :4]), *fields(inner[:, -4:]), *fields(side[::-1, -4:]), *fields(inner[::-1, :4])])
    unit = np.repeat([w / 16, h / 16, w / 16, h / 16], 16)[:, None]
    deep_x, deep_y = max(32, (129 - w) // 2), max(32, (161 - h) // 2)
    ys, xs = np.mgrid[0:160, 0:128]
    dx, dy = np.maximum(np.maximum(x0 - xs, xs - x0 - w + 1), 0), np.maximum(np.maximum(y0 - ys, ys - y0 - h + 1), 0)
    far = np.maximum(dx, dy)
    f = np.maximum(1 - np.hypot(dx / deep_x, dy / deep_y), 0)
    bright = .10 + .52 * f ** 1.6
    along_x, along_y = np.clip((xs - x0 + .5) / w * 16 - .5, -.5, 15.5), np.clip((ys - y0 + .5) / h * 16 - .5, -.5, 15.5)
    # above and below belong the corners to; clockwise from the upper left one
    at = np.where(dy >= dx, np.where(ys < y0, along_x, 47 - along_x), np.where(xs < x0, 63 - along_y, 16 + along_y))
    for d in range(1, far.max() + 1):
        ring = ring + np.minimum(.25, (.5625 + .10125 * d) / unit ** 2) * (np.roll(ring, 1, 0) - 2 * ring + np.roll(ring, -1, 0))
        here = far == d
        u = at[here]
        i = np.floor(u).astype(int)
        a[here] = (ring[i % 64] + (ring[(i + 1) % 64] - ring[i % 64]) * (u - i)[:, None]) * bright[here][:, None]
    return a


def db(e): return 99 if not (m := float((e ** 2).mean())) else 10 * np.log10(255 ** 2 / m)


def show(path, keys="", exe="photo", **env):
    out = f"{path}{keys}.ppm" if "FOLDER" not in env else str(Path(env.pop("OUT")) / f"{Path(path).name}{keys}.ppm")
    r = subprocess.run([HERE / exe, "show", path, out, keys], capture_output=True, text=True, env={**ENV, **env})
    got = np.asarray(Image.open(out), np.float32) if r.returncode == 0 and os.path.exists(out) else None
    return got, r.stdout + r.stderr


def small(e): return e[:e.shape[0] // 4 * 4, :e.shape[1] // 4 * 4].reshape(e.shape[0] // 4, 4, -1, 4, 3).mean((1, 3))


def compare(name, path, want, area, least=(29.5, 36), keys="", exe="photo", first=26, before=None, **env):
    """The noise in dB, pixel by pixel and for means of 4 x 4; how far the light around it is from its model; and the first look of it with the key
    that leads there from the photo before it (the same one here): its noise for means of 4 x 4 between the bars. first: it has to reach that, 0 = it has
    none. Returns what is wrong with it"""
    got, out = show(path, keys, exe, **env)
    if got is None: return name, "", out
    x, y, w, h = area
    e, wrong = got - want, []
    inner, around = e[y:y + h, x:x + w], e.copy()
    around[y:y + h, x:x + w] = 0
    a, b, l = db(inner), db(small(inner)) if min(w, h) > 3 else 99, abs(small(around))
    off = np.percentile(l, 99)
    says = f"{a:5.1f} dB, {b:5.1f}; around it {off:4.1f} beside"
    if a < least[0] or b < least[1]: wrong.append(f"noise, wanted {least}")
    if (off > 16 or l.mean() > 2.5) and min(w, h) > 15:  # the edge of a smaller one is less than a block: the model does not know how that goes on
        wrong.append(f"the light: {off:.1f}, on average {l.mean():.1f}")
    if max(shift := abs(inner.mean((0, 1)))) > 3: wrong.append(f"the colours: {shift}")
    if first:
        got, more = show(before or path, keys + "n1", exe, **env)
        if got is None: return name, says, more
        e = (got - want)[34:126, x:x + w] if h > 30 else (got - want)[y:y + h, x:x + w]
        a = db(small(e)) if min(w, h) > 3 else 99
        says += f"; first {a:5.1f} dB"
        if a < first: wrong.append(f"the first look: noise, wanted {first}")
        if max(shift := abs(e.mean((0, 1)))) > 5: wrong.append(f"its colours: {shift}")
    return name, says, "; ".join(wrong) + out if wrong else ""


def bmp(im, bits, top_down=False, masks=None, old=False, rle=False):
    """Kinds of BMP that Pillow does not write"""
    a = np.asarray(im.convert("RGB")).astype(np.uint32)
    h, w = a.shape[:2]
    colors = b""
    if bits <= 8:
        q = im.convert("RGB").quantize(1 << bits, dither=Image.Dither.FLOYDSTEINBERG)
        pal = (q.getpalette() + [0] * 768)[:3 << bits]
        colors = b"".join(bytes([pal[i + 2], pal[i + 1], pal[i]]) + (b"" if old else b"\0") for i in range(0, 3 << bits, 3))
        v, im = np.asarray(q).astype(np.uint32), q.convert("RGB")
    else:
        m = masks or ((0x7c00, 0x3e0, 0x1f) if bits == 16 else (0xff0000, 0xff00, 0xff))
        v = np.zeros((h, w), np.uint32)
        for k in range(3):
            n, low = bin(m[k]).count("1"), (m[k] & -m[k]).bit_length() - 1
            v |= ((a[:, :, k] >> (8 - n)) if n < 9 else a[:, :, k] << (n - 8)) << low
    rows = []
    for r in v if top_down else v[::-1]:
        if rle:
            out, i = bytearray(), 0
            while i < w:
                n = 1
                while i + n < w and n < 255 and (r[i + n] == r[i] if bits == 8 else r[i + n] == r[i + n % 2]): n += 1
                if n > 2 or i + 3 > w:
                    out += bytes([n, r[i] if bits == 8 else r[i] << 4 | r[i + 1 if n > 1 else i]])
                    i += n
                else:
                    n = min(w - i, 7)
                    p = [int(z) for z in r[i:i + n]]
                    p = p if bits == 8 else [a << 4 | b for a, b in zip(p[::2], p[1::2] + [0])]
                    out += bytes([0, n, *p]) + bytes(len(p) % 2)
                    i += n
            rows.append(bytes(out) + b"\0\0")
        elif bits >= 8:
            b = r.astype("<u4").view(np.uint8).reshape(w, 4)[:, :bits // 8].tobytes()
            rows.append(b + bytes(-len(b) % 4))
        else:
            b = np.packbits(((r[:, None] >> np.arange(bits)[::-1]) & 1).astype(np.uint8)).tobytes()
            rows.append(b + bytes(-len(b) % 4))
    body = b"".join(rows) + (b"\0\1" if rle else b"")
    extra = struct.pack("<3I", *masks) if masks else b""
    if old: head = struct.pack("<IHHHH", 12, w, h, 1, bits)
    else: head = struct.pack("<IiiHHIIiiII", 40, w, -h if top_down else h, 1, bits, 3 if masks else {0: 0, 8: 1, 4: 2}[bits if rle else 0], len(body), 0, 0, 0, 0)
    at = 14 + len(head) + len(extra) + len(colors)
    return struct.pack("<2sIHHI", b"BM", at + len(body), 0, 0, at) + head + extra + colors + body, im


def pictures(d):
    work = []
    big = scene(1600, 1200)
    photo = {s: scene(*s) if s != (1600, 1200) else big for s in ((1600, 1200), (1200, 1600), (1000, 800), (333, 250), (128, 160), (90, 70), (17, 9), (8, 8), (3000, 40), (31, 2000))}

    def jpeg(name, im, turns=0, least=(29.5, 36), orientation=1, **how):
        path = d / (name.replace(" ", "-").replace(":", "") + ".jpg")
        if orientation > 1:
            ex = Image.Exif()
            ex[0x112] = orientation
            how["exif"] = ex
        im.save(path, quality=how.pop("quality", 92), **how)
        want, area = wanted(Image.open(path), turns, orientation=orientation)
        work.append((name, path, want, area, least, "d" * turns))
    for (w, h), im in photo.items():
        # Tiny ones show the colour of each pixel, which has been halved in the file. A display full of noise is the hardest
        # for the copy. A picture two rows high has nothing that evens out the edges of its blocks.
        small, hard = max(w, h) < 100, (25, 36) if (w, h) == (128, 160) else (26, 36) if h == 40 else (29.5, 36)
        for how, sub in ("4:4:4", 0), ("4:2:2", 1), ("4:2:0", 2):
            for p in 0, 1:
                jpeg(f"JPEG {w}x{h} {how}{' progressive' * p}", im, subsampling=sub, progressive=bool(p), least=(24, 32) if small and sub else hard)
        jpeg(f"JPEG {w}x{h} grey", im.convert("L"), least=(32, 38))
        jpeg(f"JPEG {w}x{h} grey progressive", im.convert("L"), progressive=True, least=(32, 38))
    for o in range(2, 9):
        jpeg(f"EXIF {o}", photo[333, 250], orientation=o)
    for t in 1, 2, 3:
        jpeg(f"turned {t}", photo[1000, 800], turns=t)
        jpeg(f"turned {t} and EXIF 6", photo[333, 250], turns=t, orientation=6)
    jpeg("quality 40", big, quality=40)
    # sharp edges in very small files: their waves go far beyond black and white, and a progressive file is added up scan by scan
    rng, lines = np.random.default_rng(4), Image.new("RGB", (128, 160))
    for i in range(60):
        ImageDraw.Draw(lines).line([tuple(map(int, rng.integers(0, 160, 2))) for _ in range(2)], tuple(int(c) for c in rng.integers(0, 2, 3) * 255), int(rng.integers(1, 4)))
    for q in 3, 10:
        for p in 0, 1:
            jpeg(f"lines of quality {q}{' progressive' * p}", lines, quality=q, subsampling=0, progressive=bool(p), least=(24.5, 32))
    jpeg("quality 100", photo[333, 250], quality=100, subsampling=0)
    for n in 1, 3, 40:
        jpeg(f"restart after {n}", photo[333, 250], restart_marker_blocks=n)
        jpeg(f"restart after {n} progressive", photo[333, 250], restart_marker_blocks=n, progressive=True)
    jpeg("restart each row", big, restart_marker_rows=1)
    jpeg("optimized tables", photo[1000, 800], optimize=True)
    # what Pillow does not write
    for name, how in {"4:4:0": ["-pix_fmt", "yuvj440p"], "4:1:1": ["-pix_fmt", "yuvj411p"]}.items():
        for s in (1000, 800), (333, 250):
            src, path = d / f"src{s[0]}.png", d / f"{name.replace(':', '')}-{s[0]}.jpg"
            photo[s].save(src)
            r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-q:v", "2", *how, path], capture_output=True, text=True)
            if r.returncode: check(f"ffmpeg writes {name}", False, r.stderr)
            want, area = wanted(Image.open(path))
            work.append((f"JPEG {s[0]}x{s[1]} {name}", path, want, area, (30, 34), ""))
    for name, data, im in special_jpegs(photo[333, 250]):
        (path := d / (name.replace(" ", "-") + ".jpg")).write_bytes(data)
        want, area = wanted(im)
        work.append((name, path, want, area, (32, 36), ""))
    for s in (333, 250), (1000, 800), (90, 70), (17, 9):
        for name, how in {"24 bit": {"bits": 24}, "32 bit": {"bits": 32}, "16 bit": {"bits": 16}, "16 bit 5-6-5": {"bits": 16, "masks": (0xf800, 0x7e0, 0x1f)},
                          "32 bit other order": {"bits": 32, "masks": (0xff, 0xff00, 0xff0000)}, "10 bits a colour": {"bits": 32, "masks": (0x3ff00000, 0xffc00, 0x3ff)},
                          "8 bit": {"bits": 8}, "4 bit": {"bits": 4}, "1 bit": {"bits": 1}, "from the top": {"bits": 24, "top_down": True},
                          "8 bit packed": {"bits": 8, "rle": True}, "4 bit packed": {"bits": 4, "rle": True}, "OS/2": {"bits": 8, "old": True}}.items():
            data, im = bmp(photo[s], **how)
            (path := d / f"{name.replace(' ', '-').replace('/', '')}-{s[0]}.bmp").write_bytes(data)
            want, area = wanted(im)
            # dots of a few colours are the hardest there is for the copy; 15 bits lose up to 7 of 255
            work.append((f"BMP {s[0]}x{s[1]} {name}", path, want, area, (20, 30) if how["bits"] < 8 else (30, 32) if how["bits"] < 24 else (32, 36), ""))
    work += gifs(d, photo)
    real = sorted(Path(os.environ["REAL"]).glob("*.jpg")) if "REAL" in os.environ else []
    (d / "real").mkdir()
    for f in real: (d / "real" / f.name).symlink_to(f.resolve())
    with ThreadPoolExecutor(JOBS) as pool:
        for name, says, wrong in pool.map(lambda w: compare(*w[:6], first=0 if w[0].startswith(("GIF", "with a small one inside", "lines")) else 16 if w[0].startswith(("BMP", "JPEG 17", "JPEG 8x8")) else 24), work):
            check(f"{name:36s} {says}", says and not wrong, wrong)
        for name, says, wrong in pool.map(lambda i: compare(real[i].name, real[i], *wanted(Image.open(real[i]), orientation=Image.open(real[i]).getexif().get(0x112, 1)), (28, 38), first=30, before=real[i - 1],
                                                            FOLDER=str(d / "real"), OUT=str(d)), range(len(real))):
            check(f"{name:36s} {says}", says and not wrong, wrong)


def segments(b):
    """The pieces of a JPEG up to its (first) scan: [(marker, contents)], and the rest"""
    at, out = 2, []
    while b[at + 1] != 0xda:
        n = struct.unpack_from(">H", b, at + 2)[0]
        out.append((b[at + 1], b[at + 4:at + 2 + n]))
        at += 2 + n
    return out, b[at:]


def join(parts, rest): return b"\xff\xd8" + b"".join(struct.pack(">BBH", 255, m, len(c) + 2) + c for m, c in parts) + rest


def special_jpegs(im):
    """Files as other programs write them"""
    def save(im, **how):
        f = io.BytesIO()
        im.save(f, "jpeg", quality=92, **how)
        return f.getvalue()
    plain = save(im)
    parts, rest = segments(plain)
    yield "without JFIF", join([p for p in parts if p[0] != 0xe0], rest), Image.open(io.BytesIO(plain))
    yield "FF bytes between the pieces", plain[:2] + b"\xff\xff\xff" + plain[2:], Image.open(io.BytesIO(plain))
    yield "comments of all sizes", join([(0xfe, b"x" * n) for n in (0, 1, 60000)] + parts, rest), Image.open(io.BytesIO(plain))
    # red, green and blue as they are: Adobe says so, or their names do
    r, g, b = im.split()
    as_rgb = save(Image.merge("YCbCr", (r, g, b)), subsampling=0)
    parts, rest = segments(as_rgb)
    dec = Image.open(io.BytesIO(as_rgb))
    dec.draft("YCbCr", dec.size)
    want = Image.merge("RGB", dec.split()) if dec.mode == "YCbCr" else im
    no_jfif = [p for p in parts if p[0] != 0xe0]
    yield "Adobe RGB", join([(0xee, b"Adobe\0\x64\0\0\0\0\0")] + no_jfif, rest), want
    named = [(m, c if m != 0xc0 else c[:6] + b"R" + c[7:9] + b"G" + c[10:12] + b"B" + c[13:]) for m, c in no_jfif]
    yield "colours named R, G, B", join(named, rest[:5] + b"R" + rest[6:7] + b"G" + rest[8:9] + b"B" + rest[10:]), want
    # with a small picture inside, which is to be replaced by the real one; sideways
    big = im.resize((1600, 1200), Image.LANCZOS)
    tiny = save(Image.new("RGB", (160, 120), (255, 0, 255)))
    data = save(big)
    parts, rest = segments(data)
    for name in "MM", "II":
        yield f"with a small one inside {name}", join([(0xe1, exif(tiny, name))] + parts, rest), Image.open(io.BytesIO(data))


def exif(small, name="MM"):
    """What a camera writes about a photo that is upright, with a small picture"""
    order = ">" if name == "MM" else "<"
    ifd0 = struct.pack(order + "HHHII", 1, 0x112, 3, 1, 1 << 16 if order == ">" else 1) + struct.pack(order + "I", 8 + 2 + 12 + 4)
    ifd1 = struct.pack(order + "H", 2) + struct.pack(order + "HHII", 0x201, 4, 1, 56) + struct.pack(order + "HHII", 0x202, 4, 1, len(small)) + bytes(4)
    t = name.encode() + struct.pack(order + "HI", 42, 8) + ifd0 + ifd1
    return b"Exif\0\0" + t + bytes(56 - len(t)) + small


def gifs(d, photo):
    out = []
    for s in (333, 250), (1000, 800), (90, 70), (17, 9), (128, 160):
        for colors in 256, 16, 2:
            for laced in 0, 1:
                path = d / f"{s[0]}-{colors}-{laced}.gif"
                photo[s].quantize(colors, dither=Image.Dither.FLOYDSTEINBERG if colors > 2 else Image.Dither.NONE).save(path, interlace=laced)
                want, area = wanted(Image.open(path), down=160 - 2 * 19)  # these stay between the bars
                # of one in four passes each row of the display shows only the one of the file in its middle, not their mean
                out.append((f"GIF {s[0]}x{s[1]} {colors} colours{' in passes' * laced}", path, want, area, (27, 36) if laced and s[0] > 99 else (33, 38), ""))
    return out


def ways(d):
    """Turned, enlarged and moved while it is still being made (0: right from the start): what has been seen never disappears, and
    looks as before, whenever the system wants it drawn once more."""
    im, small = scene(1000, 750), io.BytesIO()
    im.resize((160, 120), Image.LANCZOS).save(small, "jpeg")
    im.save(d / "1.jpg", quality=88)
    im.save(d / "2.jpg", quality=88, progressive=True)
    im.resize((1600, 1200)).save(d / "3.jpg", quality=80, exif=exif(small.getvalue()))
    (d / "4.bmp").write_bytes(bmp(im.resize((400, 300)), 24)[0])
    keys = ("", "d300d", "300m100y600", "900m100y300b", "700m100y200y500n400d600b", "600d600m100y300yb", "200m100y100n100n100d100p900b", "0700d", "0500d400d",
            "01200m100y700b", "0400m100y900n300b", "0300d300d300m100y300b", "0300m100y4000n300b", "0300d300d4000m100y300n")
    with ThreadPoolExecutor(JOBS) as pool:
        for path, k, r in pool.map(lambda w: (*w, subprocess.run([HERE / "photo", "show", w[0], str(w[0]) + w[1] + ".ppm", w[1]], capture_output=True, text=True, env={**ENV, "HOLES": "1", "ERR": "0"})),
                                   [(p, k) for p in sorted(d.iterdir()) for k in keys]):
            check(f"nothing gets lost: {path.name} {k}", not r.returncode, r.stdout + r.stderr)
        # one read in 400 fails, that is one to five for each: it opens the file again and goes on as if nothing had been
        right = 0
        for path, k, r in pool.map(lambda w: (*w, subprocess.run([HERE / "photo", "show", w[0], str(w[0]) + w[1] + ".err", w[1]], capture_output=True, text=True, env={**ENV, "ERR": "400"})),
                                   [(p, k) for p in sorted(d.glob("*.jpg")) + [d / "4.bmp"] for k in keys]):
            a, b = (np.asarray(Image.open(f"{path}{k}.{x}"), np.float32) for x in ("ppm", "err"))
            silent = r.returncode == 2 and "cannot be shown: 5" in r.stdout  # it failed four times in a row
            right += not silent
            check(f"one read in 400 fails: {path.name} {k}", silent or (not r.returncode and db(a - b) > 34), r.stdout + r.stderr + f"{db(a - b):.1f} dB")
        check(f"{right} of {4 * len(keys)} are shown in spite of that", right > 3.5 * len(keys), "")
    # so much detail that the copy has to be shortened several times: disturbed at each moment
    grain = np.random.default_rng(3).normal(0, 45, (300, 240, 3))
    grain[:90] = 0
    grainy = Image.fromarray((np.asarray(scene(240, 300), np.float32) + grain).clip(0, 255).astype(np.uint8))
    grainy.save(d / "g1.jpg", quality=92)
    grainy.save(d / "g2.jpg", quality=92, progressive=True)
    (d / "g3.bmp").write_bytes(bmp(grainy, 24)[0])
    with ThreadPoolExecutor(JOBS) as pool:
        for path, r in pool.map(lambda p: (p, subprocess.run([HERE / "photo", "moments", p], capture_output=True, text=True, env=ENV)), sorted(d.glob("g?.*"))):
            check(f"{path.name}: {r.stdout.strip()}", not r.returncode, r.stderr)
    # each image of a GIF as long as it says: 4 s, half a second, and again
    reds = []
    Image.new("RGB", (60, 60), (255, 0, 0)).save(d / "a.gif", save_all=True, append_images=[Image.new("RGB", (60, 60), (0, 0, 255))], duration=[4000, 500], loop=0)
    for ms in (300, 3800, 4250, 4800, 8300, 8750):
        subprocess.run([HERE / "photo", "show", d / "a.gif", d / "a.ppm", f"0{ms}"], capture_output=True, check=True, env=ENV)
        reds.append(Image.open(d / "a.ppm").getpixel((64, 80))[0] > 200)
    check("an image of a GIF stays as long as it says", reds == [True, True, False, True, True, False], reds)


# ---------- the photos beside each other ----------
def field(i, n, large=False):
    """Where photo number i of n lies, both from 0 on, if the first one is in sight: x, y, width, height. Few of them get larger fields. The chosen
    one is 12 pixels larger each way, but its light stays where that of a row in a list is."""
    columns, rows = 1 if n < 3 else 2 if n < 7 else 3, 2 if n < 5 else 3
    x, y, w, h = i % columns * 130 // columns, 20 + i // columns * 142 // rows, 129 // columns - 1, 141 // rows - 1
    if not large: return x, y, w, h
    wide, high = min(w + 12, 118), h + 12
    return int(np.clip(x + w // 2 - wide // 2, 5, 123 - wide)), int(np.clip(y + h // 2 - high // 2, 21, 155 - high)), wide, high


def filled(im, w, h):
    """The middle of it, as large as it has to be to fill the field"""
    W, H = im.size
    tw, th = (w, -(-H * w // W)) if H * w >= W * h else (-(-W * h // H), h)
    return mean(np.asarray(im.convert("RGB"), np.float32), tw, th)[(th - h) // 2:][:h, (tw - w) // 2:][:, :w]


def beside(name, folder, chosen, signs=(), soft=()):
    """Every photo in sight against what is to be seen of it, but for what the light of the chosen one reaches. signs: these cannot be shown. soft: so
    long that the memory for it does not reach to make it sharp"""
    files = sorted(folder.iterdir())
    n, out = len(files), folder.parent / f"{folder.name}{chosen}.ppm"
    top = 3 * int(np.clip(chosen // 3 - 1, 0, max((n + 2) // 3 - 3, 0))) if n > 6 else 0  # its row is in the middle, if there are enough of them
    r = subprocess.run([HERE / "photo", "show", files[chosen], out], capture_output=True, text=True, env={**ENV, "GRID": "1", "FOLDER": str(folder), "HOLES": "1"})
    if r.returncode: return name, "", r.stdout + r.stderr
    got, wrong, noise, seen = np.asarray(Image.open(out), np.float32), [], [], np.zeros((160, 128), bool)
    cx, cy, cw, ch = field(chosen - top, n, True)
    lit = np.zeros((160, 128), bool)
    lit[max(cy - 10, 0):cy + ch + 10, max(cx - 10, 0):cx + cw + 10] = True
    for i in range(top, min(n, top + 9 if n > 6 else n)):
        x, y, w, h = field(i - top, n, i == chosen)
        box = np.zeros((160, 128), bool)
        box[y:y + h, x:x + w] = True
        seen |= box
        if i == chosen: box[y:y + 7, x:x + w] = box[y + h - 7:y + h, x:x + w] = False  # round corners
        else: box &= ~lit
        if n > 9: box[:, 126:] = False
        here = box[y:y + h, x:x + w]
        if files[i].name in signs:
            a = got[y:y + h, x:x + w][here]
            if not 0 < a.max(-1).mean() < 40 or (i == chosen and a.max() < 100): wrong.append(f"{files[i].name}: no sign, {a.max(-1).mean():.0f} on average")
            continue
        im = Image.open(files[i])
        im = im.convert("RGB").transpose(UPRIGHT[o]) if (o := im.getexif().get(0x112, 1)) > 1 else im
        e = got[y:y + h, x:x + w] - filled(im, w, h)
        a, b = db(e[here]), db(small(e)[small(here[..., None].repeat(3, 2).astype(float)).min(-1) == 1])
        if files[i].name in soft:
            if max(shift := abs(e[here].mean(0))) > 30: wrong.append(f"{files[i].name}: its colours, {shift}")
            continue
        noise.append((a, b))
        if a < (22 if min(im.size) < 30 else 23) or b < 28: wrong.append(f"{files[i].name}: {a:.1f} dB, {b:.1f}")
    ring = got[cy - 1:cy + ch + 1, [cx - 1, cx + cw]][12:-12]  # T->sel, a little lighter at the top
    if ring.min(0).max(-1).min() < 180 or ring.std(0).max() > 25: wrong.append("the chosen one has no frame")
    dark = ~seen & ~lit
    dark[:20] = dark[:, 126:] = False
    if got[dark].max(initial=0): wrong.append("something lies between the fields")
    if (len(np.unique(got[24:154, 126:][~lit[24:154, 126:]], axis=0)) < 9) != (n > 9): wrong.append("the line at the right edge")
    a, b = (min(x[k] for x in noise) for k in (0, 1)) if noise else (99, 99)
    return name, f"{a:5.1f} dB, {b:5.1f}", "; ".join(wrong)


def grid(d):
    """Any number of photos beside each other, and any kind; the ways in it, from it to a photo and back, with a look at each moment"""
    work, sizes = [], ((1600, 1200), (1200, 1600), (1000, 800), (333, 250), (640, 480), (1200, 600))
    source = []
    for i in range(12):
        source.append(d / f"{i}.jpg")
        scene(*sizes[i % 6], seed=i + 1).save(source[-1], quality=88, progressive=i % 5 == 4)
    for n in 2, 3, 4, 5, 6, 7, 8, 9, 10, 12:
        (folder := d / f"of{n:02}").mkdir()
        for i in range(n): os.link(source[i], folder / f"{i:02}.jpg")
        for chosen in (0, n - 1) if n != 9 else range(9):
            work.append((f"{n} photos, number {chosen + 1} is chosen", folder, chosen))
    (folder := d / "kinds").mkdir()
    small, ex = io.BytesIO(), Image.Exif()
    ex[0x112] = 6
    big = scene(1000, 750)
    big.resize((160, 120), Image.LANCZOS).save(small, "jpeg")
    big.save(folder / "a one inside.jpg", quality=88, exif=exif(small.getvalue()))
    big.save(folder / "b turned.jpg", quality=88, exif=ex)
    big.convert("L").save(folder / "c grey.jpg", quality=88)
    big.save(folder / "d progressive.jpg", quality=88, progressive=True)
    (folder / "e.bmp").write_bytes(bmp(scene(400, 300), 24)[0])
    scene(17, 9).save(folder / "f tiny.jpg", quality=95, subsampling=0)
    scene(3000, 40).save(folder / "g wide.jpg", quality=92)
    scene(40, 3000).save(folder / "h high.jpg", quality=92)
    scene(6000, 4000).save(folder / "i huge.jpg", quality=88)
    Image.new("RGB", (400, 300), "white").save(folder / "j white.jpg")
    (folder / "k broken.jpg").write_bytes((folder / "c grey.jpg").read_bytes()[:300])
    Image.new("CMYK", (90, 60)).save(folder / "l printed.jpg")
    (folder / "m text.bmp").write_bytes(b"This is no photo at all, whatever it is called.")
    scene(320, 240).quantize(200).save(folder / "n film.gif")
    signs = [f.name for f in sorted(folder.iterdir())[10:]]
    for chosen in range(14):
        work.append((f"every kind, number {chosen + 1} is chosen", folder, chosen, signs, ("g wide.jpg", "h high.jpg")))
    with ThreadPoolExecutor(JOBS) as pool:
        for name, says, wrong in pool.map(lambda w: beside(*w), work):
            check(f"{name:36s} {says}", says and not wrong, wrong)
        keys = ("0nn30dd30mm30pp", "0ddd100ddd100mmm", "0NNNNNNNNNNNN300PPPPPPPPPPPPP", "y300b", "0y0b0y40b0ny200b", "dyb", "dyn300nb", "dyp100b20n20y200nb", "yd400b", "ym200bb", "ymy300b200b", "yy4000bb", "dymyy600bbb", "ppyb20mmyn600b")
        where = [(d / "of12", "00.jpg"), (d / "of05", "02.jpg"), (d / "of02", "01.jpg"), (d / "of04", "03.jpg"), (folder, "h high.jpg"), (folder, "n film.gif")]
        for f, name, k, r in pool.map(lambda w: (*w, subprocess.run([HERE / "photo", "show", w[0] / w[1], d / f"{w[0].name}-{w[1]}-{w[2]}.ppm", w[2]], capture_output=True, text=True,
                                                                  env={**ENV, "GRID": "1", "FOLDER": str(w[0]), "HOLES": "1", "ERR": "0"})), [(*w, k) for w in where for k in keys]):
            check(f"ways: {f.name}, from {name}: {k}", r.returncode in (0, 2 * (f == folder)), r.stdout + r.stderr)


def too_many_codes(colours, progressive=False):
    """A JPEG with a table of 1,785 codes, where no more than 256 can be, and data that use the last one: what it stands for would lie far behind the memory"""
    def part(mark, c): return struct.pack(">BBH", 255, mark, len(c) + 2) + c
    def table(which, counts): return part(0xc4, bytes([which]) + bytes(counts) + bytes([17]) * sum(counts))
    counts, code = [0] * 9 + [255] * 7, 0
    for n in counts:
        last = code + n - 1
        code = (code + n) * 2
    right, wrong = "0" + "1" * 15 + "0", "0" + format(last, "016b")  # for a block: its average and one number
    data = wrong[1:] * 64 if progressive else (right * (colours - 1) + wrong) * 64
    data = bytes(int(data[i:i + 8].ljust(8, "1"), 2) for i in range(0, len(data), 8)).replace(b"\xff", b"\xff\0")
    out = b"\xff\xd8" + part(0xdb, b"\0" + b"\1" * 64) + part(0xc2 if progressive else 0xc0, struct.pack(">BHHB", 8, 64, 64, colours) + b"".join(bytes([i, 17, 0]) for i in range(colours)))
    for i in range(colours):
        out += table(i, [1] + [0] * 15) + table(16 | i, counts if i == colours - 1 else [0] * 14 + [1, 255])
    if progressive:
        return out + part(0xda, bytes([1, 0, 0, 0, 0, 0])) + bytes(8) + part(0xda, bytes([1, 0, 0, 1, 63, 0])) + data + b"\xff\xd9"
    return out + part(0xda, bytes([colours]) + b"".join(bytes([i, i * 17]) for i in range(colours)) + bytes([0, 63, 0])) + data + b"\xff\xd9"


def damaged(d):
    for name, how in ("one colour", (1,)), ("three colours", (3,)), ("progressive", (1, True)):
        (d / "codes.jpg").write_bytes(too_many_codes(*how))
        out = show(d / "codes.jpg")[1]
        check(f"a table that claims more codes than there can be, {name}: it is damaged", "cannot be shown: 1" in out and "ERROR" not in out, out)
    small = scene(200, 150)
    tiny = scene(60, 90)
    files = []

    def put(name, im, **how):
        im.save(d / name, **how)
        files.append(d / name)
    put("a.jpg", small, quality=80)
    put("b.jpg", small, quality=80, progressive=True)
    put("c.jpg", tiny, quality=95, subsampling=0, progressive=True)
    put("d.jpg", small, quality=80, restart_marker_blocks=4)
    ex = Image.Exif()
    ex[0x112] = 6
    put("e.jpg", tiny.convert("L"), exif=ex)
    noise = io.BytesIO()  # all numbers as large as they get
    Image.fromarray(np.random.default_rng(1).integers(0, 2, (90, 60, 3), np.uint8) * 255).save(noise, "jpeg", quality=100, subsampling=0)
    parts, rest = segments(noise.getvalue())
    (d / "f.jpg").write_bytes(join([(m, c[:1] + b"\xff" * 64 if m == 0xdb else c) for m, c in parts], rest))
    files.append(d / "f.jpg")
    # large enough for blocks of 1, 2 x 2 and 4 x 4 pixels; with a small picture inside; red, green and blue as they are
    inside = io.BytesIO()
    small.resize((160, 120)).save(inside, "jpeg", quality=60)
    put("g.jpg", scene(1300, 975), quality=20, exif=exif(inside.getvalue()))
    put("h.jpg", scene(700, 500), quality=30)
    put("i.jpg", scene(420, 300), quality=40, progressive=True)
    as_rgb = io.BytesIO()
    Image.merge("YCbCr", scene(150, 210).split()).save(as_rgb, "jpeg", quality=70, subsampling=0)
    parts, rest = segments(as_rgb.getvalue())
    (d / "j.jpg").write_bytes(join([(0xee, b"Adobe\0\x64\0\0\0\0\0")] + [p for p in parts if p[0] != 0xe0], rest))
    files.append(d / "j.jpg")
    put("a.gif", small.quantize(128))
    frames = [tiny.rotate(i * 25).quantize(32) for i in range(3)]
    put("b.gif", frames[0], save_all=True, append_images=frames[1:], duration=60, loop=0, disposal=2)
    put("c.gif", frames[0], save_all=True, append_images=frames[1:], duration=[60, 900, 60], loop=0, transparency=3, disposal=1)  # with holes
    put("d.gif", Image.new("P", (300, 300), 3))  # its codes stand for hundreds of pixels
    runs = bytes([9, 1, 0, 2, 20, 3, 30, 2, 0, 3, 5, 6, 7, 0, 0, 2, 255, 1, 3, 9, 0, 0]) * 9 + b"\0\1"  # with jumps
    (d / "5.bmp").write_bytes(bmp(tiny, 8, rle=True)[0][:14 + 40 + 1024] + runs)
    files.append(d / "5.bmp")
    was, now = ([HERE / "photo", "show", d / "b.gif", d / f"silent{i}.ppm", keys] for i, keys in enumerate(("0900e3000", "0900e3000ex3000")))
    said = [subprocess.run(w, capture_output=True, text=True, env={**ENV, "PLACES": "1"}) for w in (was, now)]
    check("a GIF that could not be read, then a card goes: what is said about it stays", all("cannot be shown: 5" in r.stdout and "FAILED" not in r.stdout for r in said)
          and Path(was[3]).read_bytes() == Path(now[3]).read_bytes(), "".join(r.stdout + r.stderr for r in said))
    for i, how in enumerate(({"bits": 24}, {"bits": 8, "rle": True}, {"bits": 4, "rle": True}, {"bits": 16, "masks": (0xf800, 0x7e0, 0x1f), "top_down": True}, {"bits": 1})):
        (d / f"{i}.bmp").write_bytes(bmp(tiny, **how)[0])
        files.append(d / f"{i}.bmp")
    # what chance does not find: a word about it, or a picture, and never long without an answer
    jpg, long = files[0].read_bytes(), bytes(3 << 20)
    parts, rest = segments(jpg)
    grey = io.BytesIO()
    small.convert("L").save(grey, "jpeg", quality=95)
    codes, data = segments(grey.getvalue())
    codes = [(m, c if m != 0xc4 or c[0] < 16 else c[:1] + bytes([0] * 8 + [250] * 8) + bytes(2000)) for m, c in codes]
    dots = bytearray(bmp(tiny, 8)[0])
    many = b"Exif\0\0II" + struct.pack("<HIH", 42, 8, 65535)
    for name, data in {"EXIF.jpg with 65535 entries": join([(0xe1, many + bytes(50))] * 20 + parts, rest) + long, "codes.jpg, 2000 of them": join(codes, data),
                       **{f"dots.bmp of {n} bits": bytes(dots[:28] + struct.pack("<H", n) + dots[30:]) + long for n in (0, 3, 5, 6, 7, 9, 33, 65535)}}.items():
        path = d / name.split()[0].rstrip(",")
        path.write_bytes(data)
        out = show(path)[1]
        ms = [int(line.split("answers after ")[1].split()[0]) for line in out.splitlines() if "answers after" in line]
        check(f"{name}: answers after {ms} ms at most", ms and ms[0] < 100 and "runtime error" not in out and "Sanitizer" not in out and (path.suffix == ".jpg" or "cannot be shown" in out), out)
    rounds, seed, parts = int(os.environ.get("ROUNDS", 600)), int(os.environ.get("SEED", 1)) * 10 ** 6, 8  # the same photos on every computer

    def some(i):
        r = subprocess.run([HERE / "photo", "fuzz", str(rounds // parts), str(seed + i * 10000), *files], capture_output=True, text=True, env={**ENV, **({"HOLES": "1"} if i % 2 else {})}, errors="replace")
        return r.returncode, r.stdout + r.stderr
    with ThreadPoolExecutor(JOBS) as pool:
        for i, (code, out) in enumerate(pool.map(some, range(parts))):
            check(f"from {seed + i * 10000}: {out.strip().splitlines()[-1]}", not code and "FAILED" not in out and "runtime error" not in out, out)


def speed(d):
    """What it costs the player's processor: instructions of an emulated one, 48 million a second (see os/host/photo_speed.c)"""
    qemu = shutil.which(os.environ.get("QEMU", "qemu-system-arm"))
    if not qemu or not shutil.which("arm-none-eabi-gcc"):
        return print("without qemu-system-arm and arm-none-eabi-gcc the speed is not measured")
    im = scene(1000, 800)
    im.save(d / "web.jpg", quality=80)
    im.save(d / "progressive.jpg", quality=80, progressive=True)
    im.resize((4000, 3200), Image.BICUBIC).save(d / "phone.jpg", quality=92)
    for name, most in ("web", 1.8), ("progressive", 3.2), ("phone", 9):
        r = subprocess.run(["make", "-s", "-C", HERE.parent / "os", "photo-speed", f"QEMU={qemu}", f"FILE={d / name}.jpg"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        s = {line[11:].strip(): int(line[:11]) / 48e6 for line in r.stdout.splitlines() if line[:11].strip().isdigit()}
        whole, turned, step, key = (s.get(k, 99) for k in ("instructions until the photo is complete", "turned", "the longest step", "the longest key"))
        after = [int(line[:11]) / 48e6 for line in r.stdout.splitlines() if line.endswith("until something of that is on the display")][:1] or [99]  # the first key is Next
        size = (d / f"{name}.jpg").stat().st_size >> 10
        check(f"speed: {name}, {size} KB: complete after {whole:.1f} s, turned after {turned:.1f} s; the next one is there after {after[0] * 1000:.0f} ms, "
              f"no key takes longer than {key * 1000:.0f} ms, no step longer than {step * 1000:.0f} ms", not r.returncode and whole < most and turned < 2.2 * most and after[0] < .1 and max(step, key) < .16, r.stdout)


# ---------- the program in the simulator ----------
MORE = "next,next,next,play,wait:400,expect:screen=11,"  # from Home
PHOTOS = "next,wait:120," * ENTRY["photos"] + "play,wait:900,"  # and on to the photos, or to their folders, if there are any
START = "wait:3500," + MORE + PHOTOS
LOOSE = "expect:screen=1,next,wait:200,play,wait:900,"  # the photos beside a folder are the second tile
CLOSER, TURN, SLIDES, EACH, ORDER, DELETE = ("wait:900,m,wait:300," + "down,wait:120," * i for i in range(6))  # the options, from a photo
COLORS = [(230, 30, 30), (30, 200, 40), (40, 60, 240), (240, 220, 40), (220, 50, 220), (40, 220, 220), (250, 250, 250), (250, 140, 20)]


def sim(*a, **env): return subprocess.run(["nice", HERE / "sim", *a], capture_output=True, text=True, errors="replace", env={**ENV, **{k: str(v) for k, v in env.items() if v is not None}})


def storage(d, name, files, mb=128):
    """The same files on a card and, with .own behind its name, in a player's own storage. files: [(where from, path there)]"""
    card, own, tree = d / name, d / f"{name}.own", d / f"{name}.tree"
    for img, how in (card, ["mkfs.exfat"]), (own, ["mkfs.fat", "-S", "1024", "-F", "32"]):  # each as it comes from its maker
        with open(img, "wb") as f:
            f.truncate(mb << 20)
        subprocess.run([*how, img], check=True, capture_output=True)
    a = [str(x) for f in files for x in f]
    for i in range(0, len(a), 400):
        assert not sim(card, "put", *a[i:i + 400]).returncode
    long = [(source, to) for source, to in files if len(Path(to).name.encode()) > 255]  # more than this computer takes
    for source, to in files:
        if (source, to) not in long:
            (tree / to[1:]).parent.mkdir(parents=True, exist_ok=True)
            os.link(source, tree / to[1:])
    fat.copy(tree, own)
    for source, to in long:
        subprocess.run(["mcopy", "-i", own, source, f"::{to}"], check=True, env=ENV)
    return card


class Run:
    """The simulator with a storage of its own; again: once more with the same one. shots: what the display showed at each `shot`.
    own: no card, all of it is in the player, which can only read that (BUILTIN_WRITE=0: write it, too)"""

    def __init__(self, img, steps, again="", own=False, **env):
        with tempfile.TemporaryDirectory() as t:
            copy = f"{t}/img"
            subprocess.run(["cp", "--reflink=auto", "--sparse=always", f"{img}{'.own' * own}", copy], check=True)
            card, env = ("none", {"BUILTIN": copy, "KEPT": f"{t}/kept", **env}) if own else (copy, env)
            steps, n = [s for s in steps.split(",") if s], 0
            for i, s in enumerate(steps):
                if s == "shot":
                    steps[i], n = f"shot:{t}/{n:03}.ppm", n + 1
            r = sim(card, ",".join(steps), **env)
            self.out, self.ok = r.stdout + r.stderr, r.returncode == 0
            if self.ok and again:
                r = sim(card, again.rstrip(","), **env)
                self.out, self.ok = self.out + r.stdout + r.stderr, r.returncode == 0
            self.shots = [np.asarray(Image.open(p), np.float32) for p in sorted(Path(t).glob("*.ppm"))]
            self.files = subprocess.run(["mdir", "-b", "-/", "-i", copy, "::"], capture_output=True, text=True, env=ENV).stdout if own else sim(card, "ls").stdout


def color(shot):
    """Which of COLORS is in the middle of the display; -1 = none"""
    e = [abs(np.array(c) - shot[80, 64]).sum() for c in COLORS]
    return int(np.argmin(e)) if min(e) < 40 else -1


def seen_in(shot, n, chosen):
    """The same for each photo of a grid of n whose first row is in sight, but for what the light of the chosen one reaches"""
    cx, cy, cw, ch = field(chosen, n, True)
    dark, out = np.ones((160, 128), bool), []
    dark[max(cy - 10, 0):cy + ch + 10, max(cx - 10, 0):cx + cw + 10] = False
    for i in range(min(n, 9)):
        x, y, w, h = field(i, n, i == chosen)
        a = shot[y + 8:y + h - 8, x + 4:x + w - 4]
        a = np.median(a[dark[y + 8:y + h - 8, x + 4:x + w - 4]] if i != chosen else a.reshape(-1, 3), 0)
        e = [abs(np.array(c) - a).sum() for c in COLORS]
        out.append(int(np.argmin(e)) if min(e) < 40 else -1)
    return out


def runs(shot): return shot[149, 88].max() < 128  # the slideshow: the sign of the button is a pause then, dark in its middle, and not the arrow
def order(r): return [c for c, _ in groupby(c for c in map(color, r.shots) if c >= 0)]
def equal(*shots): return all(np.array_equal(shots[0], s) for s in shots)


def contrast(a, b):
    """How well one colour is told from the other, 1 to 21, as the rules for web pages count it"""
    a, b = sorted(sum(w * (v / 255 / 12.92 if v < 11 else ((v / 255 + .055) / 1.055) ** 2.4) for w, v in zip((.2126, .7152, .0722), c)) for c in (a, b))
    return (b + .05) / (a + .05)


def legible(rows):
    """That of the text in these rows, against the colour that most of them has"""
    colors, n = np.unique(rows.reshape(-1, 3), axis=0, return_counts=True)
    return max(contrast(colors[n.argmax()], c) for c in colors)


def program(d):
    def save(name, im, **how):
        im.save(d / name, **how)
        return d / name

    def write(name, data):
        (d / name).write_bytes(data)
        return d / name

    def sound(name, *how):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", *how, d / name], check=True)
        return d / name
    plain = [save(f"{i + 1} photo.jpg", Image.new("RGB", (96, 72), c), quality=90) for i, c in enumerate(COLORS)]
    view, large = save("view.jpg", scene(1000, 750), quality=88), save("large.jpg", scene(3000, 2250), quality=88)
    grown, still = save("grown.jpg", scene(1000, 750), quality=88, progressive=True), save("still.gif", scene(320, 240).quantize(200))
    frames = [Image.new("RGB", (90, 60), c).quantize(4) for c in COLORS[:4]]
    moving = save("moving.gif", frames[0], save_all=True, append_images=frames[1:], duration=400, loop=0)
    drawn, little = write("drawn.bmp", bmp(scene(400, 300), 24)[0]), save("small.jpg", scene(120, 90))
    broken, text = write("broken.jpg", view.read_bytes()[:300]), write("text.bmp", b"This is no photo at all, whatever it is called.")
    printed = save("print.jpg", Image.new("CMYK", (90, 60)))
    song = sound("1.mp3", "anoisesrc=seed=1:d=150:a=0.4:r=48000", "-ac", "2", "-b:a", "320k")
    fine = sound("1.flac", "anoisesrc=seed=1:d=60:a=0.004:r=96000:c=white", "-ac", "2", "-sample_fmt", "s32", "-bits_per_raw_sample", "24")
    dated = []
    for i, (how, day) in enumerate((("taken", "2024:06:24 10:11:12"), ("changed", "2026:01:02 10:11:12"), ("nonsense", "2026:13:45 10:11:12"), ("empty", "    :  :     :  :  "), ("none", ""))):
        ex = Image.Exif()
        if how == "taken": ex.get_ifd(0x8769)[0x9003] = day
        elif day: ex[0x132] = day
        dated.append((save(f"dated{i}.jpg", Image.new("RGB", (96, 72), COLORS[i]), exif=ex), f"/Photos/{how} IMG_{i}.jpg"))
    long = "Très long nom d'une photo d'été 日本語 " * 9  # and with 255 bytes, which is the most
    longest = "9 " + long.encode()[:249].decode(errors="ignore")
    longest += "x" * (251 - len(longest.encode())) + ".jpg"
    few = storage(d, "few", [(p, f"/Photos/{p.name}") for p in plain])
    mixed = storage(d, "mixed", [(view, "/Photos/1 view.jpg"), (grown, "/Photos/2 grown.jpg"), (drawn, "/Photos/3 drawn.bmp"), (still, "/Photos/4 still.gif"),
                                  (moving, "/Photos/5 moving.gif"), (broken, "/Photos/6 broken.jpg"), (printed, "/Photos/7 print.jpg"), (text, "/Photos/8 text.bmp"),
                                  (plain[0], f"/Photos/{longest}"), (large, "/Photos/Large/1.jpg"), (large, "/Photos/Large/2.jpg"),
                                  (song, "/Music/A/1.mp3"), (song, "/Music/A/2.mp3"), (fine, "/Music/B/1.flac"), (fine, "/Music/B/2.flac")])
    tiny = storage(d, "tiny", [(p, f"/Photos/{p.name}") for p in (*plain[:3], little, moving, broken)] + [(song, "/Music/A/1.mp3")])
    many = storage(d, "many", [(plain[i % 8], f"/Photos/All of them/{i:04} {long[:60]}.jpg") for i in range(3000)], 256)
    one = storage(d, "one", [(plain[0], "/Photos/1.jpg")])
    white = storage(d, "white", [(save("white.jpg", Image.new("RGB", (400, 500), "white")), "/Photos/1.jpg"), (view, "/Photos/2.jpg"), (still, "/Photos/3.gif")])
    days = storage(d, "days", dated)
    none = storage(d, "none", [(song, "/Music/A/1.mp3")])
    ten = storage(d, "ten", [(plain[i % 8], f"/DCIM/100CAM/IMG_{i + 1:02}.JPG") for i in range(10)])
    far = storage(d, "far", [(plain[0], f"/Photos/In here/{'long ' * 49}end/1.jpg")])
    ways_in = storage(d, "ways_in", [(plain[0], "/Photos/Garden/one.jpg")] + [(plain[i], f"/Photos/Trip/Day 1/{i}.jpg") for i in (1, 2)] + [(plain[i], f"/Photos/{i}.jpg") for i in (3, 4, 5)])
    checks = []

    def test(name, steps, judge=lambda r: True, img=mixed, both=False, **env):
        """both: also without a card, with the files in the player itself"""
        checks.append((name, img, START + LOOSE * (img == mixed) + steps, judge, env))
        if both:
            checks.append((f"{name}, without a card", *checks[-1][1:4], {**env, "own": True}))

    test("names, numbers, around the ends", "play,wait:900,expect:screen=12,expect:text=1 view$,expect:text=1 of 9$,next,wait:300,next,wait:300,next,wait:900,expect:text=4 still$,"
         "expect:text=4 of 9$,prev,wait:900,expect:text=3 of 9$,prev,wait:300,prev,wait:300,prev,wait:900,expect:text=9 of 9$,next,wait:900,expect:text=1 of 9$,back,wait:500,expect:screen=12,"
         "expect:text=1 view$,expect:notext=1 of 9$,back,wait:500,expect:screen=1,expect:sel=1", both=True)
    test("what is wrong with a file", "play,wait:500," + "next,wait:300," * 5 + "wait:900,expect:text=Damaged photo$,next,wait:900,expect:text=Made for printing$,next,wait:900,"
         "expect:text=Rare kind of file$,down,wait:300,play,wait:300,back,wait:300,m,wait:300,play,wait:500,expect:text=Rare kind of file$,back,wait:500,expect:screen=12,expect:text=Rare kind of file$,back,wait:500,expect:screen=1")
    # beside each other
    test("no photos", "expect:screen=1,expect:nent=0,expect:text=No photos yet$,back,wait:500,expect:screen=11", img=none, both=True)
    test("a single one is there at once", "wait:900,expect:screen=12,expect:text=1 of 1$,shot,back,wait:500,expect:screen=11", lambda r: color(r.shots[0]) == 0, one, both=True)
    test("the buttons go through them, and around", "wait:2000,expect:screen=12,expect:text=1 photo$,shot,next,wait:600,expect:text=2 photo$,down,wait:600,expect:text=5 photo$,prev,prev,wait:900,expect:text=3 photo$,down,down,wait:600,"
         "expect:text=8 photo$,down,wait:600,expect:text=2 photo$,m,wait:600,expect:text=8 photo$,next,wait:600,expect:text=1 photo$,prev,wait:2000,expect:text=8 photo$,shot,back,wait:600,expect:screen=11",
         lambda r: seen_in(r.shots[0], 8, 0) == seen_in(r.shots[1], 8, 7) == list(range(8)), few, both=True)
    hold = "ladder:{},wait:1200,expect:text=IMG_{}$,ladder:837,wait:900,shot,"  # it goes around, as in a list: which one it gets to depends on some ms
    test("from a folder of a camera, and buttons that are held", "wait:3000,expect:screen=12,expect:text=IMG_01$,shot," + hold.format(40, "05") + hold.format(400, "10") + hold.format(290, "10")
         + "back,wait:600,expect:screen=11", lambda r: all(any(seen_in(s, 10, c) in ([0, 1, 2, 3, 4, 5, 6, 7, 0], [3, 4, 5, 6, 7, 0, 1, -1, -1]) for c in range(9)) for s in r.shots),
         ten, both=True)
    test("back from a photo: all are there with the button", "wait:3000,play,wait:900,next,wait:2500,back,wait:90,shot,expect:text=2 photo$,wait:3000,shot,play,wait:40,shot,wait:2500,shot,back,wait:90,shot",
         lambda r: seen_in(r.shots[0], 8, 1) == seen_in(r.shots[1], 8, 1) == seen_in(r.shots[4], 8, 1) == list(range(8)) and color(r.shots[2]) == color(r.shots[3]) == 1, few, both=True)
    test("folders: where there is nothing to choose no button is needed", "expect:screen=1,expect:nent=3,play,wait:1200,expect:screen=12,expect:text=1 of 1$,back,wait:900,expect:screen=1,expect:sel=0,next,wait:200,play,wait:1500,expect:screen=12,"
         "expect:text=1$,back,wait:900,expect:screen=1,expect:sel=1,next,wait:200,play,wait:1500,expect:screen=12,expect:text=3$,shot,back,wait:900,expect:screen=1,expect:sel=2,back,wait:500,expect:screen=11",
         lambda r: seen_in(r.shots[0], 3, 0) == [3, 4, 5], ways_in, both=True)
    test("a single folder with too long a path", "expect:screen=1,expect:nent=1,expect:text=Name too long$,wait:3000,play,wait:300,expect:text=Name too long$,wait:3000,expect:screen=1,expect:nent=1,expect:sel=0,back,wait:900,expect:screen=11", img=far)
    test("its day, or its name if that is not known", "wait:2000,expect:text=2 Jan 2026$,next,wait:600,expect:text=empty IMG_3$,next,wait:600,expect:text=none IMG_4$,next,wait:600,expect:text=nonsense IMG_2$,next,wait:600,expect:text=24 Jun 2024$,"
         "expect:notext=taken IMG_0$,forget,play,wait:900,expect:text=24 Jun 2024$,expect:text=5 of 5$,m,wait:400,expect:text=taken IMG_0$,back,wait:400,next,wait:900,expect:text=2 Jan 2026$", img=days, both=True)
    test("why some of them cannot be shown", "wait:4000," + "next,wait:500," * 3 + "expect:text=4 still$,next,wait:300,next,wait:900,expect:text=Damaged photo$,next,wait:900,expect:text=Made for printing$,next,wait:900,expect:text=Rare kind of file$")
    test("beside each other: covered and seen again", "wait:6000,shot,power,wait:900,back,wait:2500,shot,volup,wait:900,shot,wait:4000,shot,wait:200000,expect:dark,volup,wait:5000,expect:light,shot",
         lambda r: equal(*(r.shots[k] for k in (0, 1, 3, 4))) and equal(r.shots[0][19:], r.shots[2][19:]) and r.shots[0].sum() > 1e6)
    # whatever covers a photo for a while: then it is there again, exactly as before
    for i, kind in enumerate(("JPEG", "progressive JPEG", "BMP", "GIF")):
        test(f"covered and seen again: {kind}", "play,wait:300," + "next,wait:300," * i + "wait:4500,shot,power,wait:900,back,wait:2500,shot,volup,wait:900,shot,wait:4000,shot,wait:200000,expect:dark,"
             "volup,wait:5000,expect:light,shot,m,wait:500,shot,back,wait:4500,shot",
             lambda r: equal(*(r.shots[k] for k in (0, 1, 3, 4, 6))) and equal(r.shots[0][19:], r.shots[2][19:]) and not equal(r.shots[0], r.shots[5]) and r.shots[0].sum() > 1e6)
    test("damaged ones beside it, both ways", "play,wait:6000," + "next,wait:6000," * 9 + "prev,wait:6000," * 9 + "next,wait:6000,prev,wait:6000," * 3 + "next,wait:6000," * 3 + "prev,next,next,prev,wait:6000," * 3 + "expect:screen=12")
    test("covered while it is made", "play,wait:5000,shot," + "".join(f"next,wait:{t},power,wait:300,back,wait:{t},volup,wait:900,prev,wait:{t},m,wait:200,back,wait:7000,shot," for t in (90, 170, 330)),
         lambda r: equal(*r.shots))
    test("a moving GIF moves, also below the volume", "play,wait:300," + "next,wait:300," * 4 + "wait:3000," + "shot,wait:340," * 5 + "volup," + "wait:340,shot," * 5,
         lambda r: len({color(s) for s in r.shots[:5]} - {-1}) == 4 and len({color(s) for s in r.shots[5:]} - {-1}) == 4)
    # turned and enlarged
    test("turned four times: as before", "play,wait:4500,shot," + "down,wait:3000,shot," * 4,
         lambda r: db(r.shots[0] - r.shots[4]) > 35 and all(db(r.shots[0] - r.shots[i]) < 20 for i in (1, 2, 3)))
    test("enlarged, moved about, and whole again", "play,wait:4500,shot,m,wait:300,play,wait:1500,expect:text=2x$,wait:3000,shot,play,wait:900,expect:text=4x$,play,wait:900,play,wait:900,play,wait:4000,shot,"
         "prev,wait:200,m,wait:200,prev,wait:200,ladder:290,wait:1200,ladder:837,wait:4000,shot,back,wait:4500,shot,back,wait:600,expect:screen=12",
         lambda r: equal(r.shots[0], r.shots[4]) and not equal(r.shots[2], r.shots[3]) and min((s > 8).any(-1).mean() for s in r.shots[1:4]) > .9)
    # options and the slideshow
    test("each option does what it says", f"play,wait:4500,shot,{TURN}play,wait:4500,shot,{TURN}play,wait:300,down,wait:300,down,wait:4500,shot,down,wait:4500,shot,{SLIDES}play,wait:900,"
         f"shot,back,wait:500,shot,{CLOSER}play,wait:900,expect:text=2x$", lambda r: db(r.shots[0] - r.shots[2]) > 35 and db(r.shots[1] - r.shots[3]) > 35
         and db(r.shots[0] - r.shots[1]) < 20 and runs(r.shots[4]) and not runs(r.shots[5]))
    test("options are remembered", f"play,{EACH}play,wait:300,expect:text=10 s$,down,wait:200,prev,wait:300,expect:text=Shuffle$,back,wait:400,back,wait:900,back,wait:900", both=True,
         again=START + LOOSE + "play,wait:900,m,wait:500,expect:text=10 s$,expect:text=Shuffle$")
    fast, film = f"play,{EACH}prev,wait:300,expect:text=3 s$,", "wait:300," + "shot,wait:440," * 80
    test("slideshow: one after the other, and again", fast + "back,wait:300,play," + film + "expect:light", lambda r: order(r)[:10] == [0, 1, 2, 3, 4, 5, 6, 7, 0, 1], few)
    test("slideshow: once", fast + "down,wait:120,play,wait:300,expect:text=Once$,back,wait:300,play," + film + "expect:text=8 of 8$,back,wait:500,expect:notext=8 of 8$,back,wait:500,expect:screen=11", lambda r: order(r) == list(range(8)), few)  # Back would only end it if it still ran
    test("slideshow: shuffled, each of them once", fast + "down,wait:120,prev,wait:300,expect:text=Shuffle$,back,wait:300,play," + film,
         lambda r: sorted(order(r)[:8]) == list(range(8)) and order(r)[:8] != list(range(8)), few, both=True)
    test("slideshow: with locked buttons", fast + "back,wait:300,play,wait:900,power,wait:500,down,wait:200,play,wait:500,next,wait:200," + film, lambda r: len(order(r)) >= 8, few)
    test("slideshow: the light stays on, no longer after it", "play,wait:900,play,wait:400000,expect:light,back,wait:400000,expect:dark", img=few)
    test("slideshow: a single photo stays", "wait:900,play,wait:400000,expect:light,shot,back,wait:900,shot", lambda r: color(r.shots[0]) == 0 and not runs(r.shots[1]), one)
    test("slideshow: skips what it cannot show", fast + "back,wait:200,play,wait:90000,expect:screen=12,expect:notext=Damaged photo$,expect:notext=Rare kind of file$")
    # deleting
    test("deleted: the next one is there", f"play,wait:900,next,{DELETE}play,wait:500,expect:text=Delete it$,down,wait:200,play,wait:900,expect:text=3 photo$,expect:text=2 of 7$,wait:900,shot,back,wait:3000,"
         "expect:screen=12,expect:text=3 photo$,shot", lambda r: color(r.shots[0]) == 2 and seen_in(r.shots[1], 7, 1) == [0, *range(2, 8)] and "2 photo" not in r.files and r.files.count(" photo.jpg") == 7, few, both=True, BUILTIN_WRITE=0)
    test("not deleted after all", f"play,{DELETE}play,wait:500,play,wait:300,back,wait:300,m,wait:300,back,wait:900,expect:text=1 of 8$,back,wait:900,expect:text=1 photo$", lambda r: r.files.count(" photo.jpg") == 8, few, both=True, BUILTIN_WRITE=0)
    test("the last one deleted", f"{DELETE}play,wait:500,down,wait:200,play,wait:900,expect:screen=1,expect:nent=0", lambda r: ".jpg" not in r.files, one, both=True, BUILTIN_WRITE=0)
    test("a storage that cannot be written: nothing to delete", f"play,{EACH}expect:notext=Delete$,down,wait:200,down,wait:200,play,wait:4500,expect:text=2x$", lambda r: r.files.count(" photo.jpg") == 8, few, own=True)
    test("..or one that fails right then", f"play,{DELETE}play,wait:500,down,wait:200,play,wait:500,expect:text=Can't delete it$,wait:3000,expect:screen=12",
         lambda r: "RESTART" in r.out and r.files.count(" photo.jpg") == 8, few, own=True, BUILTIN_WRITE=1)  # that repairs the storage
    # trouble with a card
    test("card pulled out", "play,wait:2000,cardout,wait:2500,expect:text=Card removed$,expect:screen=1,cardin,wait:4000,expect:light")
    test("card pulled out while it reads", "play,wait:260,cardout,wait:2500,expect:screen=1,cardin,wait:4000,play,wait:3000,expect:light")
    test("card pulled out during the slideshow", "play,wait:900,play,wait:30000,cardout,wait:2500,expect:screen=1,expect:light", img=few)
    for t in (0, 30, 80, 200, 500, 900, 1700, 4000):
        test(f"beside each other: card pulled out after {t} ms", f"back,wait:900,expect:screen=1,play,wait:{t},cardout,wait:2500,expect:text=Card removed$,expect:screen=1,cardin,wait:4000,expect:light,play,wait:900")
        test(f"beside each other: card pulled out {t} ms after a button", f"wait:2500,next,down,wait:{t},cardout,wait:2500,expect:text=Card removed$,expect:screen=1,cardin,wait:4000,expect:light")
    test("the program cannot be read", "expect:screen=1", NOPROGRAM=1)
    test("the program cannot be read, and there is no other folder", "expect:screen=11,expect:light", img=few, NOPROGRAM=1)
    tour = "play,wait:9000,shot,next,wait:9000,shot,next,wait:9000,shot,next,wait:9000,shot"
    right = Run(mixed, START + LOOSE + tour)
    check("the photos without trouble", right.ok and min(s.sum() for s in right.shots) > 1e6, right.out)
    for n in 25, 60, 200:  # the message is T->text on the theme's background: hardly anything is lit
        test(f"one read in {n} fails: right, or a word about it", f"err:{n},{tour},err:0,wait:900",
             lambda r: all(equal(a, b) or db(a - b) > 30 or .01 < (a.max(-1) > 128).mean() < .1 for a, b in zip(r.shots, right.shots)))
    # music meanwhile, with everything that takes long
    much = MORE + PHOTOS + LOOSE + "wait:3000,next,wait:300,down,wait:300,down,wait:300,m,wait:900,m,wait:900,prev,wait:900,expect:text=1 view$,play,wait:3000,next,wait:3000,next,wait:2500,down,wait:2000,next,wait:2000,next,wait:2500,m,wait:400," \
        "play,wait:900,play,wait:2000,next,wait:900,back,wait:900,play,wait:9000,back,wait:300,back,wait:5000,expect:screen=12,back,wait:900,expect:screen=1,prev,wait:300,expect:sel=0,play,wait:4000,play,wait:9000,down,wait:5000,play,wait:12000," \
        "expect:screen=12,"
    for name, album, env in ("MP3", 0, {}), ("FLAC, 96 kHz, 24 bits", 1, {}), ("MP3, slow display", 0, {"DRAW": 14000}), ("MP3, slow card", 0, {"SECTOR": 4000}), ("FLAC, slow card", 1, {"SECTOR": 3000}):
        checks.append((f"no gap in the sound: {name}", mixed, "wait:3500,play,wait:500," + "down,wait:200," * album + "play,wait:500,play,wait:2500,back,wait:500,back,wait:500,back,wait:500,expect:screen=0," + much
                       + "gaps:0,expect:speaker", lambda r: True, env))
    # headphones that are lost and come back, the radio, an alarm, another card: the photo is there again, exactly as before
    song = "play,wait:500,play,wait:500,play,wait:2500,back,wait:500,back,wait:500,back,wait:500,expect:screen=0,"
    checks.append(("headphones lost and back", mixed, "wait:3500,next,play,wait:4500,expect:bt=5,back,wait:200,prev," + song + "expect:headphones," + MORE + PHOTOS + LOOSE
                   + "play,wait:4500,shot,btdrop,wait:900,expect:quiet,shot,wait:5000,volup,expect:headphones,wait:3000,shot,next,wait:150,btdrop,wait:6000,volup,expect:headphones,prev,wait:5000,shot,expect:screen=12,gaps:0",
                   lambda r: equal(r.shots[0], *r.shots[2:]) and not equal(*r.shots[:2]), {"BTPAIRED": 1}))
    checks.append(("the radio plays on", mixed, "wait:3500,ladder:700," + "next,wait:120," * 4 + "expect:sel=4,play,wait:9000,expect:air=3,back,wait:400,next,wait:200,play,wait:400,expect:screen=11," + PHOTOS + LOOSE
                   + "wait:3000,down,wait:300,m,wait:900,play,wait:3000,next,wait:300,next,wait:3000,down,wait:3000,m,wait:300,play,wait:4000,back,wait:300,play,wait:9000,back,wait:300,back,wait:900,expect:screen=12,back,wait:900,expect:screen=1,expect:air=3,expect:wired,gaps:0", lambda r: True, {}))
    ring = "clock:2026-12-29 06:59:58 07:00 6,wait:4000,expect:rings=1,wait:2000,ladder:560,wait:2600,ladder:837,wait:9000,expect:rings=0,expect:screen=12,"
    test("an alarm rings", f"play,wait:4500,shot,{ring}shot,next,wait:5000,shot,prev,wait:3000,next,wait:120,{ring}shot", lambda r: equal(*r.shots[:2]) and db(r.shots[2] - r.shots[3]) > 35)  # the second time there was a small one to begin with
    test("an alarm rings while they are beside each other", f"wait:6000,down,wait:4000,shot,{ring}shot,back,wait:900,expect:screen=1", lambda r: equal(*r.shots))
    test("another card", f"play,wait:900,next,wait:120,card:{few},wait:4000,expect:light,shot")
    # a theme's colours and the width of all texts; then any keys: what is on the display is always up to date
    for t in range(9):
        there = "wait:3500," + "next," * 5 + "play,wait:500,expect:screen=6," + "down,wait:120," * ROW["style"] + "play,wait:500,expect:screen=5," + "m,wait:120," + "down,wait:120," * t \
            + "play,wait:900,back,wait:500,back,wait:500,back,wait:500,expect:screen=0,prev,wait:200,prev,wait:200,play,wait:400," + PHOTOS
        checks.append((f"theme {t + 1}", mixed, there + LOOSE + f"play,{DELETE}play,wait:900,back,wait:300,back,wait:300," + "next,wait:500," * 5 + "wait:900,expect:text=Damaged photo$", lambda r: True, {}))
        # A white photo below name, number and hints: they can be read, it gets darker only towards them and without an edge, and comes back whole.
        # The next one is there with the key, soft, but already right. What lies over a GIF leaves it alone.
        checks.append((f"over a white photo, theme {t + 1}", white, there + "play,wait:4500,shot,m,wait:300,back,wait:400,expect:text=1 of 3$,shot,wait:4000,shot,next,wait:40,expect:text=2 of 3$,shot,wait:4000,shot,next,wait:900,"
                       + "expect:text=3 of 3$,shot,wait:4000,shot", lambda r: legible(r.shots[1][3:20]) > 7 and legible(r.shots[1][142:]) > 4.5
                       and abs(np.diff(r.shots[1][17:143].mean((1, 2)))).max() < 30 and equal(r.shots[0], r.shots[2]) and equal(r.shots[0][34:126], r.shots[1][34:126])
                       and db(small((r.shots[3] - r.shots[4])[34:126])) > 24 and equal(r.shots[5][32:128], r.shots[6][32:128]) and not equal(r.shots[5], r.shots[6]), {}))
    for seed in range(8):
        test(f"any keys {seed + 1}", "play," * (seed % 4 > 1) + "rand:700,wait:3000", img=tiny, SEED=seed + int(os.environ.get("SEED", 1)), REDRAW=1, KEYS="1,2,3,3,4,4,6,6,6,6,5,7,8,10", **({"CARD": 0} if seed % 2 else {}), own=seed > 5,
             BUILTIN_WRITE=0 if seed == 7 else None)
    test("3000 photos", "play,wait:4000,next,wait:3000,expect:text=2/3000$,prev,wait:3000,prev,wait:3000,expect:text=3000/3000$,play,wait:30000,expect:screen=12", img=many, both=True)
    test("3000 photos beside each other", "wait:3000,m,wait:600,play,wait:900,expect:text=2998/3000$,back,wait:900,next,wait:200,next,wait:200,next,wait:900,play,wait:900,expect:text=1/3000$,back,wait:900,ladder:400,wait:6000,ladder:837,wait:9000,shot,"
         "back,wait:900,expect:screen=11", lambda r: (r.shots[0][24:154, :120].max(-1) > 100).mean() > .7, img=many, both=True)

    def judged(c):
        name, img, steps, judge, env = c
        t = time.time()
        r = Run(img, steps, **env)
        if "TIMES" in os.environ: name += f" ({time.time() - t:.1f} s)"
        return name, r.ok and bool(judge(r)), r.out
    checks = [c for c in checks if any(o in c[0] for o in os.environ.get("ONLY", "").split("|"))]
    if keep := os.environ.get("KEEP"):  # by hand: the storages and the steps, and nothing is run
        for img in few, mixed, tiny, many, one, ten, days, ways_in, white:
            subprocess.run(["cp", "--sparse=always", img, f"{img}.own", keep], check=True)
        return print(*(f"{c[0]}: {c[2]}" for c in checks), sep="\n")
    with ThreadPoolExecutor(JOBS) as pool:
        for name, ok, out in pool.map(judged, checks):
            check(name, ok, out)


if __name__ == "__main__":
    what = sys.argv[1:] or ["pictures", "ways", "grid", "damaged", "speed", "program"]
    with tempfile.TemporaryDirectory() as t:
        for part in what:
            (Path(t) / part).mkdir()
            globals()[part](Path(t) / part)
    sys.exit(bad)
