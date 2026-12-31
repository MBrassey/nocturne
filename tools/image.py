#!/usr/bin/env python3
"""Build the firmware image that starts Nocturne at power-on, from a copy of the player's own firmware.

  image.py ORIGINAL.lfi -o NEW.lfi

The original system stays inside and goes on working. The player's boot program refuses an image whose size is not exactly the one
that it was given at the factory. So room is made by shortening the pictures and the voice of a dictionary that came along unused:
none of the original's menus offers it, and its words are missing. That is room for 6 MB. A player that came with another version of
the original system may expect another size: then a file of zeros fills the image up, or the dictionary gets shorter still. Anything
unexpected in the original stops the build."""
import argparse
import hashlib
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAGIC, DIR, DIR_END, SEC = 0x0FF0AA55, 0x200, 0x2000, 512
DONORS = ("STUDY   STY", "VHEAD   DIC")
SHORTENED = (*DONORS, "874L    TBL", "1253L   TBL", "1255L   TBL", "1257L   TBL", "1254L   TBL", "1256L   TBL")  # by any version so far
KER_INIT = "d7656abea3d5bab031962609501b4b41e8e875e18f82a984d009c02fd9a8e50d"
KEPT = slice(0x800, 0x1200)  # where the loader keeps the original KER_INIT (os/boot/stub.ld)
OWN = ((0x28, 0x38), (0x4F, 0x80))  # fields of the header that belong to the single player
SUMS = ((0x10, 0x14), (0x1FE, 0x200))  # in the header: of the list of files, and of the header itself
FILLER = "NOCFILL BIN"  # zeros, for a player that expects a larger image
MARK = re.compile("NOC([0-9A-F]{8})")  # the name of a note: see came_with
ADD = (("A02OS   BIN", "os/a02os.bin", 0x17E00), ("NOCMORE BIN", "os/more.bin", 0x8000), ("NOCSIDE BIN", "os/side.bin", 0x3000),
       ("NOCBOOT ART", "os/art/boot.art", 0x5600), ("NOCWALL ART", "os/art/wallpaper.art", 0x2A00),
       # read by the running system when they are needed (os/src/load.h)
       ("NOCMP3  COD", "os/parts/mp3.bin", 0x5000), ("NOCAAC  COD", "os/parts/aac.bin", 0x5000), ("NOCFLAC COD", "os/parts/flac.bin", 0x5000),
       ("NOCOGG  COD", "os/parts/vorbis.bin", 0x5000), ("NOCWMA  COD", "os/parts/wma.bin", 0x5000), ("NOCAPE  COD", "os/parts/ape.bin", 0x5000),
       ("NOCFILM COD", "os/parts/film.bin", 0x5000), ("NOCRADIOCOD", "os/parts/radio.bin", 0x1800),
       ("NOCSTARTCOD", "os/parts/start.bin", 0x5000),
       ("NOCMP2  COD", "os/parts/mp2.bin", 0x5000),
       ("NOCPHOTOAPP", "os/parts/photos.bin", 0x2A00), ("NOCVIDEOAPP", "os/parts/videos.bin", 0x2A00), ("NOCBOOKSAPP", "os/parts/books.bin", 0x2A00),
       *((f"NOCPHOT{i}APP", f"os/parts/photos{i}.bin", 0x1000) for i in range(6)), ("NOCBOOK0APP", "os/parts/books_open.bin", 0x1400),
       ("NOCMEMOSAPP", "os/parts/memos.bin", 0x2A00), ("NOCRECORAPP", "os/parts/recorder.bin", 0x2A00), ("NOCCLOCKAPP", "os/parts/clockapp.bin", 0x2A00),
       ("NOCTONE APP", "os/parts/toneapp.bin", 0x2A00), ("NOCLIBRAAPP", "os/parts/libapp.bin", 0x2A00),
       *((f"NOCLIBA{i}APP", f"os/parts/libapp{i}.bin", 0x800) for i in range(3)), ("NOCLIBAWAPP", "os/parts/libapp_words.bin", 0x400),
       ("NOCRADIOAPP", "os/parts/radioapp.bin", 0x2A00),
       ("NOCFILESAPP", "os/parts/files.bin", 0x2A00), *((f"NOCFILE{i}APP", f"os/parts/files{i}.bin", 0x1200) for i in range(2)),
       ("NOCFASK APP", "os/parts/fileask.bin", 0x2A00), ("NOCFJOB APP", "os/parts/filejob.bin", 0x2A00),
       ("NOCCARD APP", "os/parts/card.bin", 0x2A00), ("NOCSTEPSAPP", "os/parts/stepsapp.bin", 0x2A00),
       ("NOCCOPY APP", "os/parts/usbapp.bin", 0x2A00), ("NOCCOPY0APP", "os/parts/usb_once.bin", 0x1400), ("NOCCOPY1APP", "os/parts/usbalarm.bin", 0xA00),
       ("NOCHELP TXT", "os/parts/help.bin", 0x1000),
       *((f"NOCCOVE{i + 1}APP", f"os/parts/cover{part}.bin", 0x2400) for i, part in enumerate(("find", "jpeg", "more", "keep", "png", "book", "film"))))


class Bad(Exception):
    pass


def sum32(b):
    return sum(struct.unpack(f"<{len(b) // 4}I", b)) & 0xFFFFFFFF


def sum16(b):
    return sum(struct.unpack(f"<{len(b) // 2}H", b)) & 0xFFFF


def pad(b):
    return b + bytes(-len(b) % SEC)


def parse(lfi):
    """[name, raw directory entry, contents] of every file; every checksum is verified."""
    if len(lfi) % SEC or len(lfi) < DIR_END or struct.unpack_from("<I", lfi)[0] != MAGIC:
        raise Bad("not a firmware image")
    if sum16(lfi[:0x1FE]) != struct.unpack_from("<H", lfi, 0x1FE)[0]:
        raise Bad("header checksum")
    if sum32(lfi[DIR:DIR_END]) != struct.unpack_from("<I", lfi, 0x10)[0]:
        raise Bad("directory checksum")
    files, at = [], DIR_END // SEC
    for i in range(DIR, DIR_END, 32):
        e = lfi[i:i + 32]
        if not e[0]:
            break
        sec, size, chk = struct.unpack_from("<II4xI", e, 16)
        body = lfi[sec * SEC:sec * SEC + size]
        if sec != at or size % SEC or len(body) != size or sum32(body) != chk:
            raise Bad(f"file {e[:11]!r}")
        at += size // SEC
        files.append([e[:11].decode("latin1"), e, body])
    if at * SEC != len(lfi):
        raise Bad("size")
    return files


def build(head, files):
    out, directory, at = bytearray(), bytearray(), DIR_END // SEC
    for name, entry, body in files:
        e = bytearray(entry)
        e[:11] = name.encode("latin1")
        struct.pack_into("<II", e, 16, at, len(body))
        struct.pack_into("<I", e, 28, sum32(body))
        directory += e
        out += body
        at += len(body) // SEC
    directory += bytes(DIR_END - DIR - len(directory))
    head = bytearray(head)
    struct.pack_into("<I", head, 0x10, sum32(bytes(directory)))
    struct.pack_into("<H", head, 0x1FE, sum16(bytes(head[:0x1FE])))
    return bytes(head + directory + out)


def make(orig, sectors=None, came=None):
    """`orig` with Nocturne in it. `sectors`: how large the image has to be, if not as large as `orig`. `came`: the SHA-256 of the system
    that the player came with, if that was another one; the image says so from then on."""
    files, sectors = parse(orig), sectors or len(orig) // SEC
    if build(orig[:SEC], files) != orig:
        raise Bad("the original cannot be rebuilt exactly")
    names = [f[0] for f in files]
    if any(n in names for n, _, _ in ADD):
        raise Bad("this copy already contains Nocturne; the untouched original is needed")
    by = {f[0]: f for f in files}
    stub = bytearray((ROOT / "os/boot/stub.bin").read_bytes())
    if len(stub) < KEPT.stop or any(stub[KEPT]):
        raise Bad("os/boot/stub.bin is not a loader")
    if hashlib.sha256(by["KER_INITBIN"][2]).hexdigest() != KER_INIT:
        raise Bad("the startup code differs from the version this loader was made for")
    if not all(n in names[:16] for n in ("KER_TEXTBIN", "KER_DATABIN", "KER_INITBIN")):
        raise Bad("directory order")
    stub[KEPT] = by["KER_INITBIN"][2]
    by["KER_INITBIN"][2] = pad(bytes(stub))
    entry = by[DONORS[0]][1]
    for name, path, limit in ADD:
        body = pad((ROOT / path).read_bytes())
        if not 0 < len(body) <= limit:
            raise Bad(f"{path} is {'too big' if body else 'empty'}")
        files.append([name, entry, body])
    if came:
        files.append([f"NOC{came[:8].upper()}", entry, pad(f"This player came with another version of its system: {came[:8]}\n".encode())])
    new = sized(orig[:SEC], files, sectors)
    changed = {a[0] for a, b in zip(parse(orig), parse(new)) if a[2] != b[2]}
    if len(new) != sectors * SEC or not changed <= {"KER_INITBIN", *DONORS}:
        raise Bad("the original system would be damaged")
    return new


def sized(head, files, sectors):
    """A firmware image of exactly that size. What is too much comes off the unused dictionary, what is missing are zeros at the end."""
    by, extra = {f[0]: f for f in files}, DIR_END + sum(len(f[2]) for f in files) - sectors * SEC
    if extra < 0:
        files, extra = [*files, [FILLER, by[DONORS[0]][1], bytes(-extra)]], 0
    for n in DONORS:
        take = min(extra, len(by[n][2]) - SEC)
        by[n][2] = by[n][2][:len(by[n][2]) - take]
        extra -= take
    if extra:
        raise Bad("not enough room")
    if len(files) * 32 >= DIR_END - DIR:
        raise Bad("directory is full")
    return build(head, files)


def fitted(orig, sectors):
    """The original system alone, for a player that expects another size."""
    return orig if len(orig) == sectors * SEC else sized(orig[:SEC], parse(orig), sectors)


# ---------- what is on a player ----------

def entries(lfi):
    """(name, bytes, sum) of every file in the list at the beginning of a firmware image. None if the list is not intact."""
    if len(lfi) < DIR_END or struct.unpack_from("<I", lfi)[0] != MAGIC or sum16(lfi[:0x1FE]) != struct.unpack_from("<H", lfi, 0x1FE)[0] \
            or sum32(lfi[DIR:DIR_END]) != struct.unpack_from("<I", lfi, 0x10)[0]:
        return None
    return [(lfi[i:i + 11].decode("latin1"), *struct.unpack_from("<I4xI", lfi, i + 20)) for i in range(DIR, DIR_END, 32) if lfi[i]]


def length(lfi):
    """Bytes of the whole image that begins with this list, None if the list is not intact."""
    files = entries(lfi)
    return None if files is None else DIR_END + sum(size for _, size, _ in files)


def common(lfi):
    """The header without what differs between players that have the same system."""
    b = bytearray(lfi[:SEC])
    for a, e in OWN + SUMS:
        b[a:e] = bytes(e - a)
    return b


def whose(lfi, orig):
    """What the list at the beginning of `lfi` belongs to: "original" (this one), "nocturne" (any version of it, older or newer, in this
    original), "other" (another system) or None (it is not intact). The list has the sum of every file, so this is sure even if the
    files themselves are not complete."""
    files = entries(lfi)
    if files is None:
        return None
    if lfi[DIR:DIR_END] == orig[DIR:DIR_END] and common(lfi) == common(orig):
        return "original"
    old = {name: body for name, _, body in parse(orig)}

    def known(name, size, total):
        if name == ADD[0][0] or name.startswith("NOC") or name == "KER_INITBIN":  # the last one is the loader
            return True
        was = old.get(name, b"")
        return (size == len(was) or name in SHORTENED and 0 < size < len(was)) and sum32(was[:size]) == total
    return "nocturne" if ADD[0][0] in [name for name, *_ in files] and all(known(*f) for f in files) else "other"


def kind(lfi, orig):
    """(what whose() says, True if nothing of it is missing or damaged)"""
    who = whose(lfi, orig)
    try:
        parse(lfi)
    except Bad:
        return who, False
    return "other" if who == "original" and personal(orig, lfi) != lfi else who, True


def came_with(lfi):
    """The first 8 digits of the SHA-256 of the system that this player came with, if a note in the list says that it was another one."""
    return next((m[1].lower() for m in (MARK.fullmatch(name) for name, *_ in entries(lfi) or ()) if m), None)


def version(lfi):
    """Of the Nocturne in this complete image, or "" if it cannot be found."""
    for name, _, body in parse(lfi):
        if name in (ADD[0][0], ADD[1][0], ADD[2][0]):
            found = re.search(rb"(?<![0-9.])(\d{1,2}\.\d{1,2}\.\d{1,2})\0", body)
            if found:
                return found[1].decode()
    return ""


def personal(lfi, head):
    """`lfi` with the fields of its own that a player has in the header `head`."""
    b = bytearray(lfi)
    for a, e in OWN:
        b[a:e] = head[a:e]
    struct.pack_into("<H", b, 0x1FE, sum16(bytes(b[:0x1FE])))
    parse(bytes(b))
    return bytes(b)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("original", type=Path)
    ap.add_argument("-o", "--output", type=Path, required=True)
    a = ap.parse_args()
    try:
        new = make(a.original.read_bytes())
    except (Bad, KeyError) as e:
        sys.exit(f"Not built: {e}")
    a.output.write_bytes(new)
    print(f"{a.output}: {len(new) // SEC} sectors, same size as the original")
