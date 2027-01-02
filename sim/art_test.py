#!/usr/bin/env python3
"""The covers of folders, photos and songs (covers.c and the parts of coverart.h): pictures of every kind against the exact mean of their
pixels, songs of every kind with a picture inside, which picture counts, damaged ones, the file in which they are kept, and all of it in the
simulator while songs play. JOBS (4) at a time; ONLY=text: just those tests with that in their name."""
import base64
import io
import os
import random
import re
import shutil
import struct
import subprocess
from pathlib import Path

os.environ.setdefault("UBSAN_OPTIONS", "halt_on_error=1:print_stacktrace=1")  # else such errors are only written down

import numpy as np
from PIL import Image

import cards
import fat
import id3
import tagged
from cards import D, card, every, own, read, run, sh
from pictures import bmp, exif, jpeg, noise, png, scene, seen, wanted
from rows import ENTRY

ART = Path(__file__).resolve().parent / "art"
subprocess.run(["make", "-s", "-C", ART.parent, "art", "sim"], check=True)
ENV = cards.ENV
SEED = cards.SEED


# ---- the parts alone (art.c)

def cover(size, files, **env):
    """What they make of a folder with these files, name -> bytes: the pixels, or None = nothing; and what they say"""
    a = []
    for i, (name, b) in enumerate(files.items()):
        (D / f"f{i}").write_bytes(b)
        a.append(f"{name}={D / f'f{i}'}")
    out = D / "out.ppm"
    r = subprocess.run([ART, empty(), "show", out, str(size), *a], capture_output=True, text=True, env={**ENV, "SAY": "1", **{k: str(v) for k, v in env.items()}})
    assert r.returncode in (0, 11), (r.stdout + r.stderr)[-900:]
    return np.asarray(Image.open(out), np.float32) if not r.returncode else None, r.stdout


def empty():
    """a small card with nothing on it"""
    img = D / "empty.img"
    if not img.exists():
        sh("truncate", "-s", "64M", img)
        sh("mkfs.fat", "-F", "16", "-s", "8", img)
    return img


def compare(name, b, see, least=30, worst=15, sizes=(48, 96), **env):
    """b is a picture and `see` what it shows, or None: there must be no cover"""
    said = []
    for n in sizes:
        got, out = cover(n, {name: b}, SEED=SEED + n, **env)
        if see is None:
            assert got is None, "there is a cover"
            continue
        assert got is not None, f"no cover {n}: " + out
        d, w = noise(got, wanted(np.asarray(see), n))
        said.append(f"{n}: {d:.1f} dB, worst {w:.0f}")
        assert d >= least and w <= worst, " ".join(said) + f", of {least} dB and {worst}"
    return "; ".join(said)


JPEGS = {
    "500x500": lambda: jpeg(scene(500, 500)), "progressive": lambda: jpeg(scene(500, 500, 2), progressive=True), "1500x1500": lambda: jpeg(scene(1500, 1500, 3), 90),
    "1500x1500 progressive": lambda: jpeg(scene(1500, 1500, 4), 90, progressive=True), "3000x3000": lambda: jpeg(scene(3000, 3000, 5), 92),
    "grey": lambda: jpeg(scene(600, 600, 6).convert("L")), "grey progressive": lambda: jpeg(scene(640, 640, 7).convert("L"), progressive=True),
    "full colour": lambda: jpeg(scene(500, 500, 8), 95, subsampling=0), "half the colour": lambda: jpeg(scene(501, 499, 9), 80, subsampling=1),
    "wide": lambda: jpeg(scene(1200, 500, 10)), "tall": lambda: jpeg(scene(480, 1100, 11), progressive=True), "red, green and blue": lambda: jpeg(scene(400, 400, 12), keep_rgb=True),
    "with places to begin anew": lambda: jpeg(scene(700, 700, 13), restart_marker_blocks=7), "own tables": lambda: jpeg(scene(500, 500, 14), 60, optimize=True),
    "poor": lambda: jpeg(scene(500, 500, 15), 15), "turned right": lambda: jpeg(scene(800, 600, 16), exif=exif(6)), "turned left and mirrored": lambda: jpeg(scene(800, 600, 17), exif=exif(5)),
    "upside down": lambda: jpeg(scene(600, 800, 18), exif=exif(3)), "from a camera": lambda: camera(scene(4000, 3000, 19)),
}


def camera(im): return jpeg(im, 90, exif=exif(1, jpeg(im.resize((160, 120), Image.LANCZOS), 85)))


def jpegs(name):
    b = JPEGS[name]()
    return compare("Cover.JPG", b, seen(b))


def small_ones(*sizes):
    """No larger than the cover, or hardly. Where one pixel becomes many the edges are hard. Other programs smooth the colours, if there are
    fewer of them; and of a progressive one the last corrections are left out, which can be seen if it is as small as this."""
    n = 0
    for w, h in sizes:
        im = scene(w, h, w)
        for kind in dict(subsampling=0), dict(subsampling=0, progressive=True), dict(subsampling=2):
            b = jpeg(im, 93, **kind)
            compare("cover.jpg", b, seen(b), *((24, 40) if len(kind) + kind["subsampling"] == 1 else (21, 50) if w > 40 else (12, 140)))
        compare("cover.png", *png(im), 24, 40)
        compare("cover.bmp", bmp(im), im, 24, 40)
        n += 10
    return f"{n} pictures"


def third_size():
    """72 pixels each way, as below two films: whatever makes the cover"""
    im, said = scene(500, 400, 21), []
    b = jpeg(im)
    for name, x, see in ("cover.jpg", b, seen(b)), ("cover.png", *png(im)), ("cover.bmp", bmp(im), im):
        got, out = cover(72, {name: x, "a.mp3": b"\xff\xfb" * 900}, SONG="a.mp3")
        assert got is not None and got.shape[:2] == (72, 72), name + out
        d, w = noise(got, wanted(np.asarray(see), 72))
        said.append(f"{name}: {d:.1f} dB, worst {w:.0f}")
        assert d >= 30 and w <= 15, " ".join(said)
    return "; ".join(said)


def none_at_all():
    """What is no picture, or none that is made here: the tile stays as it is, however they are called"""
    im = scene(300, 300)
    b, p = jpeg(im), png(im)[0]
    cmyk = io.BytesIO()
    im.convert("CMYK").save(cmyk, "JPEG")
    odd = {"cmyk.jpg": cmyk.getvalue(), "empty.jpg": b"", "one.jpg": b"\xff", "text.jpg": b"a cover" * 900, "start.jpg": b[:2], "head.jpg": b[:400], "half.jpg": b[:len(b) // 2],
           "zeros.jpg": bytes(100000), "12.jpg": b.replace(b"\xff\xc0\0\x11\x08", b"\xff\xc0\0\x11\x0c"), "arithmetic.jpg": b.replace(b"\xff\xc0", b"\xff\xc9"),
           "no-size.jpg": re.sub(rb"(\xff\xc0\0\x11\x08)....", rb"\1\0\0\0\0", b, flags=re.S), "line.jpg": jpeg(scene(2000, 8)), "half.png": p[:len(p) // 2], "head.png": p[:40],
           "size.png": p[:16] + b"\0\1\0\0\0\1\0\0" + p[24:], "kind.png": p[:25] + b"\5" + p[26:], "line.png": png(scene(8, 2000))[0], "wide.png": png(scene(13817, 100).convert("RGB"), 0, 8)[0],
           "head.bmp": bmp(im)[:60], "half.bmp": bmp(im)[:100000], "bits.bmp": bmp(im)[:28] + b"\x08" + bmp(im)[29:], "gif.png": b"GIF89a" + bytes(500)}
    for name, x in odd.items():
        try:
            compare("cover." + name[-3:], x, None, sizes=(48,))
        except AssertionError as e:
            raise AssertionError(f"{name}: {e}") from None
    return f"{len(odd)} files"


def much_in_exif():
    """What a camera wrote is damaged, and speaks of 65,535 entries: they are not all looked at, which would hold up the player"""
    b, head = jpeg(scene(500, 500)), b"Exif\0\0II" + struct.pack("<HIH", 42, 8, 65535) + bytes(50)
    return compare("cover.jpg", b[:2] + b"\xff\xe1" + struct.pack(">H", len(head) + 2) + head + b[2:] + bytes(3 << 20), seen(b))


def tables_at_a_border():
    """A file is read 4 KB at a time, and the tables of a JPEG anew whenever somebody has drawn meanwhile. If they lie across such a border, both pieces are
    needed for that, but each of them only once: in one of ten pictures they do"""
    pic, reads, want = jpeg(scene(400, 400, 5), 80), [], None
    first, data = pic.index(b"\xff\xc4"), pic.index(b"\xff\xda")
    for before in [-2048, *range(0, data - first, 40)]:  # so many bytes of them lie in front of the border; at the beginning all are far behind one
        n = 8192 - before - first - 4
        got, out = cover(48, {"cover.jpg": pic[:2] + b"\xff\xfe" + struct.pack(">H", n + 2) + bytes(n) + pic[2:]}, DRAWN=1, SEED=SEED)
        want = got if want is None else want
        assert np.array_equal(got, want), f"another picture with {before} of them"
        reads.append(int(re.search(r"(\d+) reads", out)[1]))
    assert max(reads) < 1.7 * reads[0], reads
    return f"{reads[0]} to {max(reads)} readings"


def broken_off():
    """As a download that ended early: nearly all of it is there, and so is the cover"""
    for b, name in (jpeg(scene(500, 500)), "cover.jpg"), (png(scene(500, 500))[0], "cover.png"):
        got, out = cover(48, {name: b[:len(b) * 97 // 100]})
        assert got is not None, name + out
        assert noise(got[:40], wanted(np.asarray(scene(500, 500)), 48)[:, :40])[0] > 28, name


def never_written():
    """As from a card that was pulled out while it was copied: behind its first part is what an erased card has. All that is not gone through"""
    b = jpeg(scene(500, 500))
    got, out = cover(48, {"cover.jpg": b[:len(b) * 97 // 100] + b"\xff" * (3 << 20)})
    sectors = int(re.search(r"(\d+) sectors", out)[1])
    assert got is not None and noise(got[:40], wanted(np.asarray(scene(500, 500)), 48)[:, :40])[0] > 28, out
    assert sectors < len(b) // 512 + 200, f"{sectors} sectors read"
    return f"{sectors} sectors read"


def large():
    """20 MB in a single picture"""
    noise_ = Image.fromarray(np.random.default_rng(1).integers(0, 256, (3500, 3500, 3), np.uint8))
    b = jpeg(Image.blend(scene(3500, 3500, 5), noise_, .5), 96, subsampling=0)
    assert len(b) > 20 << 20, len(b)
    return f"{len(b) >> 20} MB; " + compare("folder.jpeg", b, seen(b), 30, sizes=(48,))


PNGS = {f"kind {k}, {b} bits": dict(kind=k, bits=b) for k, all_ in ((2, (8, 16)), (6, (8, 16)), (0, (1, 2, 4, 8, 16)), (4, (8, 16)), (3, (1, 2, 4, 8))) for b in all_}


def pngs(name):
    k = PNGS[name]
    im, said = scene(420, 420, len(name)), []
    for size, how in ((420, 420), {}), ((421, 300), dict(laced=1)), ((160, 420), dict(level=1, idat=77)):
        said.append(compare("cover.png", *png(im.resize(size, Image.LANCZOS), **k, **how), sizes=(48,)))
    return "; ".join(said)


def widest_png():
    """Its rows just fit into the memory there is for one of them. One pixel more is in none_at_all()"""
    im = scene(13816, 200)
    return compare("cover.png", png(im.convert("RGB"), 0, 8)[0], im.convert("L").convert("RGB"), sizes=(48,))


def packed_pngs():
    """Every way to pack one, and those of other programs"""
    im = scene(300, 300, 4)
    for how in [dict(how=i) for i in range(5)] + [dict(strategy=i) for i in (1, 2, 3, 4)] + [dict(level=0), dict(level=9, idat=1 << 30), dict(window=9), dict(kind=3, clear=True),
                dict(before=b"".join(bytes([0, 0, 0, i]) + b"tEXt" + bytes(i + 4) for i in range(200)))]:
        compare("album.png", *png(im, **how), sizes=(48,))
    b = png(im)[0]  # and in front of it many blocks with nothing in them, which are not to hold up the player: 5 bytes each, or 10 bits
    at, n = b.index(b"IDAT") - 4, b.index(b"IDAT") + 6
    size = struct.unpack(">I", b[at:at + 4])[0]
    for none in b"\0\0\0\xff\xff" * 50000, np.packbits(np.tile(np.array([0, 1] + [0] * 8, np.uint8), 40000), bitorder="little").tobytes():
        compare("cover.png", b[:at] + struct.pack(">I", size + len(none)) + b[at + 4:n] + none + b[n:], im, sizes=(48,))
    im.save(D / "a.png")
    big = scene(1500, 1500, 9)
    b = io.BytesIO()
    big.save(b, "PNG")
    compare("cover.png", b.getvalue(), big)
    for i, a in enumerate((["-pix_fmt", "rgb48be"], ["-flags", "+ildct"], ["-pix_fmt", "rgba"], ["-pred", "mixed"], ["-pix_fmt", "gray"])):
        sh("ffmpeg", "-v", "error", "-y", "-i", D / "a.png", *a, D / "b.png")
        compare("front.png", (D / "b.png").read_bytes(), im.convert("L").convert("RGB") if "gray" in a else im, 28, 24, sizes=(48,))


def bmps():
    im = scene(500, 420, 3)
    for b in bmp(im), bmp(im, 32), bmp(im, down=True), bmp(im, 32, True):
        compare("cover.bmp", b, im)
    small = scene(96, 96, 4)
    return compare("cover.bmp", bmp(small), small)


def flat_colours():
    """Stripes of two plain colours, so that each block has both. All three of red, green and blue differ, and it adds up to nothing."""
    for pair in ((235, 124, 4), (181, 50, 151)), ((191, 53, 25), (58, 113, 98)), ((243, 102, 17), (9, 221, 129)), ((0, 83, 218), (242, 37, 14)):
        im = Image.fromarray(np.asarray(pair, np.uint8)[np.arange(96) // 2 % 2][None].repeat(96, 0))
        said = compare("cover.bmp", bmp(im), im, sizes=(96,))
    return said


# ---- the picture inside a song: it has to be found, and then the cover is the same as from a file of its own

def apic(pic, kind=3, version=3, words=b"\0", text=0, mime=b"image/jpeg"):
    """what is in the frame of an ID3 tag that has the picture"""
    return bytes([text]) + (mime[-3:].upper().replace(b"PEG", b"JPG") if version == 2 else mime + b"\0") + bytes([kind]) + words + pic


def block(pic, kind=3, mime=b"image/jpeg", words=b"front"):
    """as FLAC has it"""
    return struct.pack(">II", kind, len(mime)) + mime + struct.pack(">I", len(words)) + words + struct.pack(">IIII", 0, 0, 24, 0) + struct.pack(">I", len(pic)) + pic


def wm(pic, kind=3): return bytes([kind]) + struct.pack("<I", len(pic)) + tagged.wide("image/jpeg\0") + tagged.wide("front\0") + pic


def ogg(pic, words=b"front", more=("comment=behind it",), **k):
    return tagged.ogg({"title": "Song"}, bytes(9000), more=["METADATA_BLOCK_PICTURE=" + base64.b64encode(block(pic, words=words)).decode(), *more], **k)


def with_ffmpeg(pic, *how, ext, secs=2):
    (D / "in.jpg").write_bytes(pic)
    out = D / f"out.{ext}"
    sh("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=d={secs}:r=44100", "-i", D / "in.jpg", "-map", "0", "-map", "1", "-c:v", "copy", "-disposition:v", "attached_pic",
       "-metadata", "title=A song", *how, out)
    return out.read_bytes()


def with_metaflac(pic):
    sh("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=d=2:r=44100", D / "m.flac")
    (D / "in.jpg").write_bytes(pic)
    sh("metaflac", f"--import-picture-from=3||Front||{D / 'in.jpg'}", D / "m.flac")
    return (D / "m.flac").read_bytes()


T = id3.utf16("A song")
back = jpeg(scene(300, 300, 77))
SONGS = {
    "ffmpeg, mp3, ID3v2.3": lambda p: with_ffmpeg(p, "-id3v2_version", "3", ext="mp3"), "ffmpeg, mp3, ID3v2.4": lambda p: with_ffmpeg(p, "-id3v2_version", "4", ext="mp3"),
    "ffmpeg, m4a": lambda p: with_ffmpeg(p, ext="m4a"), "ffmpeg, m4a, in front": lambda p: with_ffmpeg(p, "-movflags", "+faststart", ext="m4a"),
    "ffmpeg, flac": lambda p: with_ffmpeg(p, ext="flac"), "metaflac": with_metaflac,
    "ID3v2.2": lambda p: id3.tag(2, "TT2", T, "PIC", apic(p, version=2)), "ID3v2.3, words in two bytes": lambda p: id3.tag(3, "TIT2", T, "APIC", apic(p, text=1, words=b"\xff\xfef\0r\0\0\0")),
    "ID3v2.3 with zeros": lambda p: id3.tag(3, "TIT2", T, "APIC", apic(p), zeros=True), "ID3v2.2 with zeros": lambda p: id3.tag(2, "TT2", T, "PIC", apic(p, version=2), zeros=True),
    "ID3v2.4 with zeros": lambda p: id3.tag(4, "TIT2", T, "APIC", apic(p), zeros=True), "ID3v2.4, its length again": lambda p: id3.tag(4, "APIC", id3.size7(len(apic(p))) + apic(p), bits=1),
    "ID3v2.4 with lengths as in 2.3": lambda p: id3.tag(4, "TIT2", T, "APIC", apic(p), "TALB", T, plain=True), "ID3v2.4, more about the tag": lambda p: id3.tag(4, "APIC", apic(p), more=b"\0\0\0\x06\1\0"),
    "ID3v2.3, more about the tag": lambda p: id3.tag(3, "APIC", apic(p), more=b"\0\0\0\x06" + bytes(6)), "the front after the back": lambda p: id3.tag(3, "APIC", apic(back, 4), "TIT2", T, "APIC", apic(p), "APIC", apic(back, 0)),
    "only the singer": lambda p: id3.tag(3, "APIC", apic(p, 8)), "behind much text": lambda p: id3.tag(3, *["TXXX", b"\0a\0" + b"text " * 200] * 60, "APIC", apic(p), pad=20000),
    "two tags": lambda p: id3.tag(3, "TIT2", T) + id3.tag(4, "APIC", apic(p)), "a wrong kind of picture": lambda p: id3.tag(3, "APIC", apic(p, mime=b"image/png")),
    "FLAC, the back first": lambda p: tagged.flac({}, b"", more=()).replace(b"fLaC", b"fLaC" + b"".join(bytes([6]) + len(b).to_bytes(3, "big") + b for b in (block(back, 4), block(p))), 1),
    "MPEG-4": lambda p: tagged.m4a({"title": "Song"}, cover=p), "MPEG-4, at the end": lambda p: tagged.m4a({"title": "Song"}, bytes(300000), first=False, cover=p),
    "MPEG-4, a long box": lambda p: tagged.m4a({"title": "Song"}, bytes(3000), first=False, cover=p, long=True), "MPEG-4 of QuickTime": lambda p: tagged.m4a({"title": "Song"}, cover=p, meta=tagged.box),
    "WMA": lambda p: tagged.wma({"title": "Song", "album": "Album"}, cover=wm(p)), "WMA, in the other list": lambda p: wma_library(p),
    "APE": lambda p: b"MAC " + bytes(3000) + tagged.ape({"title": "Song"}, cover=b"front.jpg\0" + p), "APE and ID3v1": lambda p: b"MAC " + bytes(3000) + tagged.ape({"title": "Song"}, cover=b"front.jpg\0" + p) + tagged.id3v1("Song"),
    "MP3 with an APE tag": lambda p: b"\xff\xfb\x90\0" * 900 + tagged.ape({"title": "Song"}, cover=b"front.jpg\0" + p, header=False),
    "Ogg": ogg, "Ogg, short pages": lambda p: ogg(p, page=3 * 255), "Ogg, long pages": lambda p: ogg(p, page=255 * 255),
    "WAV": lambda p: tagged.wav({"title": "Song"}, tag=id3.tag(3, "APIC", apic(p))), "AAC with an ID3 tag": lambda p: id3.tag(4, "APIC", apic(p)) + b"\xff\xf1" + bytes(900),
}


def wma_library(p):
    """where programs put what is too long for the usual list"""
    name = tagged.wide("WM/Picture\0")
    item = struct.pack("<HHHHI", 0, 0, len(name), 1, len(wm(p))) + name + wm(p)
    more = bytes.fromhex("941c23449894d149a1411d134e457054") + struct.pack("<QH", 26 + len(item), 1) + item
    head = bytes.fromhex("b503bf5f2ea9cf118ee300c00c205365") + struct.pack("<Q", 46 + len(more)) + bytes(18) + struct.pack("<I", len(more)) + more
    return tagged.wma({"title": "Song"}, first=[head])


def songs(name):
    pic = jpeg(scene(400, 400, 5), 80, progressive=len(name) % 2)
    want, _ = cover(48, {"cover.jpg": pic})
    for drawn in 0, 4:  # and the same if others draw in between: then all that was read has gone
        got, out = cover(48, {"01 A song.xyz": SONGS[name](pic)}, DRAWN=drawn, SEED=SEED)
        assert got is not None, out
        assert np.array_equal(got, want), "another picture: %.0f dB" % noise(got, want[None])[0]
    return re.search(r"\d+ ms, \d+ reads", out)[0]


def ends_of_ogg():
    """The letters end anywhere in a piece of 64, with the page or before it, with something behind them or not"""
    pic, n = jpeg(scene(120, 120, 5), 80), 0
    want, _ = cover(48, {"cover.jpg": pic})
    for i in range(0, 99, 3):
        for more in (), ("a=b",), ("comment=" + "behind it " * 30,):
            got, out = cover(48, {"a.ogg": ogg(pic, b"x" * i, more, page=(255, 510, 4080)[i % 9 // 3])}, DRAWN=i % 2 * 5)
            assert got is not None and np.array_equal(got, want), (i, more, out)
            n += 1
    return f"{n} files"


def songs_broken_off():
    """Songs of every kind that were not copied to their end: it is over in the middle of their picture, or before that"""
    pic = jpeg(scene(120, 120, 5), 80)
    for name, make in SONGS.items():
        b = make(pic)
        first, last = max(0, b.find(pic[:9])), b.rfind(pic[-9:]) + 9  # Ogg has it in letters
        for n in [k * len(b) // 5 for k in range(1, 5)] + ([(first + last) // 2, last - 1] if first and last > first else []):
            try:
                cover(48, {"a.xyz": b[:n]})
            except AssertionError as e:
                raise AssertionError(f"{name}, {n} of {len(b)} bytes: {e}") from None
    return f"{len(SONGS)} kinds"


def far_apart():
    """Songs in which a thousand things lie far from each other, before a picture or without one: they are not all looked at, which would hold up the player"""
    pic = jpeg(scene(120, 120, 5), 80)
    def part(kind, b): return kind + struct.pack(">I", len(b)) + b"\0\0" + b
    def box(kind, b): return struct.pack(">I", len(b) + 8) + kind + b
    def tag(n):
        b = part(b"COMM", b"\0eng\0" + b"x" * 9000) * n + part(b"APIC", apic(pic))
        return b"ID3\3\0\0" + bytes(len(b) >> k & 127 for k in (21, 14, 7, 0)) + b + tone()
    for name, b in (("ID3", tag(1000)), ("MPEG-4", box(b"ftyp", b"M4A \0\0\0\0") + (box(b"moof", bytes(9)) + box(b"mdat", bytes(9000))) * 1000), ("FLAC", b"fLaC" + (struct.pack(">I", 1 << 24 | 9000) + bytes(9000)) * 1000)):
        assert cover(48, {"a.xyz": b})[0] is None, name
    got, out = cover(48, {"a.xyz": tag(8)})  # but this much
    assert got is not None and np.array_equal(got, cover(48, {"cover.jpg": pic})[0]), out


def sizes_that_cannot_be():
    """A photo and the small picture in it say that they have thousands of millions of pixels"""
    b = camera(scene(1300, 950, 2))
    first = b.index(b"\xff\xc0", 4)
    second = b.index(b"\xff\xc0", first + 2)
    for sizes in ((65535, 65000), (65535, 40000)), ((65535, 65000), (65535, 65000)), ((65000, 65535), (40000, 65535)), ((65535, 1), (65535, 60000)), ((65535, 20), (65535, 1)):
        x = bytearray(b)
        for at, (w, h) in zip((second, first), sizes):
            x[at + 5:at + 9] = struct.pack(">HH", h, w)
        for size in 48, 96:
            cover(size, {"cover.jpg": bytes(x)})


def damaged(n):
    """Pictures and songs of every kind, damaged in every way: it always comes to an end, no step takes long, and nothing beyond its memory is touched"""
    small, im, files = jpeg(scene(90, 80, 5), 80), scene(150, 140, 4), []
    kinds = [("cover.jpg", jpeg(im, 85, progressive=i)) for i in (False, True)] + [("cover.bmp", bmp(im)), ("cover.bmp", bmp(im, 32, True))]
    kinds += [("cover.jpg", b) for b in (camera(scene(1300, 950, 2)), camera(scene(950, 1300, 2)), jpeg(im, exif=exif(6)), jpeg(im, 70, restart_marker_blocks=3), jpeg(im, keep_rgb=True),
              jpeg(im, 95, subsampling=0), jpeg(im.convert("L"), progressive=True), jpeg(scene(30, 40), subsampling=0))]
    kinds += [("cover.png", png(scene(90 + i, 80, i), **k, **dict(laced=1) if i % 3 == 0 else {})[0]) for i, k in enumerate(PNGS.values())] + [("cover.png", png(im, how=i, idat=700)[0]) for i in range(5)]
    kinds += [("01 a.xyz", make(small)) for make in SONGS.values()]
    kinds += [("01 a.xyz", SONGS[name](png(scene(60, 50))[0])) for name in ("ID3v2.3", "ID3v2.4 with zeros", "Ogg", "Ogg, short pages", "FLAC, the back first") if name in SONGS]
    for i, (name, b) in enumerate(kinds):
        (D / f"d{i}").write_bytes(b)
        files.append(f"{name}={D / f'd{i}'}")
    r = subprocess.run([ART, empty(), "damage", "400", str(SEED * 100000 + n * 1000), "96" if n % 2 else "48", *files], capture_output=True, text=True, env=ENV, timeout=900)
    rounds, said = [], []
    for line in (r.stdout + r.stderr).splitlines():
        (rounds if re.match(r"\d+ (cover|01 a)\.", line) else said).append(line)
    assert not r.returncode, f"round {rounds[-1:]}: " + " ".join(said)[:900]
    return " ".join(said).strip()


def png_in_songs():
    pic, see = png(scene(300, 300, 6))
    for b in id3.tag(3, "APIC", apic(pic, mime=b"image/png")), id3.tag(3, "APIC", apic(pic, mime=b"image/png"), zeros=True), tagged.m4a({}, cover=pic), ogg(pic), tagged.flac({}, cover=block(pic, mime=b"image/png")):
        compare("a.mp3", b, see, sizes=(48,))


# ---- which picture it is

FLAT = {c: np.array(v) for c, v in dict(red=(220, 30, 40), green=(30, 190, 60), blue=(40, 60, 230), yellow=(230, 220, 40), white=(245, 245, 245), black=(10, 10, 10)).items()}


def flat(c, kind="jpeg"):
    im = Image.new("RGB", (120, 120), tuple(int(v) for v in FLAT[c]))
    return jpeg(im) if kind == "jpeg" else bmp(im) if kind == "bmp" else png(im)[0]


def of(c): return id3.tag(3, "TIT2", T, "APIC", apic(flat(c)))


def which(files, **env):
    """the colour of the cover; "" = there is none"""
    got, _ = cover(48, files, **env)
    return min(FLAT, key=lambda c: np.abs(FLAT[c] - got.mean((0, 1))).sum()) if got is not None else ""


ORDER = {
    "names": [("red", {"front.jpg": flat("blue"), "cover.jpg": flat("green"), "cover.bmp": flat("red", "bmp"), "a.mp3": of("white")}), ("green", {"front.jpg": flat("blue"), "Cover.JPG": flat("green"), "a.mp3": of("white")}),
              ("blue", {"front.jpg": flat("yellow"), "FOLDER.JPEG": flat("blue")}), ("yellow", {"Album.jpeg": flat("white"), "Front.Jpg": flat("yellow")}), ("white", {"a.mp3": of("red"), "album.jpg": flat("white")}),
              ("red", {"other.jpg": flat("blue"), "covers.jpg": flat("green"), "a.mp3": of("red")}), ("green", {"cover.png": flat("green", "png"), "a.mp3": of("red")}), ("blue", {"cover.png": flat("green", "png"), "folder.jpg": flat("blue")})],
    "songs": [("red", {"b.mp3": of("blue"), "a.mp3": of("red"), "c.mp3": of("green")}), ("blue", {"a.mp3": b"\xff\xfb" * 900, "c.mp3": of("blue")}),
              ("", {"a.mp3": b"\xff\xfb" * 900, "b.mp3": id3.tag(3, "TIT2", T), "c.txt": b"text"}), ("red", {"._a.mp3": of("green"), ".cover.jpg": flat("blue"), "b.mp3": of("red")}), ("", {}), ("", {"empty.mp3": b""})],
    "damaged": [("green", {"cover.jpg": flat("red")[:300], "folder.jpg": flat("green"), "a.mp3": of("blue")}), ("blue", {"cover.jpg": b"", "a.mp3": of("blue")}), ("yellow", {"a.mp3": of("blue")[:900], "b.mp3": of("yellow")})],
    "folders": [("red", {"x/a.mp3": of("red"), "y/a.mp3": of("blue")}), ("blue", {"b/a.mp3": of("blue"), "a/a.mp3": b"\xff\xfb" * 900}), ("green", {"x/y/a.mp3": of("green")}), ("red", {"x/cover.jpg": flat("green"), "a.mp3": of("red")}),
                ("", {"1/2/3/a.mp3": of("green")}), ("white", {"CD 1/a.mp3": of("blue"), "CD 1/cover.jpg": flat("white"), "CD 2/a.mp3": of("red")}), ("yellow", {"scans/back.jpg": flat("red"), "disc/a.mp3": of("yellow")})],
}
PHOTOS = [("red", {"b.jpg": flat("blue"), "a.jpg": flat("red")}), ("green", {"b.jpg": flat("blue"), "a.bmp": flat("green", "bmp")}), ("blue", {"a.gif": b"GIF89a", "b.JPG": flat("blue")}), ("yellow", {"x/a.jpg": flat("yellow"), "y/a.jpg": flat("red")}),
          ("white", {"x/a.txt": b"text", "y/a.jpg": flat("white")}), ("blue", {"a.jpg": b"no photo", "b.jpg": flat("blue")}), ("", {"a.txt": b"text"})]
THIS_SONG = [("red", {"a.mp3": of("blue"), "b.mp3": of("red"), "cover.jpg": flat("green")}), ("green", {"a.mp3": of("blue"), "b.mp3": b"\xff\xfb" * 900, "cover.jpg": flat("green")}), ("", {"a.mp3": of("blue"), "b.mp3": b"\xff\xfb" * 900})]


def order(what):
    for i, (want, files) in enumerate(ORDER[what]):
        # each file into the folder A of its own, also those in folders in it
        got = which({n if "/" not in n else "A/" + n: b for n, b in files.items()})
        assert got == want, f"{i}: {got or 'nothing'}, not {want or 'nothing'}: {list(files)}"


def order_of_photos():
    for i, (want, files) in enumerate(PHOTOS):
        got = which({n if "/" not in n else "A/" + n: b for n, b in files.items()}, PHOTOS=1)
        assert got == want, f"{i}: {got or 'nothing'}, not {want or 'nothing'}: {list(files)}"


def order_of_a_song():
    for i, (want, files) in enumerate(THIS_SONG):
        got = which(files, SONG="b.mp3")
        assert got == want, f"{i}: {got or 'nothing'}, not {want or 'nothing'}: {list(files)}"


# ---- the whole system

ALONE = slice(21, 117), slice(16, 112)  # the large picture of the only folder


def place(i, n, top, bar=True):
    """where folder i of n has its picture, if `top` is the first in sight: two folders lie one below the other, in Music above the bar, and so wide is also the last of an odd number"""
    return (9, 24 + 58 * i if bar else 29 + 69 * i) if n < 3 else (9 + 62 * (i % 2), 24 + 35 * (i - i % 2 - top) + 6 * (i == n - 1 and not i % 2))




def tone(secs=3):
    """a song without a tag"""
    b = cards.song(1, secs)
    return b[10 + (b[8] << 7 | b[9]):]


def albums(kinds, first=0):
    """A folder for each of these: the files, and what its tile ought to show, None = the sign"""
    files, want = {}, []
    for i, kind in enumerate(kinds):
        im, at = scene(400 + 37 * (i % 5), 400 + 23 * (i % 3), 100 + first + i), f"/Music/{first + i:02} {kind}"
        b = jpeg(im, 88, progressive=i % 2 == 0)
        see, names = seen(b), {"a song.mp3": tone()}
        if kind == "none":
            see = None
        elif kind.endswith("png"):
            b, see = png(im)
            names[kind] = b
        elif kind.endswith("bmp"):
            see = np.asarray(im.resize((96, 96), Image.LANCZOS))
            names[kind] = bmp(Image.fromarray(see)) + bytes(first + i)  # they would all be of the same size
        elif "." in kind:
            names[kind] = b
        elif kind == "folders":
            names = {"CD 1/a song.mp3": id3.tag(3, "TIT2", T, "APIC", apic(b)) + tone(), "CD 2/a song.mp3": tone()}
        else:
            make = dict(mp3=lambda: id3.tag(3, "TIT2", T, "APIC", apic(b)) + tone(), flac=lambda: tagged.flac({"title": "Song"}, cover=block(b)), m4a=lambda: tagged.m4a({"title": "Song"}, cover=b),
                        wma=lambda: tagged.wma({"title": "Song"}, cover=wm(b)), ogg=lambda: ogg(b), ape=lambda: b"MAC " + bytes(3000) + tagged.ape({"title": "Song"}, cover=b"x.jpg\0" + b))
            names = {f"01 song.{kind}": make[kind]()}
        files |= {f"{at}/{n}": c for n, c in names.items()}
        want.append(None if see is None else wanted(np.asarray(see), 48))
    return files, want


def browse(n, name, each="until:covers,", start="wait:3500,play,"):
    """The way through n folders, and the pictures that are taken on it: file, the first of the four in it"""
    s, shots = start + each + f"shot:{D / name}.0,", [(D / f"{name}.0", 0)]
    for r in range(3, (n + 1) // 2 + 2, 2):  # two rows are in sight; r: the one below, where the highlight is
        low = min(r, (n + 1) // 2 - 1)
        s += "down,wait:120," * (low - max(1, shots[-1][1] // 2 + 1) + (len(shots) == 1)) + each + f"shot:{D / name}.{r},"
        shots.append((D / f"{name}.{r}", 2 * low - 2))
    return s, shots


def tile(shot, i, n, top, bar=True):
    x, y = place(i, n, top, bar)
    return np.asarray(Image.open(shot), np.float32)[y:y + 48, x:x + 48]


def what(t):
    """a cover, a sign (even in the light and with the artwork behind it that is one colour, brighter and darker), or nothing"""
    n = len(np.unique(t[3:-3, 3:-3].reshape(-1, 3).astype(int) >> 5, axis=0))
    return "cover" if n > 57 else "sign" if n > 3 else "plain"  # seen: signs up to 51, covers from 64 on


GONE = object()  # somebody has deleted something in that folder: whatever it shows


def right(shots, want, partly=False, least=26, bar=True):
    """each tile shows what it ought to (or still its sign: partly); the corners are round, and with two storages there is a sign on it"""
    worst, there = 99, 0
    for shot, first in shots:
        for k in range(min(4, len(want) - first)):
            w, i = want[first + k], first + k
            if w is GONE:
                continue
            t = tile(shot, i, len(want), first, bar)
            is_ = what(t)
            assert is_ == ("sign" if w is None else "cover") or (partly and is_ == "sign"), f"folder {i}: {is_}"
            there += is_ == "cover"
            if w is not None and is_ == "cover":
                # partly: the picture may have been taken while it came, from above
                worst = min(worst, d := max(noise(t[4:n, 4:28], w[:, 4:n, 4:28])[0] for n in (range(44, 11, -4) if partly else (44,))))
                assert d > least, f"folder {i}: {d:.0f} dB"
    return f"{there} covers, {worst:.0f} dB"


def same(shots, others, n, bar=True):
    """the covers are exactly the same (around them the highlight may still be moving)"""
    for (a, first), (b, _) in zip(shots, others):
        for k in range(min(4, n - first)):
            old, new = tile(a, first + k, n, first, bar), tile(b, first + k, n, first, bar)
            assert np.array_equal(old[3:-3, 3:-3], new[3:-3, 3:-3]), f"folder {first + k} is not the same: {what(new)}"


KINDS = "cover.jpg folder.jpg Cover.png cover.bmp none mp3 flac m4a wma ogg ape folders FOLDER.JPEG front.jpg album.png none".split()


def times(out): return [int(t) for t in re.findall(r"^covers: (\d+) ms", out, re.M)]


def storages(kind):
    """Every kind of cover on every kind of storage: all are shown, after a restart at once and exactly the same; and nothing is written where nothing may be"""
    files, want = albums(KINDS)
    img, env = D / "card.img", {}
    if kind in ("exfat", "fat32", "fat16"):
        card(img, files, kind, 280 if kind == "fat32" else 100)
    else:
        own(img, {"1:" + n: b for n, b in files.items()}, 100)
        env = dict(BUILTIN=img, **({"BUILTIN_WRITE": 0} if kind == "writable" else {}))
    before = img.read_bytes() if kind == "only read" else b""
    steps, shots = browse(len(want), "first")
    first = run("none" if env else img, steps + "wait:3000,gaps:0", REDRAW=1, **env)
    said = right(shots, want)
    steps, again = browse(len(want), "again", "until:covers," if kind == "only read" else "wait:30,")
    run("none" if env else img, steps + "gaps:0", REDRAW=1, **env)
    same(shots, again, len(want))
    if kind == "only read":
        assert img.read_bytes() == before, "something was written"
    else:
        v = fat.Volume(fat.opened(img))
        assert not v.check() and v.find("/A02OS.PIC"), v.check()
    return f"{said}; {times(first)[:4]} ms for the first pages"


SLOW = {"usual": {}, "slow drawing": dict(DRAW=14000), "slow card": dict(SECTOR=4000, WRITE=60000), "card that stalls": dict(SECTOR=2000, STALL=400),
        "worn storage": {}}
PLAY = "wait:3500,play,wait:400,play,wait:300,play,wait:1500,"  # the first song of the first folder


def while_playing(kind, speed):
    """A song that needs much of the card and of the processor plays while all covers are made: no gap, every sample is as without that, and the
    covers are right. PNG waits: its part needs the memory of the sound."""
    files, want = albums(KINDS, 1)
    want = [None] + [None if "png" in k else w for k, w in zip(KINDS, want)]
    img = card(D / "card.img", {f"/Music/00 Long/song.{kind}": cards.hard(kind, 90)} | files, "fat32", 280)
    env, hardest = SLOW[speed], (kind, speed) == ("flac", "slow card")  # this leaves next to nothing: not all are there in time
    play = PLAY.replace("wait:3500", "wait:9000")  # by then the sound of the start is over on the slowest one, too: the song would cut it off somewhere
    steps, shots = browse(len(want), "tiles", "wait:8000," if hardest else "until:covers,", play + "back,wait:100,back,wait:50,")
    if speed == "worn storage":  # a page of the system: three for each part, and some for each drawing. Of a song that needs so much a second there is little in memory
        env = dict(SYSREAD=60000 if kind == "flac" else 150000)
    else:
        env = env | dict(REDRAW=1)  # draws all the time, and drawing takes the memory away that covers are made in
    sh("cp", "--sparse=always", img, D / "fresh.img")  # with the covers of the first time on it the song would begin earlier, and cut the sound of the start short
    out = run(img, steps + "gaps:0", PCM=D / "with", **env)
    run(D / "fresh.img", play + "wait:20000,gaps:0", PCM=D / "alone", **env)
    a, b = (D / "with").read_bytes(), (D / "alone").read_bytes()
    n = min(len(a), len(b))
    assert n > 1 << 20 and a[:n] == b[:n], f"another sound, {n} bytes"
    return f"{right(shots, want, hardest)}; {n >> 20} MB of sound" + (f"; {max(times(out))} ms at most for a page" if times(out) else "")


def far_away(us):
    """A cover behind the sound of a large file, on a card with the smallest clusters: the way there leads through hundreds of sectors of its table.
    A song that needs much of the card reads on meanwhile"""
    b = jpeg(scene(500, 500, 321), 88)
    far = tone() + bytes(40 << 20) + tagged.ape({"title": "Song"}, cover=b"x.jpg\0" + b)
    img = card(D / "card.img", {"/Music/00 Long/song.flac": cards.hard("flac", 30), "/Music/01 Far/big.mp3": far}, "fat32", 99)
    out = run(img, PLAY + f"back,wait:100,back,wait:50,until:covers,shot:{D / 'a'},gaps:0", SECTOR=us)
    return f"{right([(D / 'a', 0)], [None, wanted(seen(b), 48)])} after {times(out)[0]} ms"


def same_card(kind, size, mb):
    """Covers are written while a song plays from the same card, with the smallest and the largest clusters: every file on it and the file system
    are as they should be, by the test's own check and by that of the computer"""
    files, want = albums("cover.jpg none mp3 FOLDER.JPEG folders cover.bmp flac front.jpg m4a cover.jpg wma ogg".split(), 1)
    files |= {"/Music/00 Long/song.mp3": cards.hard("mp3", 60)}
    img = D / "card.img"
    img.unlink(missing_ok=True)
    sh("truncate", "-s", f"{mb}M", img)
    sh(*(["mkfs.exfat", "-c", str(size)] if kind == "exfat" else ["mkfs.fat", "-F", kind[3:], "-s", str(size // 512)]), img)
    cards.put(img, {"/Music/first/a.mp3": tone()})
    run(img, "wait:3500,play,until:covers,wait:3000")  # the file itself is made while nothing sounds
    cards.put(img, files)
    steps, shots = browse(len(want) + 2, "a", start=PLAY + "back,wait:100,back,wait:300,")
    run(img, steps + "wait:1000,gaps:0", WLOG=D / "log")
    right(shots, [None] + want + [None])
    kept, wrote = sum(read(img, PIC)[11:32768:16]), (D / "log").stat().st_size // 516
    assert kept >= 11 and wrote > 30, (kept, wrote)
    v = fat.Volume(fat.opened(img))
    v.strict = False  # how full it is, was not noted when the albums came onto it
    assert not v.check(), v.check()
    have = {e.path: e for e in v.tree()}
    assert all(v.read(have[p]) == b for p, b in files.items()), "a file is damaged"
    if tool := shutil.which("fsck.exfat" if kind == "exfat" else "fsck.fat"):
        r = subprocess.run([tool, "-n", img], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout[-300:] + r.stderr[-300:]
    return f"{wrote} sectors written during the song, {kept} pictures kept" + ("" if tool else "; the computer has no tool to check it")


# ---- cards that are pulled out, exchanged, changed, damaged or full

PIC = "/A02OS.PIC"
FEW = "cover.jpg none mp3 Cover.png folders cover.bmp".split()


def sound(img, files):
    """The file system is in order and all these files are as they were: only the file of covers may be cut off, and clusters may be lost.
    Returns whether the folder can be read: with exFAT the entry of a file may lie in two sectors, and the power go away between them."""
    v = fat.Volume(fat.opened(img))
    v.strict = False
    wrong = [w for w in v.check() if "belong to nothing" not in w and "two tables differ" not in w and not w.startswith(PIC)]
    if v.kind == "exFAT" and wrong and all("checksum" in w for w in wrong):
        return False
    assert not wrong, wrong
    have = {e.path: e for e in v.tree()}
    for path, b in files.items():
        assert v.read(have[path]) == b, f"{path} is damaged"
    return True


def power_lost(kind):
    """The file of covers is made and filled. After each sector that is written the card is looked at as it is then; and after some of them
    the player starts with it"""
    files, want = albums(FEW)
    img, now = card(D / "card.img", files, kind, 280 if kind == "fat32" else 64), D / "now.img"
    sh("cp", "--sparse=always", img, now)
    steps, _ = browse(len(want), "a")
    run(img, steps + "wait:3000", WLOG=D / "log")
    log, torn = (D / "log").read_bytes(), 0
    log = [(int.from_bytes(log[i:i + 4], "little"), log[i + 4:i + 516]) for i in range(0, len(log), 516)]
    assert len(log) > 40, len(log)
    for i, (at, b) in enumerate(log):
        with open(now, "r+b") as f:
            f.seek(at * 512)
            f.write(b)
        torn += not sound(now, files)
        if i % (len(log) // 14) == 0 or i == len(log) - 1:
            sh("cp", "--sparse=always", now, D / "cut.img")
            steps, shots = browse(len(want), "b")
            run(D / "cut.img", steps + "gaps:0")
            right(shots, want)
            sound(D / "cut.img", files)
    assert torn <= 1, torn
    return f"{len(log)} sectors"


def pulled_writing(kind):
    """The card is pulled out at the Nth write, and put in again"""
    files, want = albums(FEW)
    img, now = card(D / "card.img", files, kind, 280 if kind == "fat32" else 64), D / "now.img"
    for n in range(1 + SEED % 3, 34, 3):
        sh("cp", "--sparse=always", img, now)
        s, _ = browse(len(want), "a", "wait:2500,")
        steps, shots = browse(len(want), "b", start="back,wait:200,back,wait:1000,play,wait:300,back,wait:300,play,")
        run(now, f"pull:{n}," + s + "pull:0,cardin,wait:2500," + steps + "wait:1000,gaps:0")
        right(shots, want)
        sound(now, files)


def pulled_reading(speed):
    """The card is pulled out at every moment of the search, and put in again; it cannot be written, so nothing is remembered"""
    files, want = albums(FEW)
    img = card(D / "card.img", files, "fat16", 64)
    s = "readonly:1,wait:3500,"
    for t in range(0, 2600, 29):
        s += f"play,wait:{t},cardout,wait:{(t * 7) % 900},cardin,wait:1500,back,wait:200,back,wait:200,back,wait:300,"
    steps, shots = browse(len(want), "b", start="expect:screen=0,play,")
    run(img, s + steps + "gaps:0", **SLOW[speed])
    right(shots, want)
    sound(img, files)


def exchanged():
    """Another card with the same folders, but other pictures; the same card, changed on a computer; and the file of covers of another card"""
    one, first = albums(FEW)
    two = dict(zip(one, albums(FEW, 40)[0].values()))
    second = albums(FEW, 40)[1]
    a, b = card(D / "a.img", one, "fat32"), card(D / "b.img", two, "exfat")
    again = "back,wait:200,back,wait:300,"
    steps, shots = "wait:3500,play,until:covers,", []
    for i, (img, want) in enumerate([(b, second), (a, first), (b, second)]):
        for moment in (0, 40, 700):  # while covers are looked for, too
            steps += f"wait:{moment},card:{img},wait:1800," + ("until:covers," if moment else "")
        way, at = browse(len(want), f"x{i}", start=again + "back,wait:300,play,")
        steps += way
        shots.append((at, want))
    run(a, steps + "gaps:0")
    for at, want in shots:
        right(at, want)
    # the file of the other card: made from other pictures, or damaged, or no file at all
    pic = {n: read(D / f"{n}.img", PIC) for n in "ab"}
    assert pic["a"] and pic["b"] and pic["a"] != pic["b"]
    r = np.random.default_rng(SEED)
    spoilt = np.frombuffer(pic["b"], np.uint8).copy()
    spoilt[r.integers(0, len(spoilt), 60000)] ^= np.uint8(1 << int(r.integers(0, 8)))
    odd = {"of the other card": pic["a"], "damaged": spoilt.tobytes(), "short": pic["b"][:100000], "long": pic["b"] + bytes(512), "empty": b"", "zeros": bytes(len(pic["b"])),
           "anything": r.integers(0, 256, len(pic["b"]), np.uint8).tobytes(), "notes of the other card": pic["a"][:32768] + pic["b"][32768:]}
    for what_, x in odd.items():
        img = card(D / "c.img", two | {PIC: x}, "fat32")
        steps, at = browse(len(second), "c")
        run(img, steps + "gaps:0")
        try:
            right(at, second)
            sound(img, two)
        except AssertionError as e:
            raise AssertionError(f"{what_}: {e}") from None
    return f"{len(odd)} files of covers"


WITH_PNGS = "Cover.png album.png folder.png cover.jpg mp3 none front.png".split()


def any_keys(n):
    """Any key at any moment while covers are made, and what can happen beside that: the card is pulled out or cannot be read, Bluetooth, the cable, the computer,
    an empty battery. Then the player starts with what this has left on the card, and every tile shows its cover"""
    r = random.Random(f"{SEED} {n}")
    files, want = albums(KINDS if n % 2 else WITH_PNGS, 1)
    img = card(D / "card.img", {f"/Music/00 Long/song.{k}": cards.hard(k, 60) for k in ("mp3", "flac")} | files, "fat32", 280)
    song, more = r.choice(["play,wait:2000,play,wait:300,play,wait:3000,back,wait:200,back,wait:200,", "play,", "next,wait:200,play,"]), {}
    if r.random() < .3:
        more["SECTOR"] = r.choice([5000, 40000])
    if r.random() < .2:
        more["PC"] = 1
    run(img, f"wait:3500,{song}rand:{r.choice([100, 300, 600])},wait:3000", SEED=SEED * 100 + n, REDRAW=1, EVENTS=1, BTPAIRED=n % 3, KEPT=D / "kept",
        KEYS=r.choice(["1,2,3,3,4,4,4,5,5,6,6,6,7,8,10", "3,4,4,4,4,5,6,6", "3,4,4,4,3,5,6,10"]), **more)
    subprocess.run(["mdel", "-i", img, "::/A02OS.CFG"], capture_output=True)  # else Play on Home would go on with the song
    gone = {int(f.split("/")[2][:2]) for f in files.keys() - {e.path for e in fat.Volume(fat.Sparse(img)).tree()}}  # the menu of a song can do that
    steps, shots = browse(len(want) + 1, "tiles")
    run(img, steps + "wait:300")
    return right(shots, [None] + [GONE if i in gone else w for i, w in enumerate(want, 1)])


def changed():
    """A computer has changed something: another picture, none any more, one that is new, a song in front of the others"""
    old, want = albums("cover.jpg cover.jpg mp3 none folders mp3".split())
    new, other = albums("cover.jpg none mp3 folder.jpg folders none".split(), 60)
    folders = sorted({p.split("/")[2] for p in old})
    new = {"/".join(["/Music", folders[int(p.split("/")[2][:2]) - 60], *p.split("/")[3:]]): b for p, b in new.items()}  # in folders of the same names
    img = card(D / "a.img", old, "fat32")
    steps, shots = browse(len(want), "old")
    run(img, steps + "wait:2000")
    right(shots, want)
    later = card(D / "b.img", new | {PIC: read(img, PIC)}, "fat32")
    steps, shots = browse(len(other), "new")
    run(later, steps + "wait:2000")
    right(shots, other)


def no_room(how):
    """Without a place for the file the covers are shown all the same, only slower, and nothing of it is left behind"""
    files, want = albums(FEW)
    img = card(D / "card.img", files | ({"/full": bytes(40 << 20)} if how == "full" else {}), "fat32" if how == "unknown" else "exfat", 280 if how == "unknown" else 64)
    if how == "unknown":  # FAT32 does not know how much is free: it would take too long to find out
        v = fat.opened(img)
        at = int.from_bytes(v[48:50], "little") * 512
        v[at + 488:at + 496] = b"\xff" * 8
        v.flush()
    steps, shots = browse(len(want), "a")
    more, others = browse(len(want), "b", start="wait:2000,back,wait:300,back,wait:300,play,")
    run(img, ("readonly:1," if how == "read-only" else "") + steps + more + "gaps:0")
    right(others, want)
    right(shots, want)
    assert read(img, PIC) is None, "there is a file"
    sound(img, files)


# ---- large libraries, colours, keys, the song's own screen, photos

def thousands(kind):
    """As many folders as there can be as tiles, in ten rows with the bar behind them: held keys go around, while a song plays. One of them has
    3000 albums, which are a list: there are no covers to look for, and after it the tiles have theirs again"""
    b = [jpeg(scene(200 + i, 200 + i, i), 80) for i in range(8)]
    files = {f"/Music/!Long/song.{kind}": cards.hard(kind, 60)} | {f"/Music/{i:02} An album with a name/cover.jpg": b[i % 8] for i in range(18)}
    img = card(D / "card.img", files | {f"/Music/All/{i:04} An album with a name/cover.jpg": b[i % 8] for i in range(3000)}, "exfat", 400)
    want = [wanted(seen(x), 48) for x in b]
    run(img, PLAY + f"back,wait:100,back,wait:50,down,wait:100,down,until:covers,shot:{D / 'a'}," + "down,wait:90," * 60 + "wait:300," + "down,wait:90," * 54 + f"until:covers,shot:{D / 'b'}," + "m,wait:90," * 38 + f"until:covers,shot:{D / 'c'},"
        + "m,wait:200," * 3 + f"next,wait:300,until:covers,shot:{D / 'd'},play,wait:900,expect:text=0005 An album with a name$," + "down,wait:90," * 90 + "wait:300,next,wait:900,texts,back,wait:600," + f"until:covers,shot:{D / 'e'},gaps:0")
    for shot, first in ("a", 2), ("b", 10), ("c", 2), ("d", 18), ("e", 16):  # from the bar the last row is reached alone
        for k in range(min(4, 19 - first)):  # the last tile is the folder with the 3000
            t = tile(D / shot, k, 20, 0)
            got = max(range(8), key=lambda i: noise(t[4:44, 4:28], want[i][:, 4:44, 4:28])[0])
            assert noise(t[4:44, 4:28], want[got][:, 4:44, 4:28])[0] > 26, (shot, k)
            assert got == (first + k - 1) % 8, (shot, k, got)  # the first entry is the song's folder


def in_colour(theme):
    """Each theme: what is drawn in parts is the same as all at once; pictures with round corners, whatever is behind them"""
    files, want = albums("cover.jpg none mp3 folder.jpg Cover.png folders cover.bmp none".split())
    img = card(D / "card.img", files | {"/A02OS.CFG": cards.settings(0, theme=theme)}, "fat32")
    steps, shots = browse(len(want), "a")
    run(img, steps + "back,wait:300,play,wait:300,down,wait:50,next,wait:50,down,wait:50,prev,wait:300,m,wait:30,m,wait:30,gaps:0", REDRAW=1)
    right(shots, want)


def one_folder():
    """A folder that is alone has a large picture, or its sign in a disc of light; below its name is the bar"""
    im = scene(700, 700, 3)
    b = jpeg(im, 90)
    for files, see in ({"cover.jpg": b}, seen(b)), ({"a.mp3": id3.tag(3, "TIT2", T, "APIC", apic(b))}, seen(b)), ({"cover.png": png(im)[0]}, im), ({"a.mp3": tone()}, None):
        img = card(D / "card.img", {f"/Music/Alone/{n}": x for n, x in files.items()} | {"/Music/Alone/z.mp3": tone()}, "fat32")
        for again in range(2):  # the second time from the file of covers
            run(img, f"wait:3500,play,until:covers,wait:300,expect:text=Alone$,expect:text=Find music$,expect:notext=song,shot:{D / 'a'},back,wait:300,play,wait:60,shot:{D / 'b'},until:covers,gaps:0", REDRAW=1)
            for shot in "ab":
                t = np.asarray(Image.open(D / shot), np.float32)[ALONE]
                if see is None:
                    assert what(t) == "sign"
                else:
                    assert what(t) == "cover" and noise(t[8:88, 8:64], wanted(np.asarray(see), 96)[:, 8:88, 8:64])[0] > 29, (list(files), again, shot)


def alone_or_not():
    """The same folder is alone, then one of two, and alone again: large, small, large. All of it is in the file of covers, and neither is taken
    for the other"""
    im = [scene(500, 500, 5 + k) for k in range(2)]
    files = [{f"/Music/{n}/cover.jpg": jpeg(x, 90), f"/Music/{n}/a.mp3": tone()} for n, x in zip(("One", "Two"), im)]
    small, large, kept = [wanted(np.asarray(x), 48) for x in im], wanted(np.asarray(im[0]), 96), {}
    for n in range(5):
        img = card(D / "card.img", files[0] | (files[1] if n % 2 else {}) | kept, "fat32", 280)
        steps, shots = browse(1 + n % 2, f"n{n}", "until:covers," if n < 2 else "wait:60,")  # later all of it is there at once
        run(img, steps + "wait:2500,gaps:0", REDRAW=1)
        kept = {PIC: read(img, PIC)}
        if n % 2:
            right(shots, small)
        else:
            t = np.asarray(Image.open(shots[0][0]), np.float32)[ALONE]
            assert noise(t[8:88, 8:64], large[:, 8:88, 8:64])[0] > 29, f"alone, look {n}"


def of_the_song(kind):
    """M while a song plays: its own picture beside its name, or that of its folder, or a sign"""
    own_, cov = jpeg(scene(500, 500, 1), 88), jpeg(scene(400, 400, 2), 88)
    with_ = {"mp3": lambda: id3.tag(3, "TIT2", id3.utf16("A Song with a Long Name"), "TPE1", id3.utf16("Somebody"), "APIC", apic(own_)) + tone(9),
             "flac": lambda: with_ffmpeg(own_, ext="flac", secs=9), "m4a": lambda: with_ffmpeg(own_, ext="m4a", secs=9)}[kind]()
    for files, see in (({f"a.{kind}": with_, "cover.jpg": cov}, own_), ({"a.mp3": cards.song(1, 9), "cover.jpg": cov}, cov), ({"a.mp3": cards.song(1, 9)}, None)):
        img = card(D / "card.img", {f"/Music/A/{n}": x for n, x in files.items()} | {"/Music/B/b.mp3": cards.song(2, 9)}, "fat32")
        run(img, PLAY.replace("1500", "700") + f"m,until:covers,wait:300,shot:{D / 'a'},down,wait:100,m,wait:100,back,wait:200,m,wait:60,shot:{D / 'b'},down,wait:200,play,wait:200,back,wait:300,gaps:0", REDRAW=1)
        for shot in "ab":
            t = np.asarray(Image.open(D / shot), np.float32)[1:49, 3:51]
            assert what(t) == ("sign" if see is None else "cover"), (list(files), shot, what(t))
            assert see is None or noise(t[4:44, 4:44], wanted(seen(see), 48)[:, 4:44, 4:44])[0] > 26, (list(files), shot)


def short_list(n):
    """Below a list of up to three songs is the cover of the chosen one: its own, or that of its folder, or a sign. A longer list has no room for it, and
    a playlist has none. The same with the file of covers, and while one of them plays"""
    pics = [jpeg(scene(500, 500, 60 + k), 88) for k in range(2)]
    size, x, y = {1: (96, 16, 55), 2: (48, 40, 90), 3: (48, 40, 102)}.get(n, (40, 44, 114))
    for covers in 1, 0:
        songs_ = [id3.tag(3, "TIT2", T, "APIC", apic(pics[k])) + tone(20) if k < 2 and covers else tone(20) for k in range(n - (n == 3 and not covers))]
        files = {f"/Music/A/{k}.mp3": b for k, b in enumerate(songs_)} | ({"/Music/A/x.m3u": b"0.mp3"} if len(songs_) < n else {"/Music/A/cover.jpg": pics[0]} if n == 3 else {})
        img, shots, way = card(D / "card.img", files | {"/Music/B/b.mp3": tone()}, "fat32"), [], "wait:3500,play,until:covers,play,"
        ready = "until:covers,wait:400," if n < 4 else "wait:800,"
        for look in "new", "kept", "beside music":
            for k in range(n):
                shots.append((k, D / f"{look}{k}"))
                way += "down," * (k > 0) + (ready if k < len(songs_) else "wait:800,") + f"shot:{shots[-1][1]},"
            way += "down,wait:300," + ("back,wait:300,play," if look == "new" else "play,wait:2500,back,wait:200," if look == "kept" else "gaps:0")
        run(img, way, REDRAW=1)
        for k, shot in shots:
            t = np.asarray(Image.open(shot), np.float32)[y:y + size, x:x + size]
            is_, see = what(t), pics[k if k < 2 else 0]
            assert is_ == ("plain" if n > 3 or k >= len(songs_) else "cover" if covers else "sign"), (shot.name, is_)
            if is_ == "cover":
                a = slice(size // 12, -size // 12)
                assert (d := noise(t[a, a], wanted(seen(see), size)[:, a, a])[0]) > 26, (shot.name, d)


def next_song():
    """On the song's own screen the next song begins: the cover stays until its own is known, and is never gone meanwhile. Then the same with all
    of them in the file of covers; and with their pictures in it damaged: none is taken for another song's"""
    pics = [jpeg(scene(500, 500, k), 88) for k in (1, 1, 2)]
    songs_ = {f"/Music/A/{i}.mp3": id3.tag(3, "TIT2", id3.utf16(f"Song {i}"), "APIC", apic(b)) + tone(5) for i, b in enumerate(pics)} | {"/Music/A/3.mp3": tone(5)}
    see, pic, said = [wanted(seen(b), 48) for b in pics[1:]], b"", []
    shots = [D / f"{i:03}" for i in range(170)]
    for look in "new", "kept", "damaged":
        img = card(D / "card.img", songs_ | {"/Music/B/b.mp3": tone()} | ({PIC: pic if look == "kept" else pic[:32768] + bytes(len(pic) - 32768)} if pic else {}), "fat32")
        run(img, "wait:3500,play,until:covers,wait:3000,play,wait:300,play,wait:300,m,until:covers," + ",".join(f"wait:90,shot:{x}" for x in shots) + ",gaps:0", REDRAW=1)
        way, title = [], None  # what is seen while each of the titles is there
        for shot in shots:
            t = np.asarray(Image.open(shot), np.float32)
            head, t = t[18:32, 57:125], t[1:49, 3:51]
            if title is None or not np.array_equal(head, title):
                title = head
                way.append([])
            way[-1].append(what(t) if what(t) != "cover" else int(np.argmax([noise(t[4:44, 4:44], w[:, 4:44, 4:44])[0] for w in see])))
        assert [w[-1] for w in way[:4]] == [0, 0, 1, "sign"], (look, way)
        late = [next(i for i in range(len(w)) if w[i] == w[-1]) for w in way[:4]]
        assert max(late) < {"new": 9, "kept": 2, "damaged": 9}[look] and (look == "damaged" or not any("sign" in w for w in way[:3])), (look, way)
        said.append(max(late))
        pic = pic or read(img, PIC)
        assert sum(pic[11:32768:16]) >= 4, "they were not kept"  # of A, and of three songs
    return f"the right cover {said} pictures after the title"


def told():
    """In the menu of a song what is told for a moment and the volume are read on a dark ground, with the rest of the cover below"""
    b = jpeg(scene(500, 500, 1), 88)
    img = card(D / "card.img", {"/Music/A/a.mp3": id3.tag(3, "TIT2", T, "APIC", apic(b)) + tone(30), "/Music/B/b.mp3": tone()}, "fat32")
    tone_ = "m,until:covers,wait:300," + "down,wait:200," * 3
    run(img, PLAY + tone_ + "".join(f"{k},wait:200,shot:{D / k},wait:3000," for k in ("play", "volup")) + f"shot:{D / 'later'},gaps:0", REDRAW=1)
    want_ = wanted(seen(b), 48)
    for k, rows in (("play", 24), ("volup", 20), ("later", 4)):
        t = np.asarray(Image.open(D / k), np.float32)
        assert noise(t[1 + rows:45, 7:47], want_[:, rows:44, 4:44])[0] > 26, k
        assert t[:19].max() > 200 and (t[:4, :40].max() < 60) == (rows > 9), k  # what is told, and a veil over the cover above it


def png_later():
    """While a song plays PNG shows the sign, and as soon as it is over the cover, without a key. (The song is in the last folder, so that none follows
    it, and the card with the others comes only once it plays; it is looked for when nobody has pressed a button for a moment.)"""
    files, want = albums("none none none none cover.png mp3 folder.png album.png none none".split())
    late = card(D / "card.img", files, "fat32")
    run(card(D / "empty.img", {"/notes.txt": b"1"}, "fat32"), "wait:3500,play,wait:200,play,wait:300,play,wait:500," + f"card:{late},wait:1500,back,wait:200,back,wait:1700," + "m,wait:50," * 3 +
        f"expect:nent=11,until:covers,expect:playing=1,shot:{D / 'a'},wait:9000,expect:playing=0,until:covers,shot:{D / 'b'},gaps:0", REDRAW=1, BUILTIN=card(D / "own.img", {"/Music/99 Z/a.mp3": cards.song(1, 9)}, "fat32"))
    right([(D / "a", 4)], [None] * 5 + [want[5]] + [None] * 5)
    right([(D / "b", 4)], want + [None])


IN_PHOTOS = "down,wait:100,down,wait:100,play,wait:600," + "next,wait:120," * ENTRY["photos"] + "play,wait:200,"
# two folders with such names, and what is written then: the lines of the first one (the second is "Z"), the last with all that is left of it
LINES = {
    "short": ("Jazz", ["Jazz"]), "one line": ("Symphony", ["Symphony"]), "two": ("Wolfgang Amadeus", ["Wolfgang", "Amadeus"]),
    "three": ("Night Drive Collection", ["Night", "Drive", "Collection"]), "small words": ("Best of the best of 2020", ["Best of", "the best", "of 2020"]),
    "too long": ("Antonín Dvořák Symphony No. 9 From the New World", ["Antonín", "Dvořák", "Symphony", "No. 9 From the New World"]),
    "hyphens": ("winter-concert-recordings_2020", ["winter-", "concert-", "recordings", "_2020"]), "one word": ("Zauberflötenouvertüre", ["Zauberflöt", "enouvertü", "re"]),
    "spaces": ("a" + " " * 60 + "b", None), "no spaces": ("w" * 200, None), "narrow": ("i" * 200, None), "marks": ("e" + "\u0301" * 120 + " x" * 9, None), "nothing to see": ("\u200b" * 80 + "a", None),
    "Japanese": ("久石譲となりのトトロサウンドトラック集", None), "Hebrew": ("שירים ישנים וטובים מכל הזמנים", None), "Arabic": ("أغاني قديمة وجميلة من كل الأزمنة", None),
    "outside the 16 bits": ("\U0001f3b5" * 40, None), "mixed": ("Ünï-" * 30 + "ц" * 30, None)}


def lines(name):
    """Two folders have their whole names beside them; whatever these are made of, each piece of the screen is the same drawn alone. In Music
    the bar takes some of the room, and there are three lines at most"""
    n, want = LINES[name]
    img = card(D / "card.img", {f"/{where}/{f}/a.{end}": x for where, end, x in (("Music", "mp3", tone()), ("Photos", "jpg", b"1")) for f in (n, "\uffee")}, "fat32")
    for way, most in ("play,wait:200,", 3), (IN_PHOTOS, 4):
        said = want if not want or len(want) <= most else want[:most - 1] + [n[n.index(want[most - 1]):]]
        run(img, "wait:3500," + way + "".join(f"expect:text={w}$," for w in said or []) + "wait:4000,next,wait:30,prev,wait:2000,gaps:0", REDRAW=1)


def counted():
    """A wide tile says how much is in the folder if the name leaves room for that, and only the number if the word has none; that of a single
    folder says it, too, but in Music itself, where the bar is below it. The same with the file of covers"""
    music, photos, inside, b = "play,", IN_PHOTOS, "play,wait:300,play,", jpeg(scene(60, 60, 1), 80)
    others = {".a.mp3": tone(), "notes.txt": b"1", "CD 1/a.mp3": tone()}  # these do not count
    for way, folders, said, not_said in ((music, {"Kites": 24, "Rain": 1}, ("24 songs", "1 song"), ()), (music, {"A/1": 1, "A/2": 1, "B": 0}, ("2 folders",), ("0", "1")),
                                         (music, {"Night Drive": 3, "Antonín Dvořák, Symphony": 4}, ("3 songs",), ("4",)),
                                         (music, {"A": 2, "B": 4, "C": 7}, ("7 songs",), ("2", "4")), (photos, {"A": 45, "B": 345}, ("45 photos", "345"), ()),
                                         (photos, {"Night Drive Collection": 3, "Antonín Dvořák, Symphony No. 9": 4}, ("3 photos",), ("4",)), (inside, {"A/Alone": 3}, ("Alone", "3 songs"), ())):
        files = {f"/{'Photos' if way == photos else 'Music'}/{n}/{i}.{'jpg' if way == photos else 'mp3'}": b if way == photos else tone() for n, k in folders.items() for i in range(k)}
        files |= {f"/Music/Rain/{n}": x for n, x in others.items() if "Rain" in folders} | ({"/Music/B/readme.txt": b"1"} if 0 in folders.values() else {})
        img = card(D / "card.img", files, "fat32")
        for again in range(2):
            run(img, f"wait:3500,{way}until:covers,wait:300," + "".join(f"expect:text={s}$," for s in said) + "".join(f"expect:notext={s}," for s in not_said) + "gaps:0", REDRAW=1)


def rests(name, n):
    """A name that is too long rests at its beginning for two seconds, then it runs, and rests again; that of a single folder fades out at both edges"""
    img = card(D / "card.img", {f"/Music/{name}{i or ''}/a.mp3": tone() for i in range(n)}, "fat32")
    at = [400, 1000, 1700, 2600, 3200] + list(range(3700, 20000, 500))  # after the key; a picture takes 60 ms
    for _ in range(2):  # the second time with the file of covers: while it is made, everything waits
        run(img, "wait:3500,play" + "".join(f",wait:{b - a - 60},shot:{D / str(b)}" for a, b in zip([0] + at, at)) + ",gaps:0")
    s = np.stack([np.asarray(Image.open(D / str(x)), np.int32).max(2) for x in at])
    there = (s == s[0]).all((1, 2)).tolist()  # the name is where it was in the beginning
    assert there[:5] == [True] * 3 + [False] * 2, f"it does not rest, or not run: {there}"
    assert "".join(map(str, map(int, there))).count("111") > 1, "it does not rest again"
    y = (s != s[0]).any((0, 2)).nonzero()[0]
    assert y[-1] - y[0] < 18, "more moves than the name"
    if n > 1:
        return ""
    most = s[3:, y[0]:y[-1] + 1].max((0, 1))[5:123]  # the brightest that ran through each column
    edges = np.minimum(most[:15], most[:-16:-1])
    assert edges[0] < 50 and 70 < edges[6] < 130 and edges[14] > 190, edges
    return f"{edges.tolist()}"


def way(n):
    """The keys go through the tiles as they lie: n folders, two in a row, but two of them one below the other, and the last of an odd number
    alone. In Photos, which has no bar; with that: ways_test.py"""
    img = card(D / "card.img", {f"/Photos/{chr(65 + i)}/a.jpg": b"1" for i in range(n)}, "fat32")
    row = 1 if n == 2 else 2
    at, steps, r = 0, "wait:3500," + IN_PHOTOS, np.random.default_rng(SEED + n)
    for k in r.choice(["next", "prev", "down", "m"], 60):
        if n == 1 and k == "next" or not at and k == "prev":  # that opens it, and this leads back
            continue
        rows = (n + row - 1) // row
        if k in ("next", "prev"):
            at = (at + (1 if k == "next" else -1)) % n
        else:
            to = at + (row if k == "down" else -row)
            if k == "down" and to >= n and at // row < rows - 1:
                to = n - 1
            elif to >= n:
                to = at % row if n > 1 else 0
            elif to < 0:
                to = min((rows - 1) * row + at % row, n - 1)
            at = to
        steps += f"{k},wait:{r.choice([20, 90, 200])},expect:sel={at},"
    run(img, steps + "gaps:0", REDRAW=1)


def to_and_fro(n):
    """A tile looks the same however it came to be drawn: with the light going over it and back, on both storages, with the sign of the card on it"""
    b = [jpeg(scene(300, 300, 40 + i), 88) for i in range(n)]
    parts = [{f"/Music/{chr(65 + i)}/{'cover.jpg' if i % 3 < 2 else 'x.txt'}": b[i], f"/Music/{chr(65 + i)}/a.mp3": tone()} for i in range(n)]
    img = card(D / "card.img", {k: v for p in parts[::2] for k, v in p.items()}, "fat32")
    inside = card(D / "own.img", {"/Music/none.txt": b"1"} | {k: v for p in parts[1::2] for k, v in p.items()}, "fat32")
    there = ["down,wait:{},m", "m,wait:{},down", "back,wait:{},play"] + ["next,wait:{},prev", "next,wait:{},down,wait:{}" + (",m" if n > 2 else ",down") + ",wait:{},prev" * (n > 3)] * (n > 1)
    steps, shots = "wait:3500,play,until:covers,wait:300," + f"shot:{D / 'first'},", []
    for i, w in enumerate(there):
        for ms in 10, 40, 300:
            shots.append(D / f"{i}.{ms}")
            steps += w.replace("{}", str(ms)) + f",until:covers,wait:700,shot:{shots[-1]},"
    run(img, steps + "gaps:0", REDRAW=1, BUILTIN=inside)
    first = np.asarray(Image.open(D / "first"))
    for shot in shots:
        assert np.array_equal(first, np.asarray(Image.open(shot))), f"{shot.name}: {(first != np.asarray(Image.open(shot))).any(2).sum()} pixels are not as they were"


def into_one_and_back(ms):
    """A single large cover has the room of all four small ones. Out of its folder, or of a list of one song, the tiles are what they were; and
    whenever that was, none of them is in the file of covers as a piece of the large one"""
    b = [jpeg(scene(400, 400, 80 + i), 88) for i in range(5)]
    files = {f"/Music/{n}.mp3": id3.tag(3, "TIT2", T, "APIC", apic(b[i])) + tone() for i, n in enumerate(("A/a", "B/Only/a", "C/a", "D/a", "D/b"))}
    img, shots = card(D / "card.img", files, "fat32"), [(D / n, 0) for n in "BCD"]
    run(img, f"wait:3500,play,wait:{ms},next,wait:60," + "next,wait:60,".join(f"play,wait:900,back,until:covers,wait:300,shot:{s}," for s, _ in shots) + "back,wait:9000", REDRAW=1)
    want = [wanted(seen(x), 48) for x in b[:4]]
    right(shots, want)
    run(img, f"wait:3500,play,wait:300,shot:{D / 'kept'},gaps:0", REDRAW=1)
    return right([(D / "kept", 0)], want)


def after_a_program():
    """A program has taken the memory of the covers: the song's own screen has its cover again, as large as before"""
    b = jpeg(scene(400, 400, 77), 88)
    img = card(D / "card.img", {f"/Music/{n}/a.mp3": id3.tag(3, "TIT2", T, "APIC", apic(b)) + cards.song(1, 60) for n in "AB"}, "fat32")
    song = "m,wait:300,until:covers,wait:300,shot:{},back,wait:300,"
    home = "back,wait:300,back,wait:300,back,wait:300,"
    run(img, "wait:3500,play,wait:300,play,wait:300,play,wait:1500," + song.format(D / "a") + home + "down,wait:200,down,wait:200,play,wait:300," + "next,wait:120," * ENTRY["clock"] +
        "play,wait:900,expect:screen=12,back,wait:300,back,wait:300,m,wait:200,play,wait:600," + song.format(D / "b") + "gaps:0", REDRAW=1)
    a, b = (np.asarray(Image.open(D / n))[:51] for n in "ab")
    assert what(a[1:49, 3:51]) == "cover" and np.array_equal(a, b), f"{(a != b).any(2).sum()} pixels are not as they were"


def of_photos():
    """Folders of photos show their first photo by name, or their cover; or that of the first folder in them that has one"""
    r, files, want = np.random.default_rng(3), {}, []
    for i in range(7):
        at, most = f"/Photos/{i} Trip" + "/Day 1" * (i == 5), {}
        for k, n in enumerate(r.permutation(3)):
            most[f"{n}.jpg"] = jpeg(scene(*((800, 600) if (i + k) % 2 else (600, 800)), 200 + 3 * i + k), 88, progressive=i % 2)
        if i == 6:
            most["cover.jpg"] = jpeg(scene(300, 300, 300))
        files |= {f"{at}/{n}": b for n, b in most.items()}
        want.append(wanted(seen(most["cover.jpg" if i == 6 else "0.jpg"]), 48))
    img = card(D / "card.img", files, "fat32")
    way = "wait:3500," + IN_PHOTOS
    for name in "a", "b":  # the second time from the file of covers
        steps, shots = browse(len(want), name, start=way)
        run(img, steps + "wait:1000,gaps:0", REDRAW=1)
        said = right(shots, want)
    return said


def beside_folders(first):
    """The photos that lie beside folders have a tile, too: with the first of them by name, at the top of those in all places, and with their number. The
    same from the file of covers, and nobody takes it for that of a folder with the same name"""
    b = [jpeg(scene(640, 480 + 40 * i, 500 + i), 88) for i in range(7)]
    here = {"/Photos/Trip/Day 1/1.jpg": b[0], "/Photos/Trip/3.jpg": b[2], "/Photos/Trip/2.jpg": b[1], "/Photos/Trip/cover.jpg": b[5], "/Photos/c.jpg": b[2], "/d.jpg": b[3]}
    there, want = {"/Photos/b.jpg": b[3], "/A.jpg": b"\xff\xd8\xff" + bytes(3000) if first == "is damaged" else b[4]}, [b[5], b[2] if first == "is damaged" else b[4]]
    if first == "has a namesake":
        here["/Photos/Others/1.jpg"] = b[6]
        want = [b[6]] + want
    if first == "is a film":
        there["/A.gif"], want[1] = b"GIF89a", b[4]
    want = [wanted(seen(x), 48) for x in want]
    img, inside, shots = card(D / "card.img", here, "fat32"), card(D / "own.img", there, "fat32"), []
    for name in "a", "b":  # the second time from the file of covers
        shots.append([(D / f"{name}.top", 0)])
        steps = f"wait:3500,{IN_PHOTOS}expect:text=Photos$,{'until:covers' if name == 'a' else 'wait:30'},shot:{D / name}.top,until:covers,wait:300,"
        steps += f"expect:text=Others$,expect:text={5 if first == 'is a film' else 4} photos$," + "next,wait:120," * (first == "has a namesake")
        run(img, steps + f"play,until:covers,wait:300,expect:text=Day 1$,expect:text=2 photos$,shot:{D / name}.in,gaps:0", REDRAW=1, BUILTIN=inside)
        said = right(shots[-1], want, bar=False) + ", " + right([(D / f"{name}.in", 0)], [wanted(seen(x), 48) for x in b[:2]], bar=False)
    same(*shots, len(want), bar=False)
    return said


def says(w, h):  # a photo that claims to have this size
    return re.sub(rb"(\xff\xc0\0\x11\x08)....", lambda m: m[1] + struct.pack(">HH", h, w), jpeg(scene(160, 120, 9), 70), flags=re.S)


NO_PHOTO = {  # what may lie there under the name of one
    "damaged": lambda: b"\xff\xd8\xff" + bytes(3000), "cut off": lambda: jpeg(scene(640, 480, 9), 88)[:900], "empty": lambda: b"", "a text": lambda: b"This is no photo at all, whatever it is called.",
    "a film": lambda: b"RIFF\0\0\x10\0AVI LIST" + bytes(range(256)) * 80, "a film from a phone": lambda: b"\0\0\0\x20ftypisom" + bytes(range(256)) * 80,
    "too large": lambda: says(65500, 65500), "too wide": lambda: says(65500, 8), "a drawing that is too large": lambda: bmp(scene(40, 30, 9))[:18] + struct.pack("<ii", 60000, 60000) + bmp(scene(40, 30, 9))[26:],
    "made for printing": lambda: for_printing(),
}


def for_printing():
    o = io.BytesIO()
    Image.new("CMYK", (300, 200), (9, 99, 0, 0)).save(o, "jpeg")
    return o.getvalue()


def comes_to_an_end(what, most):
    """Whatever lies there instead of a photo: the search for a cover ends, and then nothing is read any more, however long the list is open. At the top
    and in a folder, for a folder and for what lies beside the folders: one of them before a good photo, which is taken then; or many of them and no other"""
    bad, good = NO_PHOTO[what](), jpeg(scene(640, 480, 7), 88)
    names = [f"{i:03}.jpg" for i in range(most)]
    lie = {n: bad for n in names} | ({"x.jpg": good} if most < 4 else {})
    here = {f"/Photos/{d}{n}": x for d in ("", "2026/", "2026/Trip/") for n, x in lie.items()}
    want = [wanted(seen(good), 48) if most < 4 else None] * 2
    img, inside = card(D / "card.img", here, "fat32"), card(D / "own.img", {f"/Photos/{n}": x for n, x in lie.items()}, "fat32")
    ends = "wait:20000,still:5000,shot:{},"
    run(img, f"wait:3500,{IN_PHOTOS}expect:text=Photos$," + ends.format(D / "a.top") + "play,wait:300,expect:text=Trip$," + ends.format(D / "a.in") + "gaps:0", BUILTIN=inside)
    return right([(D / "a.top", 0)], want, bar=False) + ", " + right([(D / "a.in", 0)], want, bar=False)


if __name__ == "__main__":
    every([(jpegs, n) for n in JPEGS] + [(small_ones, (1, 1), (2, 3), (16, 16), (48, 48)), (small_ones, (9, 8), (50, 47), (96, 96), (100, 128)), (third_size,), (none_at_all,), (much_in_exif,), (tables_at_a_border,), (broken_off,), (never_written,), (large,)] + [(pngs, n) for n in PNGS] +
          [(widest_png,), (packed_pngs,), (bmps,), (flat_colours,)] + [(songs, n) for n in SONGS] + [(ends_of_ogg,), (songs_broken_off,), (far_apart,), (sizes_that_cannot_be,), (png_in_songs,)] + [(damaged, n) for n in range(4)] + [(order, n) for n in ORDER] + [(order_of_photos,), (order_of_a_song,)] +
          [(storages, k) for k in ("exfat", "fat32", "fat16", "only read", "writable")] + [(while_playing, k, v) for k in ("flac", "mp3") for v in SLOW] + [(far_away, us) for us in (1000, 2000)] +
          [(same_card, *x) for x in (("fat16", 1024, 63), ("fat16", 32768, 200), ("fat32", 512, 100), ("fat32", 32768, 2200), ("exfat", 512, 64), ("exfat", 131072, 200))] +
          [(power_lost, k) for k in ("exfat", "fat32", "fat16")] + [(pulled_writing, k) for k in ("exfat", "fat32", "fat16")] + [(pulled_reading, "usual"), (pulled_reading, "slow card")] +
          [(exchanged,), (changed,)] + [(any_keys, n) for n in range(12)] + [(no_room, k) for k in ("full", "unknown", "read-only")] +
          [(thousands, k) for k in ("mp3", "flac")] + [(in_colour, n) for n in range(9)] + [(one_folder,), (alone_or_not,), (next_song,), (told,), (png_later,), (after_a_program,), (of_photos,)] + [(beside_folders, n) for n in ("is on the other storage", "is damaged", "is a film", "has a namesake")] +
          [(comes_to_an_end, k, n) for k in NO_PHOTO for n in (1, 300)] +
          [(counted,), (rests, "winter concert records", 1), (rests, "Antonín Dvořák, Symphony No. 9", 5)] + [(lines, n) for n in LINES] + [(way, n) for n in (1, 2, 3, 4, 5, 8)] + [(to_and_fro, n) for n in (1, 2, 3, 5)] + [(into_one_and_back, ms) for ms in (900, 1700, 2500)] + [(of_the_song, k) for k in ("mp3", "flac", "m4a")] + [(short_list, n) for n in (1, 2, 3, 4)])
