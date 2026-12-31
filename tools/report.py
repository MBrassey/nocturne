"""A text about a player that Nocturne does not know, for whoever can teach it to, or about one whose storage needs a repair. It holds only
numbers that describe the player's inside, and check sums: nothing of the maker's programs, and nothing about the person."""
import hashlib
from datetime import date

import bootlogo
import copies
import image

WHERE = "https://github.com/MBrassey/nocturne/issues"
UNKNOWN, DAMAGED = "a music player that Nocturne does not know yet", "the storage of a music player that needs a repair"
TOP = f"""This file describes {{}}.
Please send it to the person who gave you Nocturne, or put it into a new message at
{WHERE}
It holds only numbers about the inside of the player. There is nothing in it about you, your music or your computer.
"""


def short(b):
    return hashlib.sha256(b).hexdigest()[:8]


def table(items, columns):
    items = list(items)
    return ["  " + "  ".join(items[i:i + columns]) for i in range(0, len(items), columns)]


def boot_copy(n, d, bad):
    """The program's own sizes, the player's connections and its storage chip; of everything else the sums"""
    says = bootlogo.says(d, bad)
    out = [f"Boot program, copy {n}: " + {None: "not complete", 0: "another one"}.get(says, f"the known one, for a system of {says} sectors")]
    if bad:
        out.append("  could not be read: " + ", ".join(f"page {i} (answer {a})" for i, a in bad))
    out += [f"  {at:03x}: {d[at:at + 16].hex(' ')}" for at in (0, *range(0x40, 0xD0, 16), 0x1F0)]
    out.append("  sums of its sectors:")
    return out + table((short(d[i:i + 512]) for i in range(0, bootlogo.SECS * 512, 512)), 12)


def system(lfi):
    files = image.entries(lfi)
    out = [f"System: {len(lfi) // 512} sectors read, SHA-256 {hashlib.sha256(lfi).hexdigest()}", f"  header: {lfi[:32].hex(' ')}"]
    if files is None:
        return out + ["  its list of files is not intact"]
    at, bodies = image.DIR_END, []
    for name, size, total in files:
        body = lfi[at:at + size]
        good = len(body) == size and not size % 4 and image.sum32(body) == total
        bodies.append(f"{ascii(name)[1:-1]} {size:9d} {short(body)}{'' if good else ' damaged'}")
        at += size
    return out + [f"  {len(files)} files, {at // 512} sectors by its list:"] + table(bodies, 3)


def text(version, why, storage=None, boot=None, lfi=None, tables=()):
    out = [TOP.format(DAMAGED if tables else UNKNOWN), f"Installer: Nocturne {version}, {date.today()}", f"Reason: {why}"]
    if storage is not None:
        out.append(f"Answer of the chip check: {storage[:64].hex(' ')}")
    for n, (d, bad) in enumerate(boot or (), 1):
        out += boot_copy(n, d, bad)
    if lfi is not None:
        out += system(lfi)
    if tables:
        out += ["Tables of its storage:", *(f"  {line}" for line in tables)]
    return "\n".join(out) + "\n"


def save(version, why, **facts):
    """The file, where people find it, or None if it could not be written. The same is not written twice."""
    folder, new = copies.documents() / "Nocturne", text(version, why, **facts).encode()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for n in ["", *(f" ({i})" for i in range(2, 100))]:
            path = folder / f"{'Damaged storage' if facts.get('tables') else 'Unknown player'} {date.today()}{n}.txt"
            if not path.exists():
                path.write_bytes(new)
            if path.read_bytes() == new:
                return path
    except OSError:
        pass
    return None
