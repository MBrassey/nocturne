#!/usr/bin/env python3
"""Packs sound as Monkey's Audio does, in the different ways that its versions have done it, because nothing at hand writes such
files for the tests. It takes its time: some seconds for each second of music.
ape.py SOUND.wav OUT.ape [name=value]...     the values are those of ape() below"""
import array, struct, sys, zlib
from operator import add, sub
try:
    from math import sumprod
except ImportError:  # before Python 3.12
    def sumprod(a, b): return sum(x * y for x, y in zip(a, b))

# How often each number of whole steps comes, of 65536: new (3.99) and old. All above them, up to 63, come once.
NEW = [19578, 16582, 12257, 7906, 4576, 2366, 1170, 536, 261, 119, 65, 31, 19, 10, 6, 3, 3, 2, 1, 1, 1]
OLD = [14824, 13400, 11124, 8507, 6139, 4177, 2755, 1756, 1104, 677, 415, 248, 150, 89, 54, 31, 19, 11, 7, 4, 2]
NETS = {1000: (), 2000: ((16, 11),), 3000: ((64, 11),), 4000: ((256, 13), (32, 10)), 5000: ((1280, 15), (256, 13), (16, 11))}


def cut(v, bits=32): return (v + (1 << bits - 1) & (1 << bits) - 1) - (1 << bits - 1)  # as a sum in so many bits comes out
def sign(v): return (v > 0) - (v < 0)
def without(x): return [v - (u * 31 >> 5) for u, v in zip([0, *x], x)]  # what the last sample says


def foretold(x, other, version, wide):
    """What is left of a channel without what its own last samples and those of the other channel say of it"""
    old = version < 3950
    m0, m1, m2, m3, m4, m5, m6, m7, m8 = 360, 317, -109, 98, 0, 0, 0, 0, 0
    x, b = without(x), [0] * 4 + without(other)
    a = [0] * 4 + x
    da, db = [[0, *map(sub, v[1:], v)] for v in (a, b)]
    sa, sda, sb, sdb = [[(s > 0) - (s < 0) or old for s in v] for v in (a, da, b, db)]
    out = []
    for n, v in enumerate(x):
        p = m0 * a[n + 3] + m1 * da[n + 3] + m2 * da[n + 2] + m3 * da[n + 1]
        if old:
            v -= cut(p) >> 9
        else:
            q = m4 * b[n + 4] + m5 * db[n + 4] + m6 * db[n + 3] + m7 * db[n + 2] + m8 * db[n + 1]
            v -= (p + (q >> 1) if wide else cut(cut(p) + (cut(q) >> 1))) >> 10
        out.append(v := cut(v))
        s = (v > 0) - (v < 0)
        if s:
            m0 += sa[n + 3] * s
            m1 += sda[n + 3] * s
            m2 += sda[n + 2] * s
            m3 += sda[n + 1] * s
            m4 += sb[n + 4] * s
            m5 += sdb[n + 4] * s
            m6 += sdb[n + 3] * s
            m7 += sdb[n + 2] * s
            m8 += sdb[n + 1] * s
    return out


def learned(x, taps, shift, version, wide):
    """What a net of so many taps leaves of x. The sign of that is what it learns by: how far, the last samples say."""
    steps, average = [], 0
    for v in x:
        far = abs(v)
        steps.append(sign(v) * (4 if version < 3980 else 32 if far > average * 3 else 16 if far > average * 4 // 3 else 8))
        average += (far - average) // 16 if far >= average else -((average - far) // 16)
    ages = ((8, 2), (4, 1), (0, 0)) if version < 3980 else ((8, 3), (2, 2), (1, 1), (0, 0))  # the older, the less
    steps = [(taps - a, [0] * taps + [v >> less for v in steps]) for a, less in ages]
    past = [0] * taps + [max(-32768, min(32767, v)) for v in x]
    m, out, half, near = [0] * taps, [], 1 << shift - 1, False
    for n, v in enumerate(x):
        p = sumprod(m, past[n:n + taps])
        v = cut(v - ((cut(p) + half if wide else cut(p + half)) >> shift))
        out.append(v)
        if v:
            step, start = [], 0
            for end, s in steps:
                step += s[n + start:n + end]
                start = end
            m = list(map(add if v > 0 else sub, m, step))
            if near:
                m = [cut(t, 16) for t in m]
        if not n & 63:
            near = max(m) > 30000 or min(m) < -30000
    return out


def packed(channels, version):
    """The numbers of all channels in turn, range coded"""
    widths = (OLD if version < 3990 else NEW) + [1] * 43
    totals = [sum(widths[:i]) for i in range(64)]
    low, span, out = 0, 1 << 31, bytearray(1)

    def put(at, width, parts):
        nonlocal low, span
        while span <= 1 << 23:
            if low >> 31:
                i = len(out) - 1
                while out[i] == 255:
                    out[i] = 0
                    i -= 1
                out[i] += 1
            out.append(low >> 23 & 255)
            low = (low & (1 << 23) - 1) << 8
            span <<= 8
        t = span // parts
        low += t * at
        span = t * width
    ks, sums = [10] * len(channels), [16384] * len(channels)
    for values in zip(*channels):
        for c, v in enumerate(values):
            v = 2 * v - 1 if v > 0 else -2 * v
            if version >= 3990:
                part = max(sums[c] >> 5, 1)
                steps, rest = divmod(v, part)
                if steps < 63:
                    put(totals[steps], widths[steps], 65536)
                else:
                    put(totals[63], 1, 65536)
                    put(steps >> 16, 1, 65536)
                    put(steps & 65535, 1, 65536)
                if part < 65536:
                    put(rest, 1, part)
                else:
                    b = part.bit_length() - 16
                    put(rest >> b, 1, (part >> b) + 1)
                    put(rest & (1 << b) - 1, 1, 1 << b)
                sums[c] += (v + 1 >> 1) - (sums[c] + 16 >> 5)
            else:
                k = ks[c]
                b = max(k - 1, 0)
                if v >> b < 63:
                    put(totals[v >> b], widths[v >> b], 65536)
                else:
                    b = v.bit_length()
                    put(totals[63], 1, 65536)
                    put(b, 1, 32)
                if b > 16:
                    put(v & 65535, 1, 65536)
                    put(v >> 16 & (1 << b - 16) - 1, 1, 1 << b - 16)
                elif b:
                    put(v & (1 << b) - 1, 1, 1 << b)
                sums[c] += (v + 1 >> 1) - (sums[c] + 16 >> 5)
                ks[c] = k - 1 if k and sums[c] < 1 << k + 4 else k + 1 if sums[c] >= 1 << k + 5 and k < 24 else k
    put(0, 1, 1)
    low, span = (low >> 23) + 1 << 23, 1  # a number surely within what is left, and zeros
    put(0, 1, 1)
    return bytes(out) + b"\0"


def raw(x, bits):
    """The samples as they are in a WAV file"""
    return bytes(v + 128 for v in x) if bits == 8 else array.array("h", x).tobytes() if bits == 16 else b"".join(v.to_bytes(3, "little", signed=True) for v in x)


def frame(x, channels, bits, level, version, wide=False, plain=False):
    """One of the parts that can be unpacked on their own. plain: never says that it is silent or the same on both sides"""
    left, right = x[0::channels], x[-1 % channels::channels]
    y = list(map(sub, right, left))
    x0 = [v + int(d / 2) for v, d in zip(left, y)]
    says = 0 if plain or bits != 16 else (not any(left)) if channels == 1 else (not any(left)) | (not any(right)) << 1 | (not any(y)) << 2
    if says & 3 == 3 or channels == 1 and says:
        parts = []
    elif channels == 1 or says & 4:
        parts = [foretold(x0, [0] * len(x0), version, wide)]
    elif version < 3950:
        parts = [foretold(v, [0] * len(v), version, wide) for v in (x0, y)]
    else:
        parts = [foretold(y, [0, *x0[:-1]], version, wide), foretold(x0, y, version, wide)]
    for taps, shift in NETS[level]:
        parts = [learned(p, taps, shift, version, wide) for p in parts]
    sum32 = zlib.crc32(raw(x, bits)) >> 1
    return struct.pack(">I", sum32 | 1 << 31) + struct.pack(">I", says) + packed(parts, version) if says else struct.pack(">I", sum32) + packed(parts, version)


def wave(x, hz, channels, bits):
    size = len(x) * bits // 8
    return struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", size + 36, b"WAVE", b"fmt ", 16, 1, channels, hz, hz * channels * bits // 8, channels * bits // 8, bits, b"data", size)


def names(title, artist, cover=0, header=True, first=True):
    """The tag at the end of a file, with a cover of so many bytes: first, or last"""
    def item(key, data, kind=0): return struct.pack("<II", len(data), kind) + key + b"\0" + data
    texts = [item(b"Year", b"1999"), item(b"Artist", artist.encode()), item(b"Title", title.encode())]
    picture = [item(b"Cover Art (Front)", b"cover.jpg\0" + b"\xff\xd8\xff\xe0MAC " * (cover // 8 + 1), 2)] if cover else []
    items = b"".join(picture + texts if first else texts + picture)
    ends = [b"APETAGEX" + struct.pack("<IIII", 2000, len(items) + 32, len(texts + picture), header << 31 | k << 29) + bytes(8) for k in (1, 0)]
    return (ends[0] if header else b"") + items + ends[1]


def id3v1(title, artist):
    return b"TAG" + title.encode("latin1", "replace")[:30].ljust(30, b"\0") + artist.encode("latin1", "replace")[:30].ljust(94, b"\0") + b"\xff"


def ape(x, hz, channels=2, bits=16, level=2000, version=3990, per=73728, wide=False, plain=False, spare=0, header=None, more=b"", long=0, times=1):
    """The file. x: samples, one channel after the other; per: samples a frame (a matter of the version before 3.98); wide: sums as
    versions 5.01 to 8.51 had them for 24 bits; spare: places in the table that are not used;
    header: of the WAV file, None = there was none; more: what that had behind the sound; long: bytes added to the parts of
    the header; times: how often the whole sound comes, which has to fill its frames then"""
    if version < 3980:
        per = 294912 if version >= 3950 else 73728
    total = len(x) // channels
    frames = [frame(x[i * channels:(i + per) * channels], channels, bits, level, version, wide, plain) for i in range(0, total, per)] * times
    last = total * times - (len(frames) - 1) * per
    flags = {8: 1, 24: 8}.get(bits, 0) | 2 | (0 if header else 32)
    header = header or b""
    count = len(frames) + spare
    if version >= 3980:
        start = 52 + long + 24 + long + 4 * count + len(header)
    else:
        start = 32 + 4 + 4 + len(header) + 4 * count
        flags |= 4 | 16
    places, at = [], start
    for f in frames:
        places.append(at)
        at += len(f)
    sound = b"".join(frames)
    sound += bytes(-len(sound) % 4 + 4)
    sound = struct.pack(f"<{len(sound) // 4}I", *struct.unpack(f">{len(sound) // 4}I", sound))
    table = struct.pack(f"<{count}I", *places, *[0] * spare)
    if version >= 3980:
        head = struct.pack("<4sHHIIIIIII16s", b"MAC ", version, 0, 52 + long, 24 + long, len(table), len(header), len(sound), 0, len(more), bytes(16)) + bytes(long)
        head += struct.pack("<HHIIIHHI", level, flags, per, last, len(frames), bits, channels, hz) + bytes(long) + table + header
    else:
        head = struct.pack("<4sHHHHIIIII", b"MAC ", version, level, flags, channels, hz, len(header), len(more), len(frames), last)
        head += struct.pack("<II", 0, count) + header + table
    return head + sound + more


def read(name):
    """Samples, rate, channels and bits of a plain WAV file"""
    data = open(name, "rb").read()
    at, bits = 12, 0
    while data[at:at + 4] != b"data":
        if data[at:at + 4] == b"fmt ":
            channels, hz, bits = struct.unpack("<HI6xH", data[at + 10:at + 24])
        at += 8 + int.from_bytes(data[at + 4:at + 8], "little")
    data = data[at + 8:at + 8 + int.from_bytes(data[at + 4:at + 8], "little")]
    if bits == 24:
        return [int.from_bytes(data[i:i + 3], "little", signed=True) for i in range(0, len(data) - 2, 3)], hz, channels, bits
    return [v - 128 for v in data] if bits == 8 else list(array.array("h", data)), hz, channels, bits


if __name__ == "__main__":
    sound = read(sys.argv[1])
    said = {k: eval(v) for k, v in (a.split("=", 1) for a in sys.argv[3:])}
    open(sys.argv[2], "wb").write(ape(*sound, **said))
