"""Builds MPEG-4 files around the blocks of an .aac file, in the different ways that programs write them."""
import struct

HZ = (96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000)
ORDER = ("stsd", "stts", "stsc", "stsz", "stco")


def u32(*v): return struct.pack(f">{len(v)}I", *v)


def box(kind, *parts, wide=False):
    n = sum(map(len, parts))
    return (u32(1) + kind.encode("latin1") + struct.pack(">Q", n + 16) if wide else u32(n + 8) + kind.encode("latin1")) + b"".join(parts)


def full(kind, *parts): return box(kind, bytes(4), *parts)  # with a version and flags


def adts(data):
    """The blocks of an .aac file, the number of its rate, and its channels"""
    blocks, at = [], 0
    while at < len(data):
        n = (data[at + 3] & 3) << 11 | data[at + 4] << 3 | data[at + 5] >> 5
        blocks.append(data[at + 7:at + n])
        at += n
    return blocks, data[2] >> 2 & 15, (data[2] & 1) << 2 | data[3] >> 6


def high(blocks, n=40):
    """The blocks as HE-AAC has them: with n bytes more, from which the high tones would be made"""
    out = []
    for b in blocks:
        bits = f"110{15:04b}{n - 14:08b}1101" + "0110" * (2 * n - 1) + "".join(f"{x:08b}" for x in b)
        bits += "0" * (-len(bits) % 8)
        out.append(int(bits, 2).to_bytes(len(bits) // 8, "big"))
    return out


def described(rate, channels, settings=None, short=False, quicktime=False):
    """What kind of sound it is"""
    def part(tag, body): return bytes([tag]) + (b"" if short else b"\x80\x80\x80") + bytes([len(body)]) + body
    settings = settings or struct.pack(">H", 2 << 11 | rate << 7 | channels << 3)
    es = full("esds", part(3, b"\0\2\0" + part(4, b"\x40\x15\0\x18\0" + u32(128000, 128000) + part(5, settings)) + part(6, b"\2")))
    head = bytes(7) + b"\1\0" + bytes([quicktime]) + bytes(6) + struct.pack(">HHHHI", channels, 16, 0, 0, (HZ[rate] & 0xffff) << 16)
    if quicktime:
        head += u32(1024, 2, 2 * channels, 2)
        es = box("wave", box("frma", b"mp4a"), box("mp4a", u32(0)), es, u32(8, 0))
    return box("mp4a", head, es)


def tables(kinds, sizes, chunks, places, order=ORDER, wide=False):
    runs = [u32(i + 1, n, 1) for i, n in enumerate(chunks) if not i or chunks[i - 1] != n]
    t = {"stsd": full("stsd", u32(len(kinds)), *kinds), "stts": full("stts", u32(1, len(sizes), 1024)), "stsc": full("stsc", u32(len(runs)), *runs),
         "stsz": full("stsz", u32(0, len(sizes), *sizes)),
         "stco": full("co64", u32(len(places)), struct.pack(f">{len(places)}Q", *places)) if wide else full("stco", u32(len(places), *places))}
    return box("stbl", *[t[k] for k in order])


def track(number, kind, hz, long, stbl, order=("mdhd", "hdlr", "minf"), more=b""):
    parts = {"mdhd": full("mdhd", u32(0, 0, hz, long), b"\x55\xc4\0\0"), "hdlr": full("hdlr", u32(0), kind.encode(), bytes(13)), "minf": box("minf", full("smhd", u32(0)), stbl)}
    return box("trak", full("tkhd", u32(0, 0, number, 0, long), bytes(60)), more, box("mdia", *[parts[k] for k in order]))


def other(kind, more=b""):
    """A track that is not sound"""
    return track(2, kind, 1000, 2000, tables([box("text" if kind == "text" else "mp4v", bytes(60))], [20, 20], [1, 1], [40, 60]), more=more)


def names(title, artist, meta=full, smpb=None):
    """smpb: as iTunes tells what its encoder has added: samples before the song, behind it, and the song's own"""
    def one(kind, text): return box(kind, box("data", u32(1, 0), text.encode()))
    numbers = [box("----", full("mean", b"com.apple.iTunes"), full("name", b"iTunSMPB"), box("data", u32(1, 0), " 00000000 {:08X} {:08X} {:016X}".format(*smpb).encode() + b" 00000000" * 8))] if smpb else []
    return box("udta", meta("meta", full("hdlr", u32(0), b"mdirappl", bytes(9)), box("ilst", one("\xa9nam", title), one("\xa9ART", artist), *numbers)))


def m4a(sound, said=b"", chunks=(22,), gap=0, first=True, big=False, kinds=None, before=b"", after=b"", mdia=("mdhd", "hdlr", "minf"), more=b"", clock=1000, **k):
    """The file. sound: from adts(); said: from names(); chunks: blocks in each, over and over; gap: bytes of something else between
    them; first: the tables are, before the sound; before, after: other tracks; more: boxes in the track; clock: how all tracks count a second; the rest
    as in tables()"""
    blocks, rate, channels = sound
    counts, left = [], len(blocks)
    while left:
        counts.append(min(left, chunks[len(counts) % len(chunks)]))
        left -= counts[-1]
    data, starts, at, end = [], [], 0, 0
    for n in counts:
        data += [b"\x5a" * gap, *blocks[at:at + n]]
        starts.append(end + gap)
        end += gap + sum(map(len, blocks[at:at + n]))
        at += n

    def moov(base):
        t = tables(kinds or [described(rate, channels)], [len(b) for b in blocks], counts, [base + s for s in starts], **k)
        return box("moov", full("mvhd", u32(0, 0, clock, len(blocks) * 1024 * clock // HZ[rate]), bytes(80)), before,
                   track(1, "soun", HZ[rate], len(blocks) * 1024, t, mdia, more), after, said)
    head = box("ftyp", b"M4A \0\0\2\0M4A mp42isom\0\0\0\0")
    base = len(head) + (16 if big else 8) + (len(moov(0)) if first else 0)
    return head + (moov(base) if first else b"") + box("mdat", *data, wide=big) + (b"" if first else moov(base))
