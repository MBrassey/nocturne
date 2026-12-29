"""The picture that the player's own boot program shows first. It is kept behind that program, in two copies.

Only a player whose boot program is exactly the known one is changed, one copy at a time: the second, then, when that has
been read back, the first. The player starts from the other copy if one is bad, and waits for the computer if both are.
The record in front of them, which leads to both, is never written, and the program goes back byte for byte."""
import hashlib
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CODE, JOB = 0x131000, 0x131800  # os/boot/page.c
PROGRAM, PICTURE, SECS, PAGE = 0xB800, 128 * 160 * 2, 173, 8192
KNOWN = "1ad03b69a99516e297f3b2d10eece045650ccdbe382a1cf33e8eb8dc636b042c"
MAKERS = "9ea8b73629c57ebaa437b1c6fba3dbffb53f78062866c842ef81987e066abdaf"  # the picture it comes with
BEHIND = bytes.fromhex("52455319008000a0") + bytes(8)
WRITE = 0x46


class Different(Exception):
    """This player is not changed."""


def picture():
    b = (ROOT / "os/art/startup.pic").read_bytes()
    assert len(b) == PICTURE
    return b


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


def known(d):
    return hashlib.sha256(d[:PROGRAM]).hexdigest() == KNOWN and d[PROGRAM + PICTURE:][:16] == BEHIND


def shown(d):
    return d[PROGRAM:PROGRAM + PICTURE]


def goal(d, pic):
    """`d` with the picture `pic`."""
    assert known(d) and len(pic) == PICTURE
    return d[:PROGRAM] + pic + d[PROGRAM + PICTURE:]


def locked(driver, block):
    """The maker's writing driver, able to write only this one copy of the boot program."""
    d = bytearray(driver)
    for at, old, new in ((0x534, "3af81110", bytes([0x40, 0xF2, block, 0x01])),  # the block: a constant instead of the list
                         (0x560, "0078", b"\x01\x20"),                          # number of copies: one
                         (0x5A0, "2de9f74f", bytes.fromhex("00207047"))):         # writing the record in front: does nothing
        old = bytes.fromhex(old)
        if d[at:at + len(old)] != old:
            raise Different("the maker's driver is a different one")
        d[at:at + len(new)] = new
    return bytes(d)


def requests(data):
    """(sector, contents) as the driver wants them; it adds twice the second word to the first."""
    x = bytearray(data.ljust(176 * 512, b"\0"))
    h, k = struct.unpack_from("<HH", x)
    struct.pack_into("<H", x, 0, (h - 2 * k) & 0xFFFF)
    return [(s, bytes(x[s * 512:(s + 32) * 512])) for s in range(0, 176, 32)]
