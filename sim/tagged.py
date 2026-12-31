"""The names of a song around (or without) its sound, in every way that programs write them. id3.py has the ID3v2 tags."""
import struct

import id3
from mp4 import box, full, u32

FIELDS = "title artist band album genre track disc".split()


def wide(s): return s.encode("utf-16le")


def comments(said, more=()):
    """A list of comments as Vorbis has them. said: by our names; more: whole ones"""
    words = dict(title="TITLE", artist="Artist", band="ALBUMARTIST", album="Album", genre="GENRE", track="TRACKNUMBER", disc="discnumber")
    all_ = [f"{words[k]}={v}".encode() for k, v in said.items()] + [m if isinstance(m, bytes) else m.encode() for m in more]
    return struct.pack("<I", 9) + b"a program" + struct.pack("<I", len(all_)) + b"".join(struct.pack("<I", len(c)) + c for c in all_)


def flac(said, sound=b"", cover=0, more=(), last=False):
    def block(kind, body, end=False): return bytes([kind | end << 7]) + len(body).to_bytes(3, "big") + body
    out = b"fLaC" + block(0, struct.pack(">HH", 4096, 4096) + bytes(6) + bytes.fromhex("0ac442f0") + bytes(20))
    if cover:
        out += block(6, bytes(cover))
    return out + block(4, comments(said, more), last) + (b"" if last else block(1, bytes(100), True)) + sound


def ogg(said, sound=b"", more=(), page=4080):
    """page: bytes of the comments in each"""
    def pack(body, n, flags=0, end=True):
        lacing = [255] * (len(body) // 255) + ([len(body) % 255] if end else [])
        return b"OggS\0" + bytes([flags]) + bytes(8) + struct.pack("<III", 7, n, 0) + bytes([len(lacing)]) + bytes(lacing) + body
    head = b"\1vorbis" + struct.pack("<IBIIIIBB", 0, 2, 44100, 0, 128000, 0, 0xB8, 1)
    text = b"\3vorbis" + comments(said, more) + b"\1"
    pieces = [text[i:i + page] for i in range(0, len(text), page)]
    return pack(head, 0, 2) + b"".join(pack(p, i + 1, bool(i), i == len(pieces) - 1) for i, p in enumerate(pieces)) + sound


def ape(said, cover=0, header=True):
    words = dict(title="Title", artist="Artist", band="Album Artist", album="ALBUM", genre="Genre", track="Track", disc="Disc")
    items = b"".join(struct.pack("<II", len(v.encode()), 0) + words[k].encode() + b"\0" + v.encode() for k, v in said.items())
    if cover:
        items = struct.pack("<II", len(bytes(cover)), 2) + b"Cover Art (Front)\0" + bytes(cover) + items
    def end(flags): return b"APETAGEX" + struct.pack("<IIII", 2000, len(items) + 32, len(said) + bool(cover), flags) + bytes(8)
    return (end(0xA0000000) if header else b"") + items + end(header << 31)


def id3v1(title="", artist="", album="", track=0, genre=255, code="latin1"):
    def text(s, n): return s.encode(code)[:n].ljust(n, b" " if code == "latin1" else b"\0")
    return b"TAG" + text(title, 30) + text(artist, 30) + text(album, 30) + b"1999" + (text("", 28) + bytes([0, track]) if track else text("a comment", 30)) + bytes([genre])


def id3v2(said, version=3, text=id3.utf16, sound=b"", cover=0, last=False, **k):
    """cover: so many bytes of a picture, before the names or, last, behind them"""
    ids = dict(title="TT2 TIT2", artist="TP1 TPE1", band="TP2 TPE2", album="TAL TALB", genre="TCO TCON", track="TRK TRCK", disc="TPA TPOS")
    frames = [x for f, v in said.items() for x in (ids[f].split()[version > 2], text(v))]
    if cover:
        picture = ["PIC" if version == 2 else "APIC", id3.cover(cover)]
        frames = frames + picture if last else picture + frames
    return id3.tag(version, *frames, **k) + sound


def wav(said, sound=bytes(64), first=False, tag=b"", kind=b"id3 "):
    ids = dict(title=b"INAM", artist=b"IART", album=b"IPRD", genre=b"IGNR", track=b"ITRK")
    def chunk(k, body): return k + struct.pack("<I", len(body)) + body + bytes(len(body) & 1)
    names = chunk(b"LIST", b"INFO" + chunk(b"ISFT", b"a program") + b"".join(chunk(ids[k], v if isinstance(v, bytes) else v.encode() + b"\0") for k, v in said.items())) if said else b""
    data, names = chunk(b"data", sound), names + (chunk(kind, tag) if tag else b"")
    body = b"WAVE" + chunk(b"fmt ", struct.pack("<HHIIHH", 1, 2, 44100, 176400, 4, 16)) + (names + data if first else data + names)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def m4a(said, sound=bytes(64), first=True, meta=full, cover=0, long=False):
    ids = dict(title="\xa9nam", artist="\xa9ART", band="aART", album="\xa9alb", genre="\xa9gen")
    def data(kind, v): return box("data", u32(kind, 0), v)
    items = [box(ids[k], data(1, v.encode())) for k, v in said.items() if k in ids and not isinstance(v, int)]
    if isinstance(said.get("genre"), int):
        items.append(box("gnre", data(0, struct.pack(">H", said["genre"] + 1))))
    if cover:
        items.insert(0, box("covr", data(13, bytes(cover))))
    for k, name in (("track", "trkn"), ("disc", "disk")):
        if k in said:
            items.append(box(name, data(0, struct.pack(">HHH", 0, int(said[k].split("/")[0]), 12) + bytes(2 * (k == "track")))))
    moov = box("moov", full("mvhd", bytes(96)), box("trak", full("tkhd", bytes(80))), box("udta", meta("meta", full("hdlr", u32(0), b"mdirappl", bytes(9)), box("ilst", *items), box("free", bytes(50)))))
    mdat = box("mdat", sound, wide=long)
    return box("ftyp", b"M4A ", u32(0), b"M4A mp42") + (moov + mdat if first else mdat + moov)


def wma(said, sound=bytes(64), first=(), cover=0):
    def guid(s): return bytes.fromhex(s)
    def part(g, body): return g + struct.pack("<Q", len(body) + 24) + body
    t, a = [wide(said.get(k, "") + "\0") for k in ("title", "artist")]
    main = part(guid("3326b2758e66cf11a6d900aa0062ce6c"), struct.pack("<5H", len(t), len(a), 0, 0, 0) + t + a)
    words = dict(album="WM/AlbumTitle", band="WM/AlbumArtist", genre="WM/Genre", track="WM/TrackNumber", disc="WM/PartOfSet")
    def item(name, kind, v): return struct.pack("<H", len(wide(name)) + 2) + wide(name) + b"\0\0" + struct.pack("<HH", kind, len(v)) + v
    items = [item("WM/Picture", 1, bytes(cover))] * bool(cover) + [item(words[k], 3, struct.pack("<I", v)) if isinstance(v, int) else item(words[k], 0, wide(v + "\0")) for k, v in said.items() if k in words]
    more = part(guid("40a4d0d207e3d21197f000a0c95ea850"), struct.pack("<H", len(items)) + b"".join(items))
    head = b"".join([*first, main, more, part(bytes(range(16)), bytes(70))])
    return guid("3026b2758e66cf11a6d900aa0062ce6c") + struct.pack("<QI", len(head) + 30, 3) + b"\1\2" + head + sound
