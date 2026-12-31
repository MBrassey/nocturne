"""Builds ID3 tags, which hold the names of a song, in the different ways that programs write them."""
import struct


def latin(s): return b"\0" + s.encode("latin1")
def utf16(s): return b"\1\xff\xfe" + s.encode("utf-16le")
def utf16be(s): return b"\2" + s.encode("utf-16be")
def utf8(s): return b"\3" + s.encode()
def size7(n): return bytes([n >> 21 & 127, n >> 14 & 127, n >> 7 & 127, n & 127])


def unsync(b):
    """With a zero behind each 0xff that looks like the beginning of sound"""
    out = bytearray()
    for i, c in enumerate(b):
        out.append(c)
        if c == 0xff and (i + 1 == len(b) or b[i + 1] == 0 or b[i + 1] >= 0xe0):
            out.append(0)
    return bytes(out)


def cover(n): return b"\0image/jpeg\0\3\0\xff\xd8\xff\xe0" + (b"\xff\0\x55" * (n // 3 + 1))[:n]


def tag(version, *frames, zeros=False, plain=False, footer=False, pad=0, more=b"", bits=0):
    """version: 2 to 4. frames: name, contents, ... zeros: unsync() was used; plain: sizes as version 3 has them, in version 4;
    more: about the tag itself; bits: those of each frame in version 4"""
    body = b""
    for name, data in zip(frames[::2], frames[1::2]):
        if version == 4 and zeros:
            data, bits = unsync(data), bits | 2
        size = len(data).to_bytes(3, "big") if version == 2 else struct.pack(">I", len(data)) if version == 3 or plain else size7(len(data))
        body += name.encode() + size + (b"" if version == 2 else bytes([0, bits if version == 4 else 0])) + data
    if zeros and version < 4:
        body = unsync(body)
    body = more + body + bytes(pad)
    head = bytes([version, 0, zeros << 7 | bool(more) << 6 | footer << 4]) + size7(len(body))
    return b"ID3" + head + body + (b"3DI" + head if footer else b"")


def ape(n, header=True):
    """The other kind, at the end of a file: with a cover of n bytes"""
    item = struct.pack("<II", n, 2) + b"Cover Art (Front)\0" + (b"\xff\xfb\x90\0" + bytes(60)) * (n // 64 + 1)
    item = item[:8 + 18 + n]
    ends = [b"APETAGEX" + struct.pack("<IIII", 2000, len(item) + 32, 1, header << 31 | k << 29) + bytes(8) for k in (1, 0)]
    return (ends[0] if header else b"") + item + ends[1]
