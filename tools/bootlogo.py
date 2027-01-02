"""The player's own boot program, and the picture that it shows first. The picture is kept behind that program, in two copies.

The program tells how large the system has to be that it starts, and refuses every other size.

The player takes the first copy if the sum of its program is right, else the second, and waits for the computer if both are bad.
The sum does not cover the picture. Only a player whose boot program is the known one is changed, one copy at a time, while the
other one has just been read and is right: next_step() says what comes when. The record in front of them, which leads to both, is
never written, and when going back the program is again what it was, byte for byte.

The sum is all that the player asks for, and it is right, too, if words have changed places. So a copy that is not kept as it was
written gets a wrong one: spoiled(). startable() says whether the player may restart.

patched(record, file) puts a program of Nocturne's own into the maker's, the safety net, and bare(record) takes it out again.

The start takes the picture from the first copy, whichever copy the program is from. The maker's program shows only picture(), and startup()
as noise. The final one of Nocturne's shows only startup(), and nothing instead of the other; the quiet one leaves it to the maker's. So both
are written together, and goal() refuses what does not belong together."""
import hashlib
import struct
from operator import mul
from pathlib import Path

import image

ROOT = Path(__file__).resolve().parent.parent
CODE, JOB = 0x134D00, 0x135000  # os/boot/page.ld
PROGRAM, PICTURE, SECS, PAGE = 0xB800, 128 * 160 * 2, 173, 8192
# What differs although the program is the same: its sum, the system's size, notes about the storage
FILLED = (0, 2), (8, 12), (0xC0, 0x100), (0x1F0, 0x1F4)
KNOWN = "15f84df794e0096fb6292bce66eec80d6bd93a597a78f9a25401e2d2a18ea31d"  # its fingerprint
MAGIC, MOST = 0xACCD, 0x20000  # and so many sectors the storage has for a system
MAKERS = "9ea8b73629c57ebaa437b1c6fba3dbffb53f78062866c842ef81987e066abdaf"  # the picture it comes with
PACKED = b"ART2"  # so begins startup()
BEHIND = bytes.fromhex("52455319008000a0") + bytes(8)
WRITE = 0x46
NETS = {"final": "net.bin", "quiet": "net_quiet.bin"}  # the programs of Nocturne's own, in os/boot
KIND = 0x1E0C  # a word in them: its highest bit is set in a quiet one (os/boot/net_entry.S)
RELEASED = False  # False: the final one is still being tried. `nocturne install` puts none on a player, and leaves one that is there alone
RESTART = "restart"  # see next_step()
READS = 3  # of a copy that does not seem right
CHANGES = "it changes"  # instead of the answer for a page: it was not the same at every reading


class Different(Exception):
    """This player is not changed."""


def startup():
    """The startup picture in all colours: struct startup in os/src/startup.h. The maker's program cannot show this."""
    b = (ROOT / "os/art/startup.pic").read_bytes()
    assert len(b) == PICTURE and b[:4] == PACKED
    return b


def picture(theme=0):
    """In one of the colours (kept.theme()), as the maker's program shows it"""
    b = startup()
    colours = struct.unpack_from("<256H", b, 512 * (1 + theme))
    return struct.pack(f">{PICTURE // 2}H", *(colours[i] for i in b[512 * 10:512 * 50]))


class Boot:
    """The boot area, through a session with either driver running."""

    def __init__(self, session):
        self.s = session
        session.write(CODE, (ROOT / "os/boot/page.bin").read_bytes())
        d = self.ask(0)
        copies, sectors, _pages = struct.unpack_from("<3H", d)
        self.blocks, self.order = struct.unpack_from("<4H", d, 16)[:copies], d[32:43]
        if copies != 2 or sectors not in (16, 32) or not 0 < self.blocks[0] < self.blocks[1] < 64 or len(set(self.order)) != 11 or max(self.order) > 63:
            raise Different("its boot area is arranged differently")

    def ask(self, *job):
        self.s.write(JOB, struct.pack("<4H", *job, *[0] * (4 - len(job))))
        return self.s.call(CODE)

    def read(self, copy):
        """(contents, pages that could not be read)"""
        out, bad = bytearray(), []
        for i, page in enumerate(self.order):
            r = struct.unpack_from("<II", self.ask(1, self.blocks[copy], page))
            if r != (1, 16):
                bad.append((i, r))
            out += b"".join(self.ask(2, 0, 0, at) for at in range(0, PAGE, 2048))
        return bytes(out[:SECS * 512]), bad

    def both(self):
        """What read() says of each copy. One that is not right is read again: that may be the fault of the reading. If it is never the
        same twice, the pages that differ are among those that could not be read."""
        got = []
        for copy in range(2):
            now = None
            for _ in range(READS):
                before, now = now, self.read(copy)
                if right(*now) or now == before:
                    break
            else:
                page = lambda i, d, bad: (d[i * PAGE:(i + 1) * PAGE], dict(bad).get(i))
                now[1].extend([(i, CHANGES) for i in range(len(self.order)) if page(i, *now) != page(i, *before)])
            got.append(now)
        return got


def makers(d):
    """`d` with the maker's program as it was"""
    return bare(d)


def program(d):
    """The program with the values that describe the player's inside, without the fields that differ anyway"""
    b = bytearray(d[:PROGRAM])
    for a, e in FILLED:
        b[a:e] = bytes(e - a)
    return bytes(b)


def fingerprint(d):
    return hashlib.sha256(program(makers(d))).hexdigest()


def starts(d):
    """How many sectors the system has to have that this boot program starts. 0: it is not the known program. None: it is not complete."""
    if len(d) < PROGRAM:
        return None
    total, magic, sectors = struct.unpack_from("<3H", d)
    if magic != MAGIC or not 0 < sectors * 512 <= len(d) or (image.sum16(d[2:sectors * 512]) + 0x1234) & 0xFFFF != total:
        return None
    size = struct.unpack_from("<I", d, 8)[0]
    return size if fingerprint(d) == KNOWN and image.DIR_END // 512 < size <= MOST else 0


def fits(d):
    """The sum of this copy is right, so the player takes it, whatever is in there."""
    total, _, sectors = struct.unpack_from("<3H", d)
    return any((image.sum16(d[2:n]) + 0x1234) & 0xFFFF == total for n in {PROGRAM, sectors * 512} if 2 < n <= len(d))


def spoiled(d):
    """`d` with a wrong sum: the player does not take it. Eight wrong bits at least would have to come together to make that right again."""
    return struct.pack("<H", (struct.unpack_from("<H", d)[0] + 0x5555) & 0xFFFF) + d[2:]


def content(b, copy, known=()):
    """What is in this copy, like b.read() of a Boot: one of `known`, as soon as a reading is that without a mistake, or what was read twice the
    same. None: nobody knows"""
    before = [(d, []) for d in known]
    for _ in range(2 * READS):
        now = b.read(copy)
        if now in before:
            return now
        before.append(now)
    return None


def arrived(b, copy, data):
    """This copy is what was written, byte for byte. If the sum of that is wrong on purpose: the player does not take this copy."""
    now = content(b, copy, [data])
    return now == (data, []) if fits(data) else bool(now) and not fits(now[0])


def startable(b, known):
    """The player starts with one of these, byte for byte. It takes the first copy if the sum of that is right, else the second."""
    for copy in range(2):
        now = content(b, copy, known)
        if not now or fits(now[0]):
            return now in [(d, []) for d in known]
    return False


def vague(d, bad):
    """This copy, as Boot.both() returns it, was never the same twice: nobody knows what is in it."""
    return any(a == CHANGES for _, a in bad)


def says(d, bad):
    """starts() for a copy. That it is another program has to be read twice: two mistakes can leave the sum as it was."""
    n = starts(d)
    return None if n == 0 and vague(d, bad) else n


def moved(d, other):
    """The program in `d` is the one in `other`, only some of its words have changed places. The sum does not show that, so the player would take it.
    Nobody makes such a program: it was not kept as it was written, and the computer stopped before it saw that"""
    words = lambda d: sorted(struct.unpack_from(f"<{PROGRAM // 2}H", d))
    return words(d) == words(other) or words(makers(d)) == words(makers(other))


def expected(copies):
    """The same for a player, by both copies. 0: another program, or one that cannot be read, or they do not agree. If the first one has
    Nocturne's picture, they did when that was written, so the second one is only damaged. So it is if it is the first one, but for the places of
    some words."""
    (one, two), (first, second) = (says(*g) for g in copies), copies
    if one == two or None in (one, two):
        return one or two or 0
    return one if right(*first) and (ours(shown(first[0])) or two == 0 and moved(second[0], first[0])) else 0


def known(d):
    return bool(starts(d)) and d[PROGRAM + PICTURE:][:16] == BEHIND


def right(d, bad):
    """The player starts from this copy, and its picture may be exchanged."""
    return not bad and known(d)


def unsure(copies):
    """None of them can be used, as Boot.both() returns them, but that may be the fault of the reading. It is certain if there is another
    program in the first one. The second one alone does not say so: see moved()."""
    return not any(right(*g) for g in copies) and says(*copies[0]) != 0 and any(vague(*g) for g in copies)


def shown(d):
    return d[PROGRAM:PROGRAM + PICTURE]


def light(pic):
    """How much brighter each of its pixels is than all of them on average"""
    v = [max(p >> 11, p >> 6 & 31, p & 31) for p in struct.unpack(f">{PICTURE // 2}H", pic)]
    average = sum(v) / len(v)
    return [x - average for x in v]


def ours(pic):
    """One of Nocturne's, of this or another version and in whatever colours: it is bright and dark in the same places. Two of ours
    agree to 98 percent and more, the one that the players come with to 24."""
    if pic.startswith(PACKED):
        return True
    a, b = light(pic), light(picture())
    return sum(map(mul, a, b)) > .8 * (sum(map(mul, a, a)) * sum(map(mul, b, b))) ** .5


def own(copies):
    """The pictures in these copies, as Boot.both() returns them, that the player came with"""
    return [shown(d) for d, bad in copies if right(d, bad) and not colourful(d) and not ours(shown(d))]


def damaged(pic, saved):
    """It is that picture, only a little of it was not kept when it was written"""
    return pic != saved and sum(a != b for a, b in zip(pic, saved)) < PICTURE // 100


def colourful(d):
    """The program in `d` shows startup(), and no other picture."""
    return modified(d) and not struct.unpack_from("<I", d, KIND)[0] >> 31


def fitting(d, theme=0):
    """Nocturne's picture for the program in `d`"""
    return startup() if colourful(d) else picture(theme)


def mixed(d):
    """The program in `d` cannot show the picture there."""
    return colourful(d) != shown(d).startswith(PACKED)


def goal(d, pic):
    """`d` with the picture `pic`."""
    assert known(d) and len(pic) == PICTURE
    d = d[:PROGRAM] + pic + d[PROGRAM + PICTURE:]
    if mixed(d):
        raise Different("its program cannot show the new one")
    return d


def nocturnes(d, theme=0, net="final"):
    """`d` as Nocturne wants it: with this program of its own (NETS) and the picture for that. None, or if it finds no place: the maker's
    alone, with the picture in this colour"""
    d, new = makers(d), b""
    if net:
        try:
            new = patched(d, NETS[net])
        except Different:
            pass
    if known(new) and new[PROGRAM + PICTURE:] == d[PROGRAM + PICTURE:]:  # nothing beyond the sum: a torn copy must not start with half of it
        return goal(new, fitting(new, theme))
    return goal(d, fitting(d, theme))


def modified(d):
    """There is a program of Nocturne's own in it."""
    return program(d) != program(makers(d))


def works(copy):
    """The player can start from this copy, as Boot.both() returns it. Its picture need not be right."""
    return not copy[1] and bool(starts(copy[0]))


def doubtful(got, seen, noted=False):
    """The player takes the first copy, and that has a program of Nocturne's of which nobody knows whether it runs on this player. seen:
    the player has started with it as it is now. What is in the second copy has run, see next_step(). noted: there was such a program in
    the first one, so it may be there still if that cannot be read"""
    (first, _), (second, _) = got
    if seen or noted and vague(*got[0]):
        return not seen
    return works(got[0]) and modified(first) and not (works(got[1]) and program(first) == program(second))


def next_step(got, want, seen):
    """What comes next: (which copy to write, its contents), RESTART, or None if both are as they are wanted.

    The player takes the first copy if its program is complete, else the second. So a program of Nocturne's that has never run on this
    player goes into the first one, while the second has one that has. Then the player has to start with it, and only after that the
    second copy gets it, too. No copy is written while the other one could not take over, unless there is nothing to lose in it.
    got: both copies as Boot.both() returns them, at least one is right(). want: the contents that each is to have"""
    (first, _), (second, _) = got
    good, sure = [right(*g) for g in got], not doubtful(got, seen)
    # from the only complete one that surely starts nothing is taken: the other one becomes complete first
    reserve = works(got[1]) and (good[1] or not good[0] or not sure)
    if sure and modified(second) and program(second) not in map(program, (first, *want)):
        # one of Nocturne's, of an earlier version perhaps, or a damaged one: the sum alone does not tell. First it gets what the player runs with
        good[1] = reserve = False
    if not (good[0] and first == want[0]) and (reserve or not works(got[0])):
        return 0, want[0]
    # the player starts from the first copy
    if good[1] and second == want[1]:
        return None
    if not modified(want[1]) and (sure or not works(got[1])) or sure and program(want[1]) == program(first):
        return 1, want[1]
    if sure and not good[1]:  # before the first one gets something new
        return 1, first
    return RESTART


def lock(block):
    """(place in the maker's writing driver, what is there, what locked() puts there)"""
    return ((0x534, "3af81110", bytes([0x40, 0xF2, block, 0x01])),  # the block: a constant instead of the list
            (0x560, "0078", b"\x01\x20"),                          # number of copies: one
            (0x5A0, "2de9f74f", bytes.fromhex("00207047")))         # writing the record in front: does nothing


def locked(driver, block):
    """The maker's writing driver, able to write only this one copy of the boot program."""
    d = bytearray(driver)
    for at, old, new in lock(block):
        old = bytes.fromhex(old)
        if d[at:at + len(old)] != old:
            raise Different("the maker's driver is a different one")
        d[at:at + len(new)] = new
    return bytes(d)


def is_locked(word):
    """The driver in the player's memory is one of these. word(place): four bytes of it"""
    return all(word(at)[:len(new)] == new for at, _, new in lock(word(lock(0)[0][0])[2]))


def requests(data):
    """(sector, contents) as the driver wants them; it adds twice the second word to the first."""
    x = bytearray(data.ljust(176 * 512, b"\0"))
    h, k = struct.unpack_from("<HH", x)
    struct.pack_into("<H", x, 0, (h - 2 * k) & 0xFFFF)
    return [(s, bytes(x[s * 512:(s + 32) * 512])) for s in range(0, 176, 32)]


# ---- the safety net (os/boot/net.c) in an empty place of the maker's program ----
BASE, NET, ROOM, MARK = 0x10E900, 0x1E00, 0x3200, b"Nocturne net"  # os/boot/net.ld, net_entry.S


def place(d, kind, where, fits):
    """The only one of these places with a number that fits"""
    at = [i for i in where if fits(struct.unpack_from(kind, d, i)[0])]
    if len(at) != 1:
        raise Different("its boot program is built differently")
    return at[0]


def summed(d):
    """`d` with the check sum that the player asks for"""
    return struct.pack("<H", (sum(struct.unpack_from(f"<{PROGRAM // 2 - 1}H", d, 2)) + 0x1234) & 0xFFFF) + bytes(d[2:])


def patched(d, net=None):
    """`d` with the net, which the player comes to first: a single word is changed for that, the one that leads from the program's first
    lines to its main part. The net is told where the other places are that concern it, and changes them in memory. The picture stays as it
    is. With net.bin it has to be the one in nine colours (startup()), or the display is black until the system shows its own. With
    net_quiet.bin it has to be one as the maker's program shows it (picture()), for that still does so as long as no number is in memory.
    Nobody gets a net by accident: without one of these names there is none."""
    if not net:
        raise Different("it has not been said which safety net")
    d, net = bytearray(bare(d)), bytearray((ROOT / "os/boot" / net).read_bytes())
    if not net.startswith(MARK) or len(net) > ROOM or any(d[NET:NET + ROOM]):
        raise Different("there is no room in its boot program")
    words = range(0x200, PROGRAM, 4)
    start = place(d, "<I", words[:8], lambda v: v & 1 and BASE < v < BASE + PROGRAM)
    shows = place(d, "<I", words, lambda v: v == BASE + 0x1001)
    loads = place(d, "<I", words, lambda v: v == 0x108001)
    masks = place(d, "<H", range(0x200, PROGRAM, 2), lambda v: v == 0xB672)
    first, *_ = struct.unpack_from("<I", net, 16)
    struct.pack_into("<6I", net, 20, *struct.unpack_from("<I", d, start), BASE + shows, *struct.unpack_from("<I", d, shows),
                     BASE + loads, *struct.unpack_from("<I", d, loads), BASE + masks)
    struct.pack_into("<I", d, start, first)
    d[NET:NET + len(net)] = net
    return summed(d)


def bare(d):
    """`d` with the maker's program as it was. Without a net in it nothing is changed."""
    if d[NET:NET + len(MARK)] != MARK:
        return d
    first, main = struct.unpack_from("<2I", d, NET + 16)
    at = [i for i in range(0x200, 0x220, 4) if struct.unpack_from("<I", d, i)[0] == first]
    if len(at) != 1:
        return d
    b = bytearray(d)
    struct.pack_into("<I", b, at[0], main)
    b[NET:NET + ROOM] = bytes(ROOM)
    return summed(b)
