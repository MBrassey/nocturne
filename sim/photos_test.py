#!/usr/bin/env python3
"""The program Photos: every kind of picture against the exact mean of its pixels, damaged files, and the program in the simulator.

  photos_test.py [pictures | ways | grid | damaged | speed | songs | held | once | cuts | program]...       REAL=dir: `pictures` looks at the photos of that folder, too

What the display shows is compared with the original scaled down exactly (each pixel the mean of the area it covers). A perfect
picture in 16 bits with the ordered dither has a noise of 37 to 40 dB; the copy in memory is limited to about 3 bits a pixel, which
costs photos some more. So a photo has to reach 29.5 dB pixel by pixel (25 where each pixel of the file is one of the display), and 36 dB for the means of 4 x 4 pixels, where the dither
does not count and every wrong colour, shift or missing piece does. (One pixel beside: 25 dB.) Around it lies its light, which is compared
with a model of it. The first look of each, right after the key, is measured, too: it may be soft, but its colours are right."""
import io, os, random, re, shutil, struct, subprocess, sys, tempfile, time, zlib
from concurrent.futures import ThreadPoolExecutor
from itertools import groupby
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps
import fat
import pictures as made
from rows import ENTRY, ROW, UNCOUNTED, after
from wakes import chip

HERE = Path(__file__).resolve().parent
subprocess.run(["make", "-s", "-C", HERE, "photo", "sim"], check=True)
JOBS = int(os.environ.get("JOBS", 8))
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "MTOOLS_SKIP_CHECK": "1", "LC_ALL": "C.UTF-8"}
bad = 0
# What is behind everything on a page goes from the first color of the theme to the last but one: both as the display has them, in 8 bits again
TEAL = re.findall(r"RGB\((\w+), (\w+), (\w+)\)", re.search('"Teal", .*', (HERE.parent / "os/src/ui.c").read_text())[0])
GROUND = np.array([[(int(v, 16) >> 8 - n) * 255 // ((1 << n) - 1) for v, n in zip(c, (5, 6, 5))] for c in (TEAL[0], TEAL[9])])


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
    work += gifs(d, photo) + pngs(d, photo)
    real = sorted(Path(os.environ["REAL"]).glob("*.jpg")) if "REAL" in os.environ else []
    (d / "real").mkdir()
    for f in real: (d / "real" / f.name).symlink_to(f.resolve())
    with ThreadPoolExecutor(JOBS) as pool:
        for name, says, wrong in pool.map(lambda w: compare(*w[:6], first=0 if w[0].startswith(("GIF", "with a small one inside", "lines")) else 16 if w[0].startswith(("BMP", "PNG", "JPEG 17", "JPEG 8x8")) else 24), work):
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


def screen(w, h, seed=1):
    """A picture of the display of a telephone: plain areas, lines of text, a photo and a few signs"""
    rng, im = np.random.default_rng(seed), Image.new("RGB", (w, h), (246, 246, 250))
    d, u = ImageDraw.Draw(im), w // 36
    d.rectangle((0, 0, w, 5 * u), fill=(30, 60, 130))
    y = 7 * u
    while y < h - 6 * u:
        if (kind := int(rng.integers(0, 5))) == 0 and y < h - 26 * u:
            im.paste(scene(32 * u, 18 * u, int(rng.integers(1, 99))), (2 * u, y))
            y += 20 * u
            continue
        d.rounded_rectangle((u, y, w - u, y + 5 * u), u, fill=[(255, 255, 255), (225, 240, 225), (250, 235, 215)][kind % 3])
        d.ellipse((2 * u, y + u, 5 * u, y + 4 * u), fill=COLORS[kind])
        for line in range(2):  # words, as narrow strokes
            x = 6 * u
            while x < w - (4 + 9 * line) * u:
                for _ in range(int(rng.integers(2, 9))):
                    d.line((x, y + (1 + 2 * line) * u, x + int(rng.integers(-1, 2)) * u // 3, y + (2 + 2 * line) * u), fill=(40, 40, 50), width=max(1, u // 6))
                    x += u // 2
                x += u // 2
        y += 6 * u
    d.rectangle((0, h - 4 * u, w, h), fill=(20, 20, 24))
    return im


KINDS = {f"{name} of {b} bits": dict(kind=k, bits=b) for k, name, all_ in ((2, "colours", (8, 16)), (6, "colours and cover", (8, 16)), (0, "grey", (1, 2, 4, 8, 16)),
         (4, "grey and cover", (8, 16)), (3, "table", (1, 2, 4, 8))) for b in all_}


def pngs(d, photo):
    """All kinds, in each of the ways to write them. What one can see through has the ground of the program behind it"""
    work = []
    Image.new("RGBA", (128, 160)).save(d / "nothing.png")
    on = tuple(show(d / "nothing.png")[0][60:100, 40:80].mean((0, 1)))
    check(f"PNG: behind one that covers nothing is the dark ground {tuple(round(c) for c in on)}", 3 < max(on) < 50, on)

    def add(name, im, least=(29.5, 36), **how):
        data, see = made.png(im, on=on, **how)
        (path := d / (name.replace(" ", "-").replace(",", "") + ".png")).write_bytes(data)
        if how.get("laced") and im.height < 320:  # of a picture in passes only the last one is used: it has every second row
            see = mean(see[1::2], *im.size)
        want, area = wanted(Image.fromarray(see.clip(0, 255).round().astype(np.uint8)))
        work.append((name, path, want, area, least, ""))
    for s in (333, 250), (1000, 800), (90, 70), (17, 9), (128, 160):
        for name, how in KINDS.items():
            few = how["bits"] < 8
            for clear in (False, True) if how["kind"] < 4 else (False,):
                add(f"PNG {s[0]}x{s[1]} {name}{', one covers nothing' * clear}", photo[s], (20, 30) if few else (25, 32) if s == (128, 160) or how["kind"] == 3 else (29.5, 36), clear=clear, **how)
            add(f"PNG {s[0]}x{s[1]} {name}, in passes", photo[s], (18, 26) if few else (24, 29), laced=1, **how)
    im = photo[1000, 800]
    for name, how in {"not packed": dict(level=0), "packed in a hurry": dict(level=1), "packed well": dict(level=9), "only codes": dict(strategy=2), "only runs": dict(strategy=3),
                      "usual codes": dict(strategy=4), "a window of 256 bytes": dict(window=9), "a window of 8 KB": dict(window=13), "pieces of 1 byte": dict(idat=1),
                      "pieces of 13 bytes": dict(idat=13), "one piece": dict(idat=1 << 30), "a text before it": dict(before=made.chunk(b"tEXt", b"x" * 70000)),
                      **{f"rows of kind {i}": dict(how=i) for i in range(5)}}.items():
        add(f"PNG {name}", im.resize((330, 264), Image.LANCZOS) if how.get("idat", 99) < 13 else im, **how)
    for s in (1080, 2400), (1440, 900), (4000, 4000):
        for kind in (6, 2) if s[0] < 4000 else (2,):
            add(f"PNG a screen of {s[0]}x{s[1]}, kind {kind}", screen(*s), (27, 33), kind=kind)
    whole = made.png(im)[0]  # a file that is cut off: what is missing has the ground
    rows, n = zlib.decompressobj().decompress(whole[whole.index(b"IDAT") + 4:][:150000]), 0
    (path := d / "cut-off.png").write_bytes(whole[:whole.index(b"IDAT") + 4 + 150000])
    see = np.full((800, 1000, 3), on)
    see[:len(rows) // 3001] = np.asarray(im)[:len(rows) // 3001]
    n = len(rows) // 3001 * 128 // 1000  # the row of the display in which it ends may show less of it
    see[n * 1000 // 128:] = on
    work.append(("PNG cut off", path, *wanted(Image.fromarray(see.round().astype(np.uint8))), (26, 30), ""))
    add("PNG 3000x40", photo[3000, 40], (26, 36))
    add("PNG 31x2000", photo[31, 2000])
    return work


def arrows(shot):
    """Which of its four arrows are to be seen: light, with a line of the page's color before and behind them"""
    there = {side: [int(shot[80 + y * n][64 + x * n].max()) for n in range(56, 62)] for side, x, y in (("left", -1, 0), ("right", 1, 0), ("up", 0, -1), ("down", 0, 1))}
    return " ".join(side for side, v in there.items() if v[0] == v[5] == GROUND[0].max() and min(v[1:5]) > 200)


def ways(d):
    """Turned, enlarged and moved while it is still being made (0: right from the start): what has been seen never disappears, and
    looks as before, whenever the system wants it drawn once more."""
    im, small = scene(1000, 750), io.BytesIO()
    im.resize((160, 120), Image.LANCZOS).save(small, "jpeg")
    im.save(d / "1.jpg", quality=88)
    im.save(d / "2.jpg", quality=88, progressive=True)
    im.resize((1600, 1200)).save(d / "3.jpg", quality=80, exif=exif(small.getvalue()))
    (d / "4.bmp").write_bytes(bmp(im.resize((400, 300)), 24)[0])
    (d / "5.png").write_bytes(made.png(im)[0])
    keys = ("", "d300d", "300m100y600", "900m100y300b", "700m100y200y500n400d600b", "600d600m100y300yb", "200m100y100n100n100d100p900b", "0700d", "0500d400d",
            "01200m100y700b", "0400m100y900n300b", "0300d300d300m100y300b", "0300m100y4000n300b", "0300d300d4000m100y300n")
    with ThreadPoolExecutor(JOBS) as pool:
        for path, k, r in pool.map(lambda w: (*w, subprocess.run([HERE / "photo", "show", w[0], str(w[0]) + w[1] + ".ppm", w[1]], capture_output=True, text=True, env={**ENV, "HOLES": "1", "ERR": "0"})),
                                   [(p, k) for p in sorted(d.iterdir()) for k in keys]):
            check(f"nothing gets lost: {path.name} {k}", not r.returncode, r.stdout + r.stderr)
        # one read in 400 fails, that is one to five for each: it opens the file again and goes on as if nothing had been
        right = 0
        for path, k, r in pool.map(lambda w: (*w, subprocess.run([HERE / "photo", "show", w[0], str(w[0]) + w[1] + ".err", w[1]], capture_output=True, text=True, env={**ENV, "ERR": "400"})),
                                   [(p, k) for p in sorted(d.glob("*.jpg")) + [d / "4.bmp", d / "5.png"] for k in keys]):
            a, b = (np.asarray(Image.open(f"{path}{k}.{x}"), np.float32) for x in ("ppm", "err"))
            silent = r.returncode == 2 and "cannot be shown: 5" in r.stdout  # it failed four times in a row
            right += not silent
            check(f"one read in 400 fails: {path.name} {k}", silent or (not r.returncode and db(a - b) > 34), r.stdout + r.stderr + f"{db(a - b):.1f} dB")
        check(f"{right} of {5 * len(keys)} are shown in spite of that", right > 4 * len(keys), "")
        # no read succeeds for a moment, and before the next try it is turned. Each that fails takes its time: the buttons do not wait for more than one
        for path, ms, r in pool.map(lambda w: (*w, subprocess.run([HERE / "photo", "show", w[0], f"{w[0]}{w[1]}.late", f"0{w[1]}e1d1e0"], capture_output=True, text=True, env=ENV)),
                                    [(p, ms) for p in sorted(d.glob("?.*")) if p.suffix in (".jpg", ".bmp", ".png") for ms in (40, 70, 120, 200)]):
            a, b = (np.asarray(Image.open(x), np.float32) if os.path.exists(x) else 0 for x in (f"{path}0700d.ppm", f"{path}{ms}.late"))
            soon = int((re.search(r"answers after (\d+) ms", r.stdout) or [0, 9999])[1]) < 150
            check(f"a read fails after {ms} ms, then it is turned: {path.name}", not r.returncode and db(a - b) > 34 and soon, r.stdout + r.stderr)
    # so much detail that the copy has to be shortened several times: disturbed at each moment
    grain = np.random.default_rng(3).normal(0, 45, (300, 240, 3))
    grain[:90] = 0
    grainy = Image.fromarray((np.asarray(scene(240, 300), np.float32) + grain).clip(0, 255).astype(np.uint8))
    grainy.save(d / "g1.jpg", quality=92)
    grainy.save(d / "g2.jpg", quality=92, progressive=True)
    (d / "g3.bmp").write_bytes(bmp(grainy, 24)[0])
    (d / "g4.png").write_bytes(made.png(grainy, kind=6, clear=True)[0])
    (d / "g5.png").write_bytes(made.png(screen(270, 480), kind=6)[0])
    with ThreadPoolExecutor(JOBS) as pool:
        for path, song, r in pool.map(lambda w: (*w, subprocess.run([HERE / "photo", "moments", w[0]], capture_output=True, text=True, env={**ENV, "BESIDE": w[1]})),
                                      [(p, "") for p in sorted(d.glob("g?.*"))] + [(d / "g4.png", "wav"), (d / "g5.png", "mp3")]):
            check(f"{path.name}{', beside ' * bool(song)}{song}: {r.stdout.strip()}", not r.returncode, r.stderr)
    # each image of a GIF as long as it says: 4 s, half a second, and again
    reds = []
    Image.new("RGB", (60, 60), (255, 0, 0)).save(d / "a.gif", save_all=True, append_images=[Image.new("RGB", (60, 60), (0, 0, 255))], duration=[4000, 500], loop=0)
    for ms in (300, 3800, 4250, 4800, 8300, 8750):
        subprocess.run([HERE / "photo", "show", d / "a.gif", d / "a.ppm", f"0{ms}"], capture_output=True, check=True, env=ENV)
        reds.append(Image.open(d / "a.ppm").getpixel((64, 80))[0] > 200)
    check("an image of a GIF stays as long as it says", reds == [True, True, False, True, True, False], reds)
    follows(d)
    walls(d)


def follows(d):
    """Held another way for half a second a photo turns as with the button: at any moment, while it is still being made and also when nothing goes on any more.
    All of them beside each other stay upright, and the next one that is opened lies as the player is held. Also if nobody counts steps, so that the sensor
    sleeps otherwise (TILT=2)"""
    scene(300, 400).save(d / "tall.jpg", quality=88)
    right, left, up, flat, closer = "R" * 20, "L" * 20, "U" * 20, "O" * 20, "my"
    for how, held, key in (("to the right", right, "d"), ("to the left", left, "ddd"), ("to the right, and upright again", right + up, ""), ("from one side to the other", right + left, "ddd"),
                           ("to the right, and laid down", right + flat, "d"), ("enlarged", closer + right, "d" + closer), ("by hand: that stays", "d" + left, "d"),
                           ("by hand, until all of them are there again", "d" + left + "by", "ddd"), ("among all of them", "b" + right + "y", "d"),
                           ("upright again among all of them", right + "b" + up + "y", ""), ("below the options, once these close", "m" + right + "b", "d")):
        for tilt in "1", "2":
            (turned, said), (pressed, also) = show(d / "tall.jpg", held, TILT=tilt), show(d / "tall.jpg", key)
            check(f"it turns with the player{', whose sensor sleeps otherwise' * (tilt == '2')}: {how}", turned is not None and pressed is not None and db(turned - pressed) > 34, said + also)
    scene(4000, 3000).save(d / "large.jpg", quality=88)
    turned, also = show(d / "large.jpg", "d")
    for tilt in "1", "2":
        (soon, said), (end, last) = show(d / "large.jpg", "01000R900", TILT=tilt), show(d / "large.jpg", "01000R", TILT=tilt)
        there = soon is not None and (abs(soon - soon[80, 10]) > 24).any(-1)  # the first rows of it: they lie by now
        check(f"a large one turns while it is still being made{', and the sensor was asleep' * (tilt == '2')}",
              np.mean(there) > .04 and db((soon - turned)[there]) > 20 and end is not None and db(end - turned) > 34, said + last + also)
    (lies, said), (stands, also) = show(d / "tall.jpg", right + left, TILT="1", HELD="R"), show(d / "tall.jpg")
    check("held on a side from the beginning: whoever does that lies there, and it stays", lies is not None and db(lies - stands) > 34, said + also)
    (stands, said), (pressed, also) = show(d / "tall.jpg", up + left, TILT="1", HELD="R"), show(d / "tall.jpg", "ddd")
    check("and turns once the player was held upright", stands is not None and db(stands - pressed) > 34, said + also)
    frames = [scene(160, 100) for _ in range(4)]
    for i, im in enumerate(frames):
        im.putpixel((80 + i, 50), (255, 0, 0))
    frames[0].save(d / "moves.gif", save_all=True, append_images=frames[1:], duration=150, loop=0)
    for tilt in "1", "2":
        (turned, said), (pressed, also) = show(d / "moves.gif", "03000L2000", TILT=tilt), show(d / "moves.gif", "03000ddd2000")
        check(f"a GIF that moves turns with the player{', whose sensor sleeps otherwise' * (tilt == '2')}", turned is not None and db(turned - pressed) > 30, said + also)
    # wide ones were turned by hand, and tall ones were not: both are so when they are shown again, as long as nobody turns the player
    (d / "two").mkdir()
    scene(400, 300).save(d / "two/1.jpg", quality=88)
    scene(300, 400).save(d / "two/2.jpg", quality=88)
    for tilt in "0", "1":
        for what, keys, file, alone in ("the wide one", "dbnybpy", 1, "d"), ("the tall one", "dbny", 2, ""):
            (again, said), (once_, also) = (show(d / "two" / f"{n}.jpg", k, FOLDER=str(d / "two"), OUT=str(d), TILT=tilt) for n, k in ((1, keys), (file, alone)))
            check(f"wide ones were turned by hand, all were shown, and then {what}{' beside a sensor' * int(tilt)}", again is not None and db(again - once_) > 34, said + also)


def walls(d):
    """A wallpaper goes to where something can be written at that moment: a photo of the player's own storage is there without a card, too. Of one that is more
    than a hundred times as long as wide nothing would be left across: that is no wallpaper"""
    scene(300, 400).save(d / "tall.jpg", quality=88)
    for keys, to in ("ww", "card"), ("xww", "player"):
        said, line = show(d / "tall.jpg", keys, PLACES="1")[1], f"the wallpaper goes to the {to}"
        check(line, line + "\n" in said and "FAILED" not in said, said)
    for w, h, can in (1900, 20, 1), (20, 1900, 1), (3000, 20, 0), (20, 3000, 0), (9000, 20, 0), (20, 9000, 0):
        scene(w, h).save(d / "long.jpg", quality=88)
        said = show(d / "long.jpg", "ww")[1]
        check(f"{'a' if can else 'no'} wallpaper from {w} x {h}", ("the wallpaper goes to" in said) == can and "level" in said and "rror" not in said and "FAILED" not in said, said)


# ---------- the photos beside each other ----------
def title(d):
    """After two seconds the title goes, and takes what is in the same memory with it: never the rows that are being made, as a PNG beside a song would
    have to begin once more. So files that are nearly the same need nearly as many reads for each byte, whenever that moment comes"""
    im, work = scene(411, 372), []
    for song, bits in ("mp3", 8), ("mp2", 16):
        for h in range(324, 372, 6):
            (path := d / f"{song}{h}.png").write_bytes(made.png(im.crop((0, 0, 411, h)), kind=2, bits=bits)[0])
            work.append((song, path))
    with ThreadPoolExecutor(JOBS) as pool:
        said = list(pool.map(lambda w: show(w[1], "0", BESIDE=w[0])[1], work))
    for song in "mp3", "mp2":
        reads = [int((re.search(r"(\d+) reads", out) or [0, 0])[1]) / path.stat().st_size * 1000 for (s, path), out in zip(work, said) if s == song]
        check(f"the title goes while a PNG is made beside {song}: {min(reads):.1f} to {max(reads):.1f} reads for 1,000 bytes", 0 < max(reads) < 1.2 * min(reads), said[-1])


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


def beside(name, folder, chosen, signs=(), soft=(), least=(23, 28)):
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
        if a < least[0] - (min(im.size) < 30) or b < least[1]: wrong.append(f"{files[i].name}: {a:.1f} dB, {b:.1f}")
    ring = got[cy - 1:cy + ch + 1, [cx - 1, cx + cw]][12:-12]  # T->sel, a little lighter at the top
    if ring.min(0).max(-1).min() < 180 or ring.std(0).max() > 25: wrong.append("the chosen one has no frame")
    dark = ~seen & ~lit
    dark[:20] = dark[:, 126:] = False
    if ((got[dark] < GROUND[1]) | (got[dark] > GROUND[0])).any(): wrong.append("something lies between the fields")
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
    (kinds := d / "pngs").mkdir()
    for i, (im, how) in enumerate(((screen(1080, 2400), dict(kind=2)), (big, dict(kind=2)), (screen(1440, 900), dict(kind=3)), (big, dict(kind=0)), (scene(640, 480), dict(kind=2, laced=1)),
                                   (scene(40, 30), dict(kind=2)), (screen(720, 1280), dict(kind=0)), (scene(300, 300), dict(kind=3, bits=4)), (scene(1200, 300), dict(kind=2, bits=16)))):
        (kinds / f"{i}.png").write_bytes(made.png(im, **how)[0])
    for chosen in range(9):
        work.append((f"PNG, number {chosen + 1} is chosen", kinds, chosen, (), (), (20, 27)))  # letters and lines leave less room for the rest
    with ThreadPoolExecutor(JOBS) as pool:
        for name, says, wrong in pool.map(lambda w: beside(*w), work):
            check(f"{name:36s} {says}", says and not wrong, wrong)
        keys = ("0nn30dd30mm30pp", "0ddd100ddd100mmm", "0NNNNNNNNNNNN300PPPPPPPPPPPPP", "y300b", "0y0b0y40b0ny200b", "dyb", "dyn300nb", "dyp100b20n20y200nb", "yd400b", "ym200bb", "ymy300b200b", "yy4000bb", "dymyy600bbb", "ppyb20mmyn600b")
        where = [(d / "of12", "00.jpg"), (d / "of05", "02.jpg"), (d / "of02", "01.jpg"), (d / "of04", "03.jpg"), (folder, "h high.jpg"), (folder, "n film.gif")]
        for f, name, k, r in pool.map(lambda w: (*w, subprocess.run([HERE / "photo", "show", w[0] / w[1], d / f"{w[0].name}-{w[1]}-{w[2]}.ppm", w[2]], capture_output=True, text=True,
                                                                  env={**ENV, "GRID": "1", "FOLDER": str(w[0]), "HOLES": "1", "ERR": "0"})), [(*w, k) for w in where for k in keys]):
            check(f"ways: {f.name}, from {name}: {k}", r.returncode in (0, 2 * (f == folder)), r.stdout + r.stderr)

        def fine(w):  # its size, how coarse it is, and its bytes in memory: by itself, and opened from the grid, where the one before it was chosen first
            folder, n, i = w
            say = [subprocess.run([HERE / "photo", "show", folder / f"{at:02}.jpg", d / f"{n}-{i}-{len(keys)}.ppm", *keys], capture_output=True, text=True, env={**ENV, "FOLDER": str(folder), **({"GRID": "1"} if keys else {})}).stdout
                   for at, keys in ((i, ()), ((i - 1) % n, ("3000n3000y9000",)))]
            return *w, *(s.split(" bytes")[0] for s in say)
        for _, n, i, alone, here in pool.map(fine, [(d / f"of{n:02}", n, i) for n in (2, 3) for i in range(n)]):
            check(f"{n} photos, number {i + 1} opened from there is as fine as by itself: {here}", "level" in alone and alone == here, alone)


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


def one_colour(w, h, screen=None):
    """A GIF whose codes grow until each stands for 3,838 pixels: 18 KB are 40 million"""
    out, hold, have, size, free, code, left = bytearray(), 256, 9, 9, 258, 0, w * h
    while left > 0:
        hold |= code << have
        have += size
        left -= max(1, code - 256)
        while have > 7:
            out.append(hold & 255)
            hold, have = hold >> 8, have - 8
        size = min(12, max(9, free.bit_length()))
        code, free = min(free, 4095), free + (free < 4096)
    out += (hold | 257 << have).to_bytes(4, "little")
    blocks = b"".join(bytes([len(out[i:i + 255])]) + out[i:i + 255] for i in range(0, len(out), 255))
    return b"GIF89a" + struct.pack("<HHBBB", *(screen or (w, h)), 128, 0, 0) + b"\0\xa0\0\xff\xff\xff" + b"," + struct.pack("<HHHHBB", 0, 0, w, h, 0, 8) + blocks + b"\0;"


def hostile(d):
    """PNG files that nobody writes by chance: a word about it, or a picture, and it always answers soon. Each in silence and beside a song"""
    im = scene(200, 300)
    good, head = made.png(im)[0], lambda w=200, h=300, bits=8, kind=2, laced=0: b"\x89PNG\r\n\x1a\n" + made.chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, bits, kind, 0, 0, laced))
    end, at, raw = made.chunk(b"IEND", b""), good.index(b"IDAT") - 4, bytes(601 * 300)
    data = good[at + 8:good.index(b"IEND") - 8]
    def of(z, **how): return head(**how) + made.chunk(b"IDAT", z) + end
    def packed(b, level=9): return zlib.compress(b, level)
    def bits(*all_):  # numbers with so many bits each, the lowest first
        n = k = 0
        for v, b in all_: n, k = n | v << k, k + b
        return n.to_bytes((k + 7) // 8, "little")
    tables = zlib.compressobj(9)
    tables = tables.compress(bytes(np.random.default_rng(2).integers(0, 40, 3000).astype(np.uint8))) + tables.flush(zlib.Z_SYNC_FLUSH)
    fixed = lambda *symbols: b"\x78\x9c" + bits((1, 1), (1, 2), *symbols) + bytes(8)
    for name, b in {
            "3 MB of pieces without anything in them": head() + made.chunk(b"IDAT", b"") * 260000 + good[at:],
            "3 MB of pieces of another kind": head() + made.chunk(b"zzzz", b"") * 260000 + good[at:],
            "3 MB of empty blocks": of(data[:2] + b"\0\0\0\xff\xff" * 600000 + data[2:]),
            "3 MB of empty blocks with usual codes": of(data[:2] + bits((2, 10), (2, 10), (2, 10), (2, 10)) * 3000 + data[2:]),
            "thousands of tables": of(b"\x78\x9c" + tables[2:] * 3000),
            "16 MB of nothing in 16 KB": of(packed(bytes(4001 * 4000)), w=4000, h=4000, bits=8, kind=0), "700 MB, it says": of(data, w=16000, h=15000),
            "a distance before the beginning": of(fixed((0, 7), (0, 5))), "nothing but the head": head() + end, "nothing behind the head": head(), "half a head": head()[:20],
            "no width": of(data, w=0), "no height": of(data, h=0), "2147483647 wide": of(data, w=2 ** 31 - 1), "65535 x 65535": of(data, w=65535, h=65535), "65535 high": of(data, h=65535),
            "4294967295 high": of(data, h=2 ** 32 - 1), "65535 wide and in passes": of(data, w=65535, laced=1), "a kind that there is not": of(data, kind=5), "3 bits": of(data, bits=3),
            "a table with 16 bits": of(data, kind=3, bits=16), "no table": of(data, kind=3), "passes of a kind that there is not": of(data, laced=2),
            "a piece of 4 GB": head() + b"\xff\xff\xff\xffIDAT" + data, "a piece of -12 bytes": head() + b"\xff\xff\xff\xf4tEXt" + data, "one of 4 GB before it": head() + b"\xff\xff\xff\0tEXt" + good[at:],
            "too much": of(packed(raw * 20)), "too little": of(packed(raw[:9000])), "a block of a kind that there is not": of(b"\x78\x9c\x07" + data), "a length that is not the same twice": of(b"\x78\x9c\1\5\0\1\1" + data),
            "rows of kind 9": of(packed(b"\x09" * 200000)), "a wrong sum": good[:-20] + bytes(4) + good[-16:], "three codes of one bit": of(b"\x78\x9c" + bits((5, 3), (0, 5), (0, 5), (15, 4), *[(1, 3)] * 19) + bytes(500)),
            "no codes at all": of(b"\x78\x9c" + bits((5, 3), (0, 5), (0, 5), (15, 4)) + bytes(500)), "a table of 256 colours for 1 bit": of(data, kind=3, bits=1).replace(b"IDAT", b"PLTE", 1) + of(data)[33:],
            "how much it covers comes first, and too long": head(kind=3) + made.chunk(b"tRNS", bytes(range(256)) * 9) + made.chunk(b"PLTE", bytes(3)) + good[at:], "for Apple's telephones": good[:8] + made.chunk(b"CgBI", bytes(4)) + good[8:],
            }.items():
        (path := d / "hostile.png").write_bytes(b)
        for beside_ in "", "mp3", "aac":
            code, out = (r := subprocess.run([HERE / "photo", "show", path, d / "hostile.ppm", "2500n0"], capture_output=True, text=True, errors="replace", env={**ENV, "BESIDE": beside_})).returncode, r.stdout + r.stderr
            ms = [int(line.split("answers after ")[1].split()[0]) for line in out.splitlines() if "answers after" in line]
            yield f"PNG, {name}{', beside ' * bool(beside_)}{beside_}: answers after {ms} ms at most", ms and ms[0] < 160 and code in (0, 2) and "runtime error" not in out and "Sanitizer" not in out, out
    for w in 40, 56, 72, 80, 96:  # beside the song that leaves the least, at another speed, there may be room for all but the colours
        scene(w, w).quantize(2).save(d / "small.png", bits=1)
        alone, beside_ = show(d / "small.png"), show(d / "small.png", BESIDE="ape-high", SPEED="5")
        yield f"PNG, {w} x {w} with two colours beside ape-high", "cannot be shown: 6" in beside_[1] or ("ERROR" not in beside_[1] and np.array_equal(alone[0], beside_[0])), beside_[1]


def damaged(d):
    for name, how in ("one colour", (1,)), ("three colours", (3,)), ("progressive", (1, True)):
        (d / "codes.jpg").write_bytes(too_many_codes(*how))
        out = show(d / "codes.jpg")[1]
        check(f"a table that claims more codes than there can be, {name}: it is damaged", "cannot be shown: 1" in out and "ERROR" not in out, out)
    # all numbers as large as a file can say: 15 bits, by 65535, by 8192
    large = io.BytesIO()
    scene(200, 150).save(large, "jpeg", quality=100, progressive=True)
    parts, rest = segments(large.getvalue())
    for at in (m.start() for m in re.finditer(rb"\xff\xda", rest)):  # each scan: its last byte has how far its numbers are to be shifted
        last = at + 1 + int.from_bytes(rest[at + 2:at + 4], "big")
        rest = rest[:last] + bytes([rest[last] & 0xf0 | 13]) + rest[last + 1:]
    (d / "large.jpg").write_bytes(join([(m, bytes([c[0] | 16]) + b"\xff" * 128 if m == 0xdb else c) for m, c in parts], rest))
    out = show(d / "large.jpg")[1]
    check("numbers larger than any: nothing runs over", "level" in out and "ERROR" not in out and "runtime error" not in out, out)
    # a few kilobytes that stand for so many pixels that they would take minutes
    for name, gif, says in (("6000 x 5000 of one colour", one_colour(6000, 5000), ""), ("16384 x 8192", one_colour(16384, 8192), "cannot be shown: 12"),
                            ("100 x 100, and in it 16384 x 8192", one_colour(16384, 8192, (100, 100)), "cannot be shown: 1")):
        (d / "pixels.gif").write_bytes(gif)
        a, out = show(d / "pixels.gif")
        check(f"a GIF with {len(gif)} bytes, {name}", "FAILED" not in out and (says + "\n" in out if says else "cannot be shown" not in out and abs(a[80, 64] - (0, 160, 0)).max() < 9), out)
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
                       "half.jpg, the rest was never written": jpg[:len(jpg) // 2] + b"\xff" * (3 << 20),
                       **{f"dots.bmp of {n} bits": bytes(dots[:28] + struct.pack("<H", n) + dots[30:]) + long for n in (0, 3, 5, 6, 7, 9, 33, 65535)}}.items():
        path = d / name.split()[0].rstrip(",")
        path.write_bytes(data)
        out = show(path)[1]
        ms = [int(line.split("answers after ")[1].split()[0]) for line in out.splitlines() if "answers after" in line]
        check(f"{name}: answers after {ms} ms at most", ms and ms[0] < 100 and "runtime error" not in out and "Sanitizer" not in out and (path.suffix == ".jpg" or "cannot be shown" in out), out)
    for i, (im, how) in enumerate(((small, dict()), (tiny, dict(kind=6, idat=700)), (small, dict(kind=3, bits=4, laced=1)), (tiny, dict(kind=0, bits=1, clear=True)), (scene(700, 500), dict(kind=6)),
                                   (screen(540, 960), dict(kind=2, laced=1)), (tiny, dict(kind=6, bits=16, level=0)), (scene(300, 900), dict(kind=2, strategy=4)))):
        (d / f"{i}.png").write_bytes(made.png(im, **how)[0])
        files.append(d / f"{i}.png")
    said = [check(*w) for w in hostile(d)]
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
    screen(1080, 2400).convert("RGBA").save(d / "screen.png")  # as telephones write them
    for name, most in ("web.jpg", 1.8), ("progressive.jpg", 3.2), ("phone.jpg", 9), ("screen.png", 6.2):
        r = subprocess.run(["make", "-s", "-C", HERE.parent / "os", "photo-speed", f"QEMU={qemu}", f"FILE={d / name}"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        s = {line[11:].strip(): int(line[:11]) / 48e6 for line in r.stdout.splitlines() if line[:11].strip().isdigit()}
        whole, turned, step, key = (s.get(k, 99) for k in ("instructions until the photo is complete", "turned", "the longest step", "the longest key"))
        after = [int(line[:11]) / 48e6 for line in r.stdout.splitlines() if line.endswith("until something of that is on the display")][:1] or [99]  # the first key is Next
        size = (d / name).stat().st_size >> 10
        check(f"speed: {name}, {size} KB: complete after {whole:.1f} s, turned after {turned:.1f} s; the next one is there after {after[0] * 1000:.0f} ms, "
              f"no key takes longer than {key * 1000:.0f} ms, no step longer than {step * 1000:.0f} ms", not r.returncode and whole < most and turned < 2.2 * most and after[0] < .11 and max(step, key) < .16, r.stdout)


# ---------- the program in the simulator ----------
MORE = "next,next,next,play,wait:400,expect:screen=11,"  # from Home
PHOTOS = "next,wait:120," * ENTRY["photos"] + "play,wait:900,"  # and on to the photos, or to their folders, if there are any
START = "wait:3500," + MORE + PHOTOS
LOOSE = "expect:screen=1,next,wait:200,play,wait:900,"  # the photos beside a folder are the second tile
CLOSER, TURN, SLIDES, EACH, ORDER, WALL, DELETE = ("wait:900,m,wait:300," + "down,wait:120," * i for i in range(7))  # the options, from a photo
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


def room_on(card):
    """How many bytes are free there, by the map that exFAT keeps"""
    b = card.read_bytes()
    heap, clusters, root = struct.unpack_from("<III", b, 88)
    size = 1 << b[108] + b[109]
    at = lambda cluster: (heap << b[108]) + (cluster - 2) * size
    kept = next(i for i in range(at(root), at(root) + size, 32) if b[i] == 0x81)
    bits = b[at(*struct.unpack_from("<I", b, kept + 20)):][:clusters // 8]
    return sum(8 - bin(v).count("1") for v in bits) * size


class Run:
    """The simulator with a storage of its own; again: once more with the same one. shots: what the display showed at each `shot`; film: and at
    each of `film:20:700`, that is 700 times, every 20 ms.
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
                elif s.startswith("film:"):
                    steps[i] = f"film:{t}/film{s[4:]}"
            r = sim(card, ",".join(steps), **env)
            self.out, self.ok = r.stdout + r.stderr, r.returncode == 0
            if self.ok and again:
                r = sim(card, again.rstrip(","), **env)
                self.out, self.ok = self.out + r.stdout + r.stderr, r.returncode == 0
            self.film, self.shots = ([np.asarray(Image.open(p), np.float32) for p in sorted(Path(t).glob(f"{which}.ppm"))] for which in ("film*", "[0-9]*"))
            self.files = subprocess.run(["mdir", "-b", "-/", "-i", copy, "::"], capture_output=True, text=True, env=ENV).stdout if own else sim(card, "ls").stdout
            wall = ["mcopy", "-i", copy, "::/Style/wallpaper.bmp", "-"] if own else [HERE / "sim", copy, "get", "/Style/wallpaper.bmp"]
            self.wall = subprocess.run(wall, capture_output=True, env=ENV).stdout if "/wallpaper.bmp" in self.files else b""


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
def inner(shot): return shot[48:112, 20:108]  # that is within each of the photos of one color
def resting(shot): return (abs(inner(shot) - shot[80, 64]).sum(-1) < 40).all()  # and there is no line of light on its way
def order(r): return [c for c, _ in groupby(c for c in (color(s) for s in r.shots if resting(s)) if c >= 0)]


def line(shot, new, old):
    """Where the line of light is between two photos of one color each: the first pixel in each row that is still the one before.
    None: there is something of it behind the line, or of the new one before it"""
    is_new, is_old = (abs(inner(shot) - np.array(COLORS[c], np.float32)).sum(-1) < 40 for c in (new, old))
    x = np.where(is_old.any(1), is_old.argmax(1), 88)
    before = np.arange(88) >= x[:, None]
    return x if is_old[before].all() and not is_new[before].any() and is_new[np.arange(88) < x[:, None] - 30].all() else None


def crossed(shots, ms, ahead=88):
    """The photos of a slideshow, looked at every so many ms: what is wrong with the ways from one to the next, and when these began. A look may fall
    into the middle of a round: the upper rows are ahead of the lower ones then, so far at most"""
    wrong, began, seen = [], [], [color(s) for s in shots]
    rests = [i for i, (s, c) in enumerate(zip(shots, seen)) if c >= 0 and resting(s)]
    for a, b in zip(rests, rests[1:]):
        if b == a + 1:
            if seen[a] != seen[b]:
                wrong.append(f"{a}: at once")
            continue
        way = [line(s, seen[b], seen[a]) for s in shots[a + 1:b]]
        began.append((a + 1) * ms)
        if any(w is None for w in way):
            wrong.append(f"{a + 1 + [w is None for w in way].index(True)}: not clean")
        elif any((n < o).any() for o, n in zip(way, way[1:])) or not all(16 <= w[0] - w[-1] <= 28 + ahead for w in way if 0 < w[-1] and w[0] < 88):
            wrong.append(f"{a + 1}: not straight on")
        if (b - a) * ms > 600 + 2 * ms:  # what is between two looks may be more
            wrong.append(f"{a + 1}: {(b - a) * ms} ms")
    return wrong, began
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
    words = write("words.lrc", "".join(f"[{t // 120:02}:{t // 2 % 60:02}.{t % 2 * 5}0]Line {t}\n" for t in range(300)).encode())
    sung = storage(d, "sung", [(large, "/Photos/1.jpg"), (grown, "/Photos/2.jpg"), (drawn, "/Photos/3.bmp"), (still, "/Photos/4.gif"), (song, "/Music/A/1.mp3"), (words, "/Music/A/1.lrc"), (song, "/Music/B/1.mp3")])
    drum = sound("drum.mp3", "aevalsrc='0.8*sin(2*PI*55*t)*exp(-9*mod(t,0.7))+0.1*sin(2*PI*700*t)':s=44100:d=90", "-ac", "2", "-b:a", "192k")  # a beat every 0.7 s
    drummed = storage(d, "drummed", [(p, f"/Photos/{p.name}") for p in plain] + [(drum, "/Music/A/1.mp3"), (drum, "/Music/B/1.mp3")])
    days = storage(d, "days", dated)
    none = storage(d, "none", [(song, "/Music/A/1.mp3")])
    ten = storage(d, "ten", [(plain[i % 8], f"/DCIM/100CAM/IMG_{i + 1:02}.JPG") for i in range(10)])
    quiet, page = write("quiet.mp3", b"" + b"\0" * 9), write("page.txt", b"Once upon a time")
    crowd = storage(d, "crowd", [(plain[0], "/DCIM/100CAM/1.jpg"), (page, "/Tales/Old/1.txt"), *((quiet, f"/Artist {i:02}/Album {j}/1.mp3") for i in range(40) for j in range(2)), (plain[1], "/Zoo/1.jpg")])
    years = storage(d, "years", [(plain[0], f"/Year {i:03}/Trip/1.jpg") for i in range(130)])
    heaps = storage(d, "heaps", [(write("1.dat", b"1"), f"/{n}/{i:03}/1.dat") for n in ("Backup", "Work") for i in range(130)] +
                    [*((quiet, f"/{n}/Live/1.mp3") for n in ("Beatles", "Stones")), *((plain[0], f"/{n}/Day 1/1.jpg") for n in ("Holiday", "Party"))])
    both = storage(d, "both", [(plain[0], f"/Holiday {i:02}/1.jpg") for i in range(40)] + [(quiet, f"/Artist {i:02}/Album {j}/1.mp3") for i in range(40) for j in range(2)])
    far = storage(d, "far", [(plain[0], f"/Photos/In here/{'long ' * 49}end/1.jpg")])
    ways_in = storage(d, "ways_in", [(plain[0], "/Photos/Garden/one.jpg")] + [(plain[i], f"/Photos/Trip/Day 1/{i}.jpg") for i in (1, 2)] + [(plain[i], f"/Photos/{i}.jpg") for i in (3, 4, 5)])
    homes = [view, save("light.jpg", ImageOps.autocontrast(scene(400, 500), 40)), save("wide.jpg", scene(1600, 200)), save("dot.bmp", scene(8, 9)), save("seen.png", scene(300, 700))]
    behind = storage(d, "behind", [(p, f"/Photos/{i + 1}{p.suffix}") for i, p in enumerate(homes)] + [(still, "/Photos/6.gif")] + [(song, "/Music/A/1.mp3")])
    foreign = save("wallpaper.bmp", Image.new("RGB", (128, 160), (20, 60, 20)))
    theirs = storage(d, "theirs", [(view, "/Photos/1.jpg"), (drawn, "/Photos/2.bmp"), (foreign, "/Style/wallpaper.bmp")])
    twice = storage(d, "twice", [(view, "/Photos/1.jpg"), (drawn, "/Photos/2.bmp"), (foreign, "/Style/wallpaper.bmp"), (drawn, "/Style/wallpaper before.bmp")])
    full = storage(d, "full", [(view, "/Photos/1.jpg")], 41)
    assert not sim(full, "put", write("fill.bin", bytes(room_on(full) - (30 << 10))), "/fill.bin").returncode
    checks = []

    def test(name, steps, judge=lambda r: True, img=mixed, both=False, **env):
        """both: also without a card, with the files in the player itself"""
        checks.append((name, img, START + LOOSE * (img == mixed) + steps, judge, env))
        if both:
            checks.append((f"{name}, without a card", *checks[-1][1:4], {**env, "own": True}))

    test("names, numbers, around the ends", "play,wait:900,expect:screen=12,expect:text=1 view$,expect:text=1 of 9$,next,wait:300,next,wait:300,next,wait:900,expect:text=4 still$,"
         "expect:text=4 of 9$,prev,wait:900,expect:text=3 of 9$,prev,wait:300,prev,wait:300,prev,wait:900,expect:text=9 of 9$,next,wait:900,expect:text=1 of 9$,back,wait:500,expect:screen=12,"
         "expect:text=1 view$,expect:notext=1 of 9$,back,wait:500,expect:screen=1,expect:sel=1", both=True)
    test("what is wrong with a file", "play,wait:500," + "next,wait:300," * 5 + "wait:900,expect:text=Damaged photo$,next,wait:900,expect:text=For printing$,next,wait:900,"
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
    test("the folders of forty artists beside them: not here, and not in Books, but all in Music", "expect:screen=1,expect:nent=2,expect:text=DCIM$,expect:text=Zoo$,back,wait:500,expect:screen=11,"
         "next,wait:120,next,wait:120,play,wait:900,expect:screen=12,expect:text=1 book$,expect:text=Tales$,back,wait:500,expect:screen=11,back,wait:500,expect:screen=0,prev,wait:120,prev,wait:120,prev,wait:120,play,wait:900,expect:screen=1,expect:nent=40",
         img=crowd, both=True)
    test("behind two folders with 130 others in each", "expect:screen=1,expect:nent=2,expect:text=Holiday$,expect:text=Party$,back,wait:500,expect:screen=11,back,wait:500,expect:screen=0,"
         "prev,wait:120,prev,wait:120,prev,wait:120,play,wait:900,expect:screen=1,expect:nent=2,expect:text=Beatles$,expect:text=Stones$",
         img=heaps, both=True)
    test("130 folders with folders of photos: all of them", "expect:screen=1,expect:text=Year 000$,m,wait:600,expect:text=Year 129$", img=years, both=True)
    test("forty folders with photos, and then those of forty artists", "expect:screen=1,expect:nent=40,expect:text=Holiday 00$,m,wait:600,expect:text=Holiday 39$", img=both, both=True)
    test("a single folder with too long a path", "expect:screen=1,expect:nent=1,expect:text=Name too long$,wait:3000,play,wait:300,expect:text=Name too long$,wait:3000,expect:screen=1,expect:nent=1,expect:sel=0,back,wait:900,expect:screen=11", img=far)
    test("its day, or its name if that is not known", "wait:2000,expect:text=Jan 2,next,wait:600,expect:text=empty IMG_3$,next,wait:600,expect:text=none IMG_4$,next,wait:600,expect:text=nonsense IMG_2$,next,wait:600,expect:text=Jun 24,"
         "expect:notext=taken IMG_0$,forget,play,wait:900,expect:text=Jun 24,expect:text=5 of 5$,m,wait:400,expect:text=taken IMG_0$,back,wait:400,next,wait:900,expect:text=Jan 2", img=days, both=True)
    test("why some of them cannot be shown", "wait:4000," + "next,wait:500," * 3 + "expect:text=4 still$,next,wait:300,next,wait:900,expect:text=Damaged photo$,next,wait:900,expect:text=For printing$,next,wait:900,expect:text=Rare kind of file$")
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
    # The words of a song come through the memory in which the rows of a photo are made. Here is a new line every half second; the other album has no words
    listening = ["wait:3500,play,wait:500," + other + "play,wait:500,play,wait:2500,back,wait:500,back,wait:500,back,wait:500,expect:screen=0," + MORE + PHOTOS + "wait:900,play," + "wait:12000,shot,next," * 4
                 for other in ("", "down,wait:200,")]
    checks.append(("while the words of a song are read", sung, listening[0], lambda r: len(r.shots) == 4 and all(map(equal, r.shots, Run(sung, listening[1]).shots)), {}))
    test("a moving GIF moves, also below the volume", "play,wait:300," + "next,wait:300," * 4 + "wait:3000," + "shot,wait:340," * 5 + "volup," + "wait:340,shot," * 5,
         lambda r: len({color(s) for s in r.shots[:5]} - {-1}) == 4 and len({color(s) for s in r.shots[5:]} - {-1}) == 4)
    # turned and enlarged
    test("turned four times: as before. Held, VOL turns it once", "play,wait:4500,shot," + "down,wait:3000,shot," * 4 + "ladder:400,wait:1500,ladder:837,wait:3000,shot",
         lambda r: db(r.shots[0] - r.shots[4]) > 35 and db(r.shots[1] - r.shots[5]) > 35 and all(db(r.shots[0] - r.shots[i]) < 20 for i in (1, 2, 3)))
    test("enlarged, moved about, and whole again", "play,wait:4500,shot,m,wait:300,play,wait:1500,expect:text=2x$,wait:3000,shot,play,wait:900,expect:text=4x$,play,wait:900,play,wait:900,play,wait:4000,shot,"
         "prev,wait:200,m,wait:200,prev,wait:200,ladder:290,wait:1200,ladder:837,wait:4000,shot,back,wait:4500,shot,back,wait:600,expect:screen=12",
         lambda r: equal(r.shots[0], r.shots[4]) and not equal(r.shots[2], r.shots[3]) and min((s > 8).any(-1).mean() for s in r.shots[1:4]) > .9)
    # arrows at the edges beyond which it goes on, as long as its title is there: in the middle first, then at its upper right corner
    test("an enlarged photo tells where it goes on", "play,wait:4500,shot,m,wait:300,play,wait:1500,expect:text=2x$,shot,wait:3000,shot," + "play,wait:300," * 6 + "next,wait:60,m,wait:60," * 30
         + "wait:3000,shot,play,wait:900,shot,wait:3000,shot", lambda r: [arrows(s) for s in r.shots] == ["", "left right up down", "", "", "left down", ""])
    # options and the slideshow
    test("each option does what it says", f"play,wait:4500,shot,{TURN}play,wait:4500,shot,{TURN}play,wait:300,down,wait:300,down,wait:4500,shot,down,wait:4500,shot,{SLIDES}play,wait:900,"
         f"shot,back,wait:500,shot,{CLOSER}play,wait:900,expect:text=2x$", lambda r: db(r.shots[0] - r.shots[2]) > 35 and db(r.shots[1] - r.shots[3]) > 35
         and db(r.shots[0] - r.shots[1]) < 20 and runs(r.shots[4]) and not runs(r.shots[5]))
    # Before it is known how a photo lies, Down counts for that one, and not for all the tall ones. Telephones write 64 KB once or more before a photo itself
    head, rest = view.read_bytes()[:2], view.read_bytes()[2:]
    sides = storage(d, "sides", [(save("tall.jpg", scene(750, 1000), quality=88), "/Photos/1.jpg"), (write("far.jpg", head + (b"\xff\xe2\xfd\xe8" + bytes(64998)) * 12 + rest), "/Photos/2.jpg")])
    late, early = (Run(sides, START + f"play,wait:600,next,wait:{ms},down,wait:9000,shot,prev,wait:9000,shot", SECTOR=10000) for ms in (9000, 60))
    check("turned before its size is known", late.ok and early.ok and min(db(x - y) for x, y in zip(late.shots, early.shots)) > 35 and db(late.shots[0] - late.shots[1]) < 20, early.out[-300:])
    test("options are remembered", f"play,{EACH}play,wait:300,expect:text=10 s$,down,wait:200,prev,wait:300,expect:text=Shuffle$,back,wait:400,back,wait:900,back,wait:900", both=True,
         again=START + LOOSE + "play,wait:900,m,wait:500,expect:text=10 s$,expect:text=Shuffle$")
    fast, film = f"play,{EACH}prev,wait:300,expect:text=3 s$,", "wait:300," + "shot,wait:440," * 80
    test("slideshow: one after the other, and again", fast + "back,wait:300,play," + film + "expect:light", lambda r: order(r)[:10] == [0, 1, 2, 3, 4, 5, 6, 7, 0, 1], few)
    test("slideshow: a line of light leaves the next one behind it", fast + "back,wait:300,play,film:20:750,wait:15000", lambda r: not (c := crossed(r.film, 20, 10))[0] and len(c[1]) > 3, few, DRAW=1500)
    checks.append(("slideshow: with a song it begins on a beat", drummed, "wait:3500,play,wait:500,play,wait:500,play,wait:2500,back,wait:500,back,wait:500,back,wait:500,expect:screen=0," + MORE + PHOTOS + fast
                   + "back,wait:300,play,film:20:1000,wait:20000,expect:speaker,gaps:0",
                   lambda r: not (c := crossed(r.film, 20))[0] and len(c[1]) > 4 and all(abs(ms / 700 - round(ms / 700)) < .1 for ms in np.diff(c[1])), {}))
    test("slideshow: once", fast + "down,wait:120,play,wait:300,expect:text=Once$,back,wait:300,play," + film + "expect:text=8 of 8$,back,wait:500,expect:notext=8 of 8$,back,wait:500,expect:screen=11", lambda r: order(r) == list(range(8)), few)  # Back would only end it if it still ran
    test("slideshow: shuffled, each of them once", fast + "down,wait:120,prev,wait:300,expect:text=Shuffle$,back,wait:300,play," + film,
         lambda r: sorted(order(r)[:8]) == list(range(8)) and order(r)[:8] != list(range(8)), few, both=True)
    test("slideshow: with locked buttons", fast + "back,wait:300,play,wait:900,power,wait:500,down,wait:200,play,wait:500,next,wait:200," + film, lambda r: len(order(r)) >= 8, few)
    test("slideshow: the light stays on, no longer after it", "play,wait:900,play,wait:400000,expect:light,back,wait:400000,expect:dark", img=few)
    test("slideshow: a single photo stays", "wait:900,play,wait:400000,expect:light,shot,back,wait:900,shot", lambda r: color(r.shots[0]) == 0 and not runs(r.shots[1]), one)
    test("slideshow: skips what it cannot show", fast + "back,wait:200,play,wait:90000,expect:screen=12,expect:notext=Damaged photo$,expect:notext=Rare kind of file$")
    # The wallpaper: what has room of the photo, darker, as a file that style.c shows behind Home. The same button takes it away, and what was there from a computer is back
    def is_wall(r, im):
        a, b = np.asarray(Image.open(io.BytesIO(r.wall)).convert("RGB"), np.float32), filled(im, 128, 160)
        k = (a * b).sum() / (b * b).sum()
        return a.shape == b.shape and .1 < k < .66 and db(small(a - k * b)) > 30

    def shows(shot, r): return (abs(shot - np.asarray(Image.open(io.BytesIO(r.wall)).convert("RGB"), np.float32)).max(-1) < 9).mean() > .3
    on, home = WALL + "play,until:text=On$,", "back,wait:900,back,wait:900,back,wait:900,expect:screen=0,wait:2000,shot,"
    for i, p in enumerate(homes):
        test(f"the wallpaper: {p.name}", "wait:2000,play,wait:900," + "next,wait:900," * i + f"wait:4500,shot,{on}shot,back,wait:5000,shot,{home}", lambda r, im=Image.open(p).convert("RGB"): is_wall(r, im) and abs(r.shots[0] - r.shots[2]).max() < 17
             and shows(r.shots[3], r) and legible(r.shots[3][:20]) > 4.5, behind, both=not i, BUILTIN_WRITE=0 if not i else None)
    test("the wallpaper: not a GIF", "wait:2000,play,wait:900,prev,wait:900,m,wait:300,expect:notext=Wallpaper$," + "down,wait:120," * 5 + "play,wait:300,expect:text=Are you sure?$", img=behind)
    test("the wallpaper: as it was turned", f"wait:2000,play,wait:900,down,wait:900,{on}back,wait:4500", lambda r: is_wall(r, Image.open(view).rotate(-90, expand=True)), behind)
    test("the wallpaper: taken away again", f"wait:2000,play,wait:900,{on}play,until:notext=On$,expect:text=Wallpaper$,wait:900,back,wait:4500,{home}", lambda r: not r.wall and "wallpaper" not in r.files, behind, both=True, BUILTIN_WRITE=0)

    def one_row(r):
        """Whenever the options are there, the chosen row says the same: not "Delete" for a moment"""
        rows = [s[140:156] for s in r.film + r.shots]
        chosen = [x[:, :90] for x in rows if equal(x[:, :9], rows[-1][:, :9])]
        return len(chosen) > 50 and equal(*chosen)
    test("the wallpaper: its row stays there", f"wait:2000,play,wait:900,{WALL}film:10:600,play,until:text=On$,wait:6000,shot", one_row, behind)
    test("the wallpaper: another photo instead", f"wait:2000,play,wait:900,{on}back,wait:300,next,wait:900,{WALL}expect:notext=On$,play,until:text=On$,back,wait:300,prev,wait:900,{WALL}expect:notext=On$",
         lambda r: is_wall(r, Image.open(homes[1])) and r.files.count("wallpaper") == 1, behind)
    test("the wallpaper: that from a computer is kept", f"wait:2000,play,wait:900,{on}back,wait:4500,{home}", lambda r: is_wall(r, Image.open(view)) and "/Style/wallpaper before.bmp" in r.files, theirs, both=True, BUILTIN_WRITE=0)
    test("the wallpaper: and is back", f"wait:2000,play,wait:900,{on}back,wait:300,next,wait:900,{on}play,until:notext=On$,back,wait:900,{home}", lambda r: r.wall == foreign.read_bytes() and shows(r.shots[0], r) and "before" not in r.files,
         theirs, both=True, BUILTIN_WRITE=0)
    test("the wallpaper: the last one from a computer is kept", f"wait:2000,play,wait:900,{on}play,until:notext=On$,back,wait:900,{home}", lambda r: r.wall == foreign.read_bytes() and "before" not in r.files, twice)
    test("the wallpaper: no room for it", f"wait:2000,play,wait:900,wait:4500,shot,{WALL}play,until:text=Can't save$,expect:notext=On$,back,wait:4500,shot", lambda r: equal(*r.shots) and "wallpaper" not in r.files, full)
    test("the wallpaper: a button meanwhile", f"wait:2000,play,wait:900,{WALL}play,wait:60,back,wait:300,next,wait:5000,expect:text=2$", lambda r: "wallpaper" not in r.files, behind)
    for t in range(0, 1500, 150):
        test(f"the wallpaper: card pulled out after {t} ms", f"wait:2000,play,wait:3000,{WALL}play,wait:{t},cardout,wait:2500,expect:text=Card removed$,cardin,wait:4000,expect:light,play,wait:900",
             lambda r: r.wall == foreign.read_bytes() or (is_wall(r, Image.open(view)) if r.wall else "/Style/wallpaper before.bmp" in r.files), theirs)
    # deleting
    test("deleted: the next one is there", f"play,wait:900,next,{DELETE}play,wait:500,expect:text=Delete it$,down,wait:200,play,wait:900,expect:text=3 photo$,expect:text=2 of 7$,wait:900,shot,back,wait:3000,"
         "expect:screen=12,expect:text=3 photo$,shot", lambda r: color(r.shots[0]) == 2 and seen_in(r.shots[1], 7, 1) == [0, *range(2, 8)] and "2 photo" not in r.files and r.files.count(" photo.jpg") == 7, few, both=True, BUILTIN_WRITE=0)
    test("not deleted after all", f"play,{DELETE}play,wait:500,play,wait:300,back,wait:300,m,wait:300,back,wait:900,expect:text=1 of 8$,back,wait:900,expect:text=1 photo$", lambda r: r.files.count(" photo.jpg") == 8, few, both=True, BUILTIN_WRITE=0)
    test("the last one deleted", f"{DELETE}play,wait:500,down,wait:200,play,wait:900,expect:screen=1,expect:nent=0", lambda r: ".jpg" not in r.files, one, both=True, BUILTIN_WRITE=0)
    test("a storage that cannot be written: nothing to delete", f"play,{EACH}expect:notext=Delete$,expect:notext=Wallpaper$,down,wait:200,down,wait:200,play,wait:4500,expect:text=2x$", lambda r: r.files.count(" photo.jpg") == 8, few, own=True)
    test("..or one that fails right then", f"play,{DELETE}play,wait:500,down,wait:200,play,wait:500,expect:text=Can't delete it$,wait:3000,expect:screen=12,back,wait:500,back,wait:90000",
         lambda r: "RESTART" in r.out and r.files.count(" photo.jpg") == 8, few, own=True, BUILTIN_WRITE=1)  # that repairs the storage, once nobody looks any more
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
    ring = "clock:2026-12-29 06:59:58" + chip("2026-12-29 07:00") + ",wait:4000,expect:rings=1,wait:2000,ladder:560,wait:2600,ladder:837,wait:9000,expect:rings=0,expect:screen=12,"
    test("an alarm rings", f"play,wait:4500,shot,{ring}shot,next,wait:5000,shot,prev,wait:3000,next,wait:120,{ring}shot", lambda r: equal(*r.shots[:2]) and db(r.shots[2] - r.shots[3]) > 35)  # the second time there was a small one to begin with
    soon = "clock:2026-12-29 06:30:00" + chip("2026-12-29 07:00") + ",wait:1500,"  # its bell is in the title line before and after
    test("an alarm rings while they are beside each other", f"wait:6000,down,wait:4000,{soon}shot,{ring}shot,back,wait:900,expect:screen=1", lambda r: equal(*r.shots))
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
    for seed in range(6):  # and everything that can happen beside them: Bluetooth, the cable, the computer, an empty battery, a button that is held
        test(f"any keys and events {seed + 1}", "play," * (seed % 3) + "rand:400,wait:3000,expect:light", img=(mixed, tiny, ten)[seed % 3], own=seed == 4, SEED=seed + 50 * int(os.environ.get("SEED", 1)), REDRAW=1, EVENTS=1,
             BTPAIRED=seed % 3, KEYS="1,2,3,3,4,4,6,6,6,6,5,7,8,10", **({"PC": 1} if seed % 2 else {}))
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


def songs(d):
    """A PNG needs memory for what its data refer to. A song leaves some of it, by its kind; if that is not enough the photo says so, and with Play
    the song waits while it is looked at."""
    def sound(name, *how):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anoisesrc=seed=1:d=150:a=0.2:r=44100", "-ac", "2", *how, d / name], check=True)
        return d / name

    def png(name, im, **how):
        (d / name).write_bytes(made.png(im, **how)[0])
        return d / name
    (view := d / "view.jpg").write_bytes(b""), scene(1000, 750).save(view, quality=88), scene(500, 750).save(d / "last.jpg", quality=88)
    pics = [(view, "/Photos/1 view.jpg"), (png("page.png", screen(1080, 1200)), "/Photos/2 page.png"), (png("large.png", scene(1400, 1000)), "/Photos/3 large.png"),
            (d / "last.jpg", "/Photos/4 last.jpg"), (png("icon.png", scene(96, 72).quantize(16).convert("RGB"), kind=6, clear=True), "/Photos/5 icon.png")]
    kinds = {"MP3": ("1.mp3", "-b:a", "320k"), "Vorbis": ("1.ogg", "-c:a", "libvorbis"), "FLAC": ("1.flac",), "WAV": ("1.wav",), "AAC": ("1.m4a", "-c:a", "aac", "-b:a", "128k")}
    made_of = {k: sound(*how) for k, how in kinds.items()}
    img = storage(d, "songs", pics + [(f, f"/Music/{i} {k}/{f.name}") for i, (k, f) in enumerate(made_of.items())])
    lone = storage(d, "lone", pics[2:3] + [(made_of["MP3"], "/Music/A/1.mp3")])
    checks = []

    def test(name, steps, judge=lambda r: True, img=img, **env): checks.append((name, img, steps, judge, env))

    def play(k, then="", now="speaker"):
        return "wait:3500,play,wait:500," + "next,wait:200," * list(kinds).index(k) + f"play,wait:500,play,wait:2500,{then}back,wait:500,back,wait:500,back,wait:500,expect:screen=0,expect:{now},"
    there = MORE + PHOTOS + "expect:screen=12,"
    to_large = "play,wait:900,next,wait:300,next,wait:5000,expect:text=3 large$,"
    says, no_page = "expect:text=No room for it$,expect:text=The song has to wait while you look at it$,expect:text=Open$,", "expect:notext=No room for it$,expect:notext=Open$,"
    held = "playflag:900,wait:1500,texts,"  # the song's own screen tells its time

    def at(r):
        said = re.findall(r"^texts .*?\|(\d+):(\d\d)\|", r.out, re.M)
        return int(said[-1][0]) * 60 + int(said[-1][1]) if said else -99
    calm = Run(img, "wait:3500," + there + "play,wait:9000,shot,next,wait:9000,shot,next,wait:9000,shot," + no_page + "expect:quiet,next,wait:9000,shot,next,wait:9000,shot")
    check("without a song all of them are shown", calm.ok and len(calm.shots) == 5 and db(small(calm.shots[2]) - small(calm.shots[0])) > 14, calm.out)
    for k, fits in ("MP3", "page icon"), ("Vorbis", ""), ("FLAC", "page large icon"), ("WAV", "page large icon"), ("AAC", ""):
        steps = play(k) + there + "play,wait:9000,shot,"  # what there is beside each of them; what does not fit is there once the song waits; and then that goes on
        for name in "page", "large", "last", "icon":
            steps += "next,wait:20000,expect:speaker," + (no_page if name in fits + " last" else says + "play,wait:9000,expect:quiet,") + "shot,"
        test(f"beside {k}", steps + "back,wait:3000,expect:speaker", lambda r: len(r.shots) == 5 and all(map(equal, r.shots, calm.shots)))
    fine = sound("fine.flac", "-af", "volume=0.02", "-ar", "96000", "-sample_fmt", "s32", "-bits_per_raw_sample", "24")
    heard = storage(d, "heard", [(pics[1][0], "/Photos/1.png"), (png("phone.png", screen(1080, 2400), kind=6), "/Photos/2.png"), (png("laced.png", scene(900, 700), laced=1), "/Photos/3.png"), (pics[4][0], "/Photos/4.png"),
                                  (made_of["MP3"], "/Music/0 MP3/1.mp3"), (fine, "/Music/1 FLAC/1.flac"), (made_of["AAC"], "/Music/2 AAC/1.m4a")])
    for name, album, env in ("MP3", 0, {}), ("MP3, slow display", 0, {"DRAW": 14000}), ("MP3, slow card", 0, {"SECTOR": 4000}), ("FLAC, 96 kHz, 24 bits", 1, {}), ("the same, slow card", 1, {"SECTOR": 3000}), ("AAC, slow card", 2, {"SECTOR": 4000}):
        test(f"no gap in the sound beside a PNG: {name}", "wait:3500,play,wait:500," + "next,wait:200," * album + "play,wait:500,play,wait:2500,back,wait:500,back,wait:500,back,wait:500," + there + "wait:9000,next,wait:9000,play,wait:9000,"
             + "next,wait:12000," * 3 + "down,wait:9000,m,wait:300,play,wait:9000,back,wait:900,back,wait:9000,expect:speaker,gaps:0", img=heard, **env)
    # its place
    for wait in 3000, 30000:
        test(f"it goes on where it was, {wait // 1000} s later", play("MP3") + there + to_large + says + f"play,wait:{wait},expect:quiet,next,wait:3000,expect:speaker," + held, lambda r: 15 <= at(r) <= 17)
    test("..and its time without that", play("MP3") + there + to_large + says + "wait:3000,next,wait:3000,expect:speaker," + held, lambda r: 18 <= at(r) <= 20)
    for name, steps in ("back to all of them", "back,wait:900,expect:screen=12,"), ("the program is left", "back,wait:900,back,wait:900,expect:screen=11,"), \
            ("the photo is deleted", DELETE.removeprefix("wait:900,") + "play,wait:500,down,wait:200,play,wait:1500,expect:text=4 last$,"):
        test(f"it goes on: {name}", play("MP3") + there + to_large + says + f"play,wait:9000,expect:quiet,{steps}wait:2500,expect:speaker," + held, lambda r: 16 <= at(r) <= 22)
    test("it stood still before, and does so afterwards", play("MP3", "play,wait:900,", "quiet") + there + to_large + says + "play,wait:9000," + no_page + "shot,next,wait:5000,expect:quiet,back,wait:300,back,wait:900,back,wait:900,"
         "expect:screen=0,expect:quiet,play,wait:2500,expect:speaker," + held, lambda r: equal(r.shots[0], calm.shots[2]) and 4 <= at(r) <= 7)
    test("Play twice, and at once", play("MP3") + there + "play,wait:900,next,wait:300,next,wait:300," + "play,wait:60," * 7 + "wait:15000,expect:light," + "back,wait:900," * 4 + "wait:3000,expect:screen=0,expect:speaker")
    test("options, turned and enlarged while it waits", play("MP3") + there + to_large + says + "play,wait:9000,shot,m,wait:300,back,wait:9000,shot,down,wait:9000,shot,m,wait:300,play,wait:9000,expect:quiet," + no_page + "shot,next,wait:3000,"
         "back,wait:9000,expect:quiet,back,wait:3000,expect:screen=12,expect:speaker", lambda r: equal(*r.shots[:2]) and not equal(*r.shots[1:3]) and not equal(*r.shots[2:4]))
    test("the display is off meanwhile", play("MP3") + there + to_large + says + "play,wait:9000,shot,power,wait:900,back,wait:2500,shot,wait:200000,expect:dark,expect:quiet,volup,wait:5000,expect:light,shot,next,wait:3000,expect:speaker",
         lambda r: equal(*r.shots))
    ring = "clock:2026-12-29 06:59:58" + chip("2026-12-29 07:00") + ",wait:4000,expect:rings=1,wait:2000,ladder:560,wait:2600,ladder:837,wait:9000,expect:rings=0,expect:screen=12,"
    test("an alarm while it waits: the photo is there again, and then the song", play("MP3") + there + to_large + says + f"play,wait:9000,shot,{ring}wait:4000,shot,expect:quiet", lambda r: equal(*r.shots))
    test("an alarm on that page", play("MP3") + there + to_large + says + ring + says[:-1])
    test("the card is pulled out while it waits", play("MP3") + there + to_large + says + "play,wait:300,cardout,wait:2500,expect:text=Card removed$,expect:quiet,cardin,wait:4000,expect:light")
    test("the slideshow leaves it out", play("MP3") + there + f"play,{EACH}prev,wait:300,expect:text=3 s$,back,wait:300,play,forget," + "wait:300,shot," * 200 + "expect:notext=No room for it$,expect:speaker,gaps:0",
         lambda r: not any(equal(s, calm.shots[2]) for s in r.shots) and all(any(db(s - calm.shots[i]) > 35 for s in r.shots) for i in (0, 3, 4)))
    test("without a song the slideshow shows all of them", "wait:3500," + there + f"play,{EACH}prev,wait:300,expect:text=3 s$,back,wait:300,play," + "wait:300,shot," * 200, lambda r: all(any(db(s - c) > 35 for s in r.shots) for c in calm.shots))
    test("it is the only photo", play("MP3") + there + "wait:5000," + says + "play,wait:9000,shot,expect:quiet,back,wait:3000,expect:screen=11,expect:speaker," + held, lambda r: db(r.shots[0] - calm.shots[2]) > 35 and 12 <= at(r) <= 19, lone)
    test("beside each other: the chosen one says it", play("Vorbis") + there + "next,wait:200,next,wait:9000,expect:text=No room for it$,play,wait:3000," + says + "play,wait:9000,shot,expect:quiet,back,wait:3000,expect:speaker,expect:screen=12",
         lambda r: equal(r.shots[0], calm.shots[2]))
    radio = "wait:3500,ladder:700," + "next,wait:120," * 4 + "expect:sel=4,play,wait:9000,expect:air=3,"
    leads = "back,wait:400,next,wait:200,play,wait:400,expect:screen=11," + PHOTOS + "expect:screen=12,"
    test("the radio leaves room for it", radio + leads + "play,wait:900,next,wait:300,next,wait:9000,expect:text=3 large$," + no_page + "wait:3000,shot,expect:air=3,expect:wired,gaps:0", lambda r: equal(r.shots[0], calm.shots[2]))
    test("so does one that is silent because the headphones are out, and may go on at any moment", radio + leads + "ladder:837,wait:900,expect:air=0,play,wait:900,next,wait:300,next,wait:9000,expect:text=3 large$," + no_page + "wait:3000,shot,expect:air=0,expect:quiet",
         lambda r: equal(r.shots[0], calm.shots[2]))
    test("not beside a recording: that never waits", radio + "m,wait:150,down,wait:150,play,wait:3000,expect:text=0:0," + leads + "play,wait:900,next,wait:300,next,wait:9000,expect:text=No room for it$,expect:text=Not while something is recorded$,"
         "expect:notext=Open$,shot,play,wait:900,shot,expect:wired,next,wait:9000,expect:text=4 last$,shot", lambda r: equal(*r.shots[:2]) and db(small(r.shots[2] - calm.shots[3])[34:126]) > 30)
    for seed in range(8):
        k = ("MP3", "Vorbis", "FLAC", "WAV")[seed % 4]
        test(f"any keys beside {k}, {seed + 1}", play(k) + there + "rand:700,wait:3000", SEED=seed + int(os.environ.get("SEED", 1)), REDRAW=1, KEYS="1,2,3,3,4,4,6,6,6,6,5,7,8,10")

    def judged(c):
        name, img, steps, judge, env = c
        r = Run(img, steps.rstrip(","), **env)
        return name, r.ok and bool(judge(r)), r.out
    with ThreadPoolExecutor(JOBS) as pool:
        for name, ok, out in pool.map(judged, [c for c in checks if any(o in c[0] for o in os.environ.get("ONLY", "").split("|"))]):
            check(name, ok, out)


FAILS_ONCE = {  # what is done until then, and afterwards
    "Photos opens": (START.removesuffix("play,wait:900,"), "play,"),
    "all are looked through": (START + "wait:3000,", "down," * 6),
    "one opens": (START + "wait:3000,", "play,"),
    "one opens at once": (START, "play,"),
    "the next one": (START + "wait:3000,play,wait:4000,", "next,"),
    "back to all of them": (START + "wait:3000,play,wait:4000,", "back,"),
}


def once(d):
    """A single reading that fails, one of the first 30 from there on, as it may happen with any card: in the end the display shows what it shows
    without that. The card has clusters of 32 KB: what is read in pieces of one sector is read twice before that counts as an error (disk_read())"""
    rnd, card, tree = random.Random(int(os.environ.get("SEED", 1))), d / "card", d / "tree/Photos"
    tree.mkdir(parents=True)
    for i in range(24):
        scene(*[(1000, 750), (750, 1000), (640, 480), (1200, 900)][i % 4], seed=i).save(tree / f"p{i:02}.jpg", quality=88)
    with open(card, "wb") as f:
        f.truncate(200 << 20)
    subprocess.run(["mkfs.fat", "-F", "16", "-s", "64", card], check=True, capture_output=True)
    subprocess.run(["mcopy", "-s", "-i", card, tree, "::/"], check=True, env=ENV)

    def runs_with(job):
        way, k = job
        before, then = FAILS_ONCE[way]
        r = Run(card, before + (f"once:{k}," if k else "") + then + "wait:9000,shot", SECTOR=300)
        return way, k, r.ok, r.out, r.shots[0] if r.ok else None

    jobs = [(way, k) for way in FAILS_ONCE for k in [0, *rnd.sample(range(1, 31), 5)]]
    with ThreadPoolExecutor(JOBS) as pool:
        for way, some in groupby(pool.map(runs_with, jobs), lambda x: x[0]):
            some = list(some)
            wrong = [f"the {k}th: {out[-300:] if not ok else 'another picture'}" for _, k, ok, out, shot in some if not ok or not some[0][2] or not equal(shot, some[0][4])]
            check(f"one reading fails: {way}", not wrong, "\n".join(wrong))


CHANGES = {  # of the wallpaper: what was done before, and with the first photo now; is there one from a computer, too?
    "another photo": ("play,wait:900,next,wait:2500," + WALL + "play,until:text=On$", "play,wait:2500," + WALL + "play,until:text=On$", False),
    "a photo instead of one from a computer": ("", "play,wait:2500," + WALL + "play,until:text=On$", True),
    "that from a computer once more": ("play,wait:2500," + WALL + "play,until:text=On$", "play,wait:2500," + WALL + "play,until:notext=On$", True),
}


def turned_by(shot):
    """By how many quarters to the right the photo on the display is turned, which is red at its upper left, then green, white and blue around its middle"""
    red = [r > 2 * max(g, b) for r, g, b in (shot[80 + y, 64 + x] for x, y in ((-20, -20), (20, -20), (20, 20), (-20, 20)))]
    return red.index(True) if sum(red) == 1 else None


def held(d):
    """In the system, with a sensor that answers as the real one does: the photo turns with the player, and the next one lies as this one did. Flat, askew or
    on its head changes nothing; nor does a sensor that has stopped answering, until it is back. Steps are counted meanwhile. If nobody wants them to be
    counted the sensor is awake only while Photos is open. Behind the shots: how the wallpaper lies"""
    def four(w, h, rough=0):
        im = Image.new("RGB", (w, h), "red")
        for box, c in ((w // 2, 0, w, h // 2), (0, 255, 0)), ((w // 2, h // 2, w, h), (255, 255, 255)), ((0, h // 2, w // 2, h), (0, 0, 255)):
            im.paste(c, box)
        if rough:  # as much to read as in one from a camera
            im = Image.blend(im, Image.effect_noise((w, h), rough).convert("RGB"), .25)
        im.save(d / f"{w}.jpg", quality=90)
        return d / f"{w}.jpg"
    frames = [Image.open(four(160, 120)).copy() for _ in range(3)]
    for i, im in enumerate(frames):
        im.putpixel((5 + i, 5), (0, 0, 0))
    frames[0].save(d / "moves.gif", save_all=True, append_images=frames[1:], duration=100, loop=0)
    img = storage(d, "held", [(four(320, 240), "/Photos/1.jpg"), (four(240, 320), "/Photos/2.jpg"), (d / "moves.gif", "/Photos/3.gif")])
    large = storage(d, "large", [(four(4000, 3000, 60), "/Photos/1.jpg")])
    opens, last = "play,wait:2500,shot,", "wait:1500,shot,"
    begin = START + opens
    no_sensor, uncounted, being_made = "a player without a sensor", "nobody wants the steps to be counted", "a large photo that is still being made"
    for name, steps, want in (
            ("the photo on show, and the next one", "hold:0," + begin + "hold:90,wait:300,shot," + last + "hold:-90," + last + "".join(f"hold:{x}," + last for x in ("flat", 45, 180, -50, 200))
             + "next," + last + "hold:0," + last + "prev," + last, [0, 0, 3, 1, 1, 1, 1, 1, 1, 1, 0, 0]),
            ("turned by hand it stays, until all of them are on show again", "hold:0," + begin + "down," + last + "hold:90," + last + "next," + last + "back,wait:900,play," + last, [0, 1, 1, 0, 3]),
            ("held on a side from the beginning it stays, until somebody holds the player upright", "hold:90," + begin + "hold:-90," + last + "hold:0," + last + "hold:90," + last, [0, 0, 0, 3]),
            ("the sensor stops answering, and comes back; and so with a wire that stays down", "hold:0," + begin + "hold:90," + last + "walk:gone,hold:0," + last + "walk:back," + last
             + "walk:held,hold:-90," + last + "walk:back," + last, [0, 3, 3, 0, 0, 1]),
            ("a GIF that moves, then the photo before it", "hold:0," + START + "next,next," + opens + "hold:90," + last + "hold:-90," + last + "prev," + last, [0, 3, 1, 1]),
            ("a slideshow", "hold:0," + begin + "play,wait:300,hold:90,wait:9000,shot,wait:5000,shot,hold:0,wait:5000,shot,", [0, 3, 3, 0]),
            ("among all of them, and upright again there", "hold:0," + begin + "back,wait:900,hold:90,wait:1200,play," + last + "back,wait:900,hold:0,wait:1200,play," + last, [0, 3, 0]),
            ("while it becomes the wallpaper, which stays as it was", "hold:0," + begin + WALL + "play,hold:90,until:text=On$,back,wait:900," + last, [0, 3, 0]),
            ("before it becomes the wallpaper, which stands upright all the same", "hold:0," + begin + "hold:90," + last + WALL + "play,until:text=On$,back,wait:900," + last, [0, 3, 3, 0]),
            ("before the next one becomes the wallpaper, turned by hand", "hold:0," + begin + "hold:-90," + last + "next,wait:1500,down," + last + WALL + "play,until:text=On$,back,wait:900," + last, [0, 1, 2, 2, 2]),
            (being_made, "hold:0," + START + "play,wait:500,hold:90,wait:3500,shot,", [3]),  # upright it would be there after 5 s, and turn then
            ("while somebody walks", "hold:0,walk:112," + begin + "hold:90," + last + "wait:60000,back,wait:300,hold:0," + last + "expect:steps>90,", [0, 3, 0]),
            (no_sensor, "hold:0," + begin + "hold:90," + last, [0, 0]),
            (uncounted, "walk:112,hold:0,wait:3500," + UNCOUNTED + "steps," + after("steps", "photos") + "play,wait:900,play,wait:2500,shot,steps,hold:90," + last + "hold:0," + last
             + "back,wait:500,back,wait:500,steps,", [0, 3, 0])):
        r = Run(large if name == being_made else img, steps, WALK=None if name == no_sensor else 1)
        wall = [np.asarray(Image.open(io.BytesIO(r.wall)).convert("RGB"), np.float32)] if r.wall else []
        are, sensor = [turned_by(s) for s in r.shots + wall], re.findall(r"ms: (\d+) steps.*there (\d), mode (\w\w)", r.out)
        ok = name != uncounted or ([x[1:] for x in sensor] == [("2", "9e"), ("3", "1c"), ("2", "9e")] and len({x[0] for x in sensor}) == 1)  # asleep, lent, asleep; and no step more
        check(f"held another way: {name}", r.ok and are == want and ok, f"{are}, not {want}; {sensor}; {r.out[-600:]}")


def cuts(d):
    """The power goes after any of the writes that change the wallpaper. When the player has started again, all of the one from before is there, or all of
    the new one, and no part of the storage belongs to two files. So many others are beside it that its two names lie in different sectors. And if that
    start has something to put in order, the power goes once more in the midst of that"""
    photos = [(d / f"{i}.jpg", f"/Photos/{i}.jpg") for i in (1, 2)]
    for i, (path, _) in enumerate(photos):
        scene(500 + 100 * i, 500, i).save(path, quality=85)
    Image.new("RGB", (128, 160), (20, 60, 20)).save(d / "wallpaper.bmp")
    (d / "a text").write_text("Nothing much\n")

    def runs(img, steps, **env):
        own = {"BUILTIN": img, "BUILTIN_WRITE": 0, "KEPT": f"{img}.kept"} if ".own" in img.name else {}
        r = sim("none" if own else img, steps, **own, **env)
        assert not r.returncode, r.stdout[-700:] + r.stderr[-700:]

    def style(img):  # what begins where
        v = fat.Volume(fat.opened(img))
        v.strict, v.longer = False, True
        return v, {e.path.removeprefix("/Style/"): e for e in v.tree() if e.path.startswith("/Style/wallpaper")}

    def copy(img, to, writes=()):  # as it is after these
        subprocess.run(["cp", "--sparse=always", img, to], check=True)
        with open(to, "r+b") as f:
            for at, b in writes:
                f.seek(at)
                f.write(b)
        return to

    def writes(img, steps):
        log = Path(f"{img}.log")
        log.unlink(missing_ok=True)
        runs(img, steps, BOTHLOG=log)
        b = log.read_bytes() if log.exists() else b""
        return [((int.from_bytes(b[i:i + 4], "little") & 0x7fffffff) * 512, b[i + 4:i + 516]) for i in range(0, len(b), 516)]

    def judged(img, walls):
        v, files = style(img)
        wrong = [w for w in v.check() if not re.match(r"free: |in use: |the two tables|\d+ clusters belong", w)]
        wall = v.read(files["wallpaper.bmp"]) if "wallpaper.bmp" in files else b""
        return wrong + ([f"a wallpaper of {len(wall)} bytes" if wall else "no wallpaper: " + ", ".join(files)] if wall not in walls else [])

    def cut(job):
        img, log, n, walls = job
        with tempfile.TemporaryDirectory(dir=d) as t:
            now = copy(img, Path(t) / img.name, log[:n])
            there = style(now)[1]
            begins = [e.start for e in there.values() if e.start]
            gone, two = "wallpaper.bmp" not in there, len(set(begins)) < len(begins)
            mended = writes(now, "wait:6000,expect:light")
            wrong = judged(now, walls)
            parts = range(1, len(mended)) if gone or two else ()
            some = random.Random(n).sample(parts, min(2, len(parts)))
            for m in some:
                copy(img, now, log[:n] + mended[:m])
                runs(now, "wait:6000,expect:light")
                wrong += [f"and {m} of {len(mended)} of the start: {w}" for w in judged(now, walls)]
            return n, wrong, gone, two, len(some)

    with ThreadPoolExecutor(JOBS) as pool:
        for name, (before, now, foreign) in CHANGES.items():
            for where, others in ("", 15), (".own", 14):
                files = photos + [(d / "a text", f"/Style/text {i:02}.txt") for i in range(others)] + [(d / "wallpaper.bmp", "/Style/wallpaper.bmp")] * foreign
                img = Path(f"{storage(d, f'{len(files)} {name}', files)}{where}")
                if before:
                    runs(img, START + before)
                old, done = style(img), copy(img, Path(f"{img}.done"))
                log = writes(done, START + now)
                new = style(done)
                walls = [v.read(files["wallpaper.bmp"]) for v, files in (old, new)]
                assert walls[0] != walls[1]
                some = [n for n in range(len(log) + 1) if n > len(log) - 24 or not n % 40]
                seen = list(pool.map(cut, [(img, log, n, walls) for n in some]))
                wrong = [f"after {x[0]} of {len(log)}: {'; '.join(x[1])}" for x in seen if x[1]]
                gone, two, again = (sum(x[i] for x in seen) for i in (2, 3, 4))
                check(f"the power goes: {name}{', in the player' if where else ''}; {len(seen)} times, {gone} without its name, {two} with two; once more {again} times",
                      not wrong and gone and two and again, "\n".join(wrong))


if __name__ == "__main__":
    what = sys.argv[1:] or ["pictures", "ways", "title", "grid", "damaged", "speed", "songs", "held", "once", "cuts", "program"]
    with tempfile.TemporaryDirectory() as t:
        for part in what:
            (Path(t) / part).mkdir()
            globals()[part](Path(t) / part)
    sys.exit(bad)
