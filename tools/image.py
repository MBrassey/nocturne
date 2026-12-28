#!/usr/bin/env python3
"""Build the firmware image that starts Nocturne at power-on, from a copy of the player's own firmware.

  image.py ORIGINAL.lfi -o NEW.lfi

The original system stays inside and complete, except for text tables of four languages (Thai, Greek,
Hebrew, Baltic) that make room: the player refuses an image whose size is not exactly the original one.
Anything unexpected in the original stops the build."""
import argparse
import hashlib
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAGIC, DIR, DIR_END, SEC = 0x0FF0AA55, 0x200, 0x2000, 512
DONORS = ("874L    TBL", "1253L   TBL", "1255L   TBL", "1257L   TBL")
KER_INIT = "d7656abea3d5bab031962609501b4b41e8e875e18f82a984d009c02fd9a8e50d"
KEPT = slice(0x800, 0x1200)  # where the loader keeps the original KER_INIT (os/boot/stub.ld)
ADD = (("A02OS   BIN", "os/a02os.bin", 0x17E00), ("NOCBOOT ART", "os/art/boot.art", 0x5600), ("NOCWALL ART", "os/art/wallpaper.art", 0x2A00))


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


def make(orig):
    files = parse(orig)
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
    entry = by["874L    TBL"][1]
    for name, path, limit in ADD:
        body = pad((ROOT / path).read_bytes())
        if len(body) > limit:
            raise Bad(f"{path} is too big")
        files.append([name, entry, body])
    if len(files) * 32 >= DIR_END - DIR:
        raise Bad("directory is full")
    extra = DIR_END + sum(len(f[2]) for f in files) - len(orig)
    for n in DONORS:
        take = min(extra, len(by[n][2]) - SEC)
        by[n][2] = by[n][2][:len(by[n][2]) - take]
        extra -= take
    if extra:
        raise Bad("not enough room")
    new = build(orig[:SEC], files)
    changed = {a[0] for a, b in zip(parse(orig), parse(new)) if a[2] != b[2]}
    if len(new) != len(orig) or not changed <= {"KER_INITBIN", *DONORS}:
        raise Bad("the original system would be damaged")
    return new


def other_directory(lfi, orig):
    """True if `lfi` starts with a valid list of files that is neither this original's nor Nocturne's."""
    if struct.unpack_from("<I", lfi)[0] != MAGIC or sum16(lfi[:0x1FE]) != struct.unpack_from("<H", lfi, 0x1FE)[0] \
            or sum32(lfi[DIR:DIR_END]) != struct.unpack_from("<I", lfi, 0x10)[0]:
        return False
    entries = [lfi[i:i + 32] for i in range(DIR, DIR_END, 32) if lfi[i]]
    names, old = [e[:11].decode("latin1") for e in entries], [f[0] for f in parse(orig)]
    size = DIR_END + sum(struct.unpack_from("<I", e, 20)[0] for e in entries)
    return size != len(orig) or names not in (old, old + [n for n, _, _ in ADD])


def made_from(lfi, orig):
    """True if `lfi` is this original with any version of Nocturne in it."""
    old, new = parse(orig), parse(lfi)
    if [f[0] for f in new] != [f[0] for f in old] + [n for n, _, _ in ADD]:
        return False
    for (name, _, a), (_, _, b) in zip(old, new):
        same = b[KEPT] == a if name == "KER_INITBIN" else a.startswith(b) if name in DONORS else a == b
        if not same:
            return False
    return True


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
