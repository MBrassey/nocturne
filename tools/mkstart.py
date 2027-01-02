#!/usr/bin/env python3
"""What only the start needs lies where the decoders go later (AT_START in os/src/hw.h). In the system's file it is packed, so that this place
also brings along the fourth part of the system, which has no file of its own. The Makefile calls this: mkstart.py a02os.elf a02os.bin

There the place holds, from its beginning: nothing; the fourth part, packed; what only the start needs, packed; and what unpacks them (.unpack
in os/src/start.s), at the end. That looks at the sum of all this and unpacks the fourth part to where that belongs, behind the variables. Then
it unpacks the rest to the beginning of the same place, over what it has read by then. Whether it never overtakes itself is tried here, with
these very bytes.

What only the start needs may also repeat what lies in front of its place: that is the first part of the system, 43 KB of code, not packed. So the sum
goes over that as well.

A call (BL) says how far away its target is. Here the targets are counted from 0 instead, so all calls of one function are the same four bytes,
and take less room. The last step on the player puts that right again.

Bits and whole bytes follow each other in the order in which they are needed; eight bits at a time are in a byte, the first one on top. It begins
with bytes as they are: how many, and then they. Behind those come bytes that were there before. A 0: from as far back as the last time, and how
many. A 1: from elsewhere, and how far back, less 1 (the upper bits, with 1 more, and a byte with the lower ones), and how many, less 1. Behind
bytes that were there before a 0 is for bytes as they are, and a 1 again for some from elsewhere. A number is written without its leading 1: a 1
in front of each further digit, and a 0 at the end."""
import struct
import subprocess
import sys
from collections import defaultdict
from itertools import chain

LONGEST = 400
MARGIN = 24  # bits: a way to a place that takes so many more than another one never catches up with that
BASE = 0x100000  # of the memory


def calls(data, place, back=False):
    """The same with the targets of its calls counted from 0, or (back) from the place of each call again. A call: 11110 and the upper 11 bits of
    how many halfwords away its target is; 11111 and the lower 11, up to 4 MB away"""
    half, i = list(struct.unpack(f"<{len(data) // 2}H", data)), 0
    while i + 1 < len(half):
        if half[i] >> 11 == 0b11110 and half[i + 1] >> 11 == 0b11111:
            here, to = place // 2 + i, (half[i] & 2047) << 11 | half[i + 1] & 2047
            to = to - here if back else to + here
            half[i:i + 2] = 0xF000 | to >> 11 & 2047, 0xF800 | to & 2047
            i += 1
        i += 1
    return struct.pack(f"<{len(half)}H", *half)


def number(n):
    return "".join("1" + digit for digit in f"{n:b}"[1:]) + "0"


def nearest(data, begin):
    """For each place from this one on: from how far back at least the next 2, 3, 4... bytes can be had. What is in front of the first one is far away:
    at least 4 of that"""
    seen, far = defaultdict(list), defaultdict(list)
    for at in range(begin - 3):
        far[data[at:at + 4]].append(at)
    for at in range(begin, len(data)):
        found, most = {}, 1
        for before in chain(reversed(seen[data[at:at + 2]]), reversed(far[data[at:at + 4]])):
            if most >= LONGEST or data[before:before + most + 1] != data[at:at + most + 1]:
                continue
            n = most + 1
            while n < LONGEST and at + n < len(data) and data[before + n] == data[at + n]:
                n += 1
            found.update(dict.fromkeys(range(most + 1, n + 1), at - before))
            most = n
        seen[data[at:at + 2]].append(at)
        yield {n: back for n, back in found.items() if at + n <= len(data)}


def shortest(data, begin):
    """The pieces that say all from this place on in the fewest bits, or nearly: (how many bytes, from how far back), with 0 for bytes as they are, and None
    for as far back as the last time. To each place lead several ways, behind bytes as they are and behind a copy: one for each distance that the last
    copy can have had. A way: its bits, and its pieces, the last one first"""
    end, size = len(data), lambda n: 2 * n.bit_length() - 1
    plain, copied, least = [{} for _ in range(end + 1)], [{} for _ in range(end + 1)], [None] * (end + 1)
    copied[begin][0] = least[begin] = 0, None

    def reach(ways, at, last, bits, *pieces):
        if last in ways[at] and ways[at][last][0] <= bits or least[at] and least[at][0] + MARGIN < bits:
            return
        ways[at][last] = bits, pieces
        if not least[at] or bits < least[at][0]:
            least[at] = bits, pieces

    for at, near in enumerate(nearest(data, begin), begin):
        for last, (bits, before) in copied[at].items():
            reach(plain, at + 1, last, bits + (at > begin) + size(1) + 8, (1, 0), before)
        for last, (bits, ((run, _), before)) in plain[at].items():
            reach(plain, at + 1, last, bits - size(run) + size(run + 1) + 8, (run + 1, 0), before)
            n = 0
            while last and n < LONGEST and at + n < end and data[at + n] == data[at + n - last]:
                n += 1
                reach(copied, at + n, last, bits + 1 + size(n), (n, None), plain[at][last][1])
        bits, before = least[at]
        for n, back in near.items():
            reach(copied, at + n, back, bits + 1 + size((back - 1 >> 8) + 1) + 8 + size(n - 1), (n, back), before)
    pieces, before = [], least[end][1]
    while before:
        piece, before = before
        pieces.append(piece)
    return pieces[::-1]


def pack(data, front=b""):
    """The shortest way to say it like that. front: what lies in front of its place"""
    out, waiting, bits, at = bytearray(), 0, 0, 0  # bits: where those go that come next

    def say(text):
        nonlocal waiting, bits
        for bit in text:
            if not waiting:
                bits, waiting = len(out), 8
                out.append(0)
            waiting -= 1
            out[bits] |= int(bit) << waiting

    for n, back in shortest(front + data, len(front)):
        if back == 0:
            say("0" * (at > 0) + number(n))
            out.extend(data[at:at + n])
        elif back is None:
            say("0" + number(n))
        else:
            say("1" + number((back - 1 >> 8) + 1))
            out.append(back - 1 & 255)
            say(number(n - 1))
        at += n
    return bytes(out)


def total(data):
    """FNV-1a, by words"""
    h = 2166136261
    for word, in struct.iter_unpack("<I", data):
        h = (h ^ word) * 16777619 & 0xFFFFFFFF
    return h


def unpack(memory, at, to, end):
    """What the player does, in the same memory. Where the next packed bytes begin"""
    waiting, begin = 0, to

    def byte():
        nonlocal at
        if at < to:
            raise SystemExit("mkstart.py: the packed start would be overwritten before it is read")
        at += 1
        return memory[at - 1]

    def bit():
        nonlocal waiting
        if waiting & 127 == 0:
            waiting = byte() << 1 | 1
        else:
            waiting <<= 1
        now = waiting >> 8 & 1
        waiting &= 255
        return now

    def number():
        n = 1
        while bit():
            n = n << 1 | bit()
        return n
    plain, elsewhere, back = True, False, 0
    while True:
        if plain:
            for _ in range(number()):
                memory[to] = byte()
                to += 1
        else:
            if elsewhere:
                back = (number() - 1 << 8 | byte()) + 1
            for _ in range(number() + elsewhere):
                memory[to] = memory[to - back]
                to += 1
        if to >= end:
            break
        elsewhere = bit()
        plain = not plain and not elsewhere
    memory[begin:to] = calls(memory[begin:to], BASE + begin, back=True)
    return at


def main():
    elf, file = sys.argv[1:]
    names = {name: int(at, 16) for at, _, name in (line.split() for line in subprocess.check_output(["arm-none-eabi-nm", elf], text=True).splitlines() if len(line.split()) == 3)}
    section = lambda name: subprocess.check_output(["arm-none-eabi-objcopy", "-O", "binary", "-j", name, elf, "/dev/stdout"])
    blocks = [(names[where], section(name)) for where, name in (("__fourth_start", ".fourth"), ("__codec_start", ".start"))]
    system = bytearray(open(file, "rb").read())
    begin, said = names["__codec_start"] - names["_start"], names["packed"] - names["_start"]  # said: where to say where the packed bytes begin
    packed = [pack(calls(data, place), front) for (place, data), front in zip(blocks, (b"", bytes(system[:begin])))]
    at = said - sum(map(len, packed))
    if at < begin:
        sys.exit(f"mkstart.py: {begin - at} bytes too much for the start: {len(packed[0])} of the fourth part, and {len(packed[1])} others, packed")
    if any(system[begin:said + 8]):
        sys.exit("mkstart.py: there is something in the place of the start already")
    system[at:said] = b"".join(packed)
    struct.pack_into("<I", system, said, names["_start"] + at)
    struct.pack_into("<I", system, said + 4, total(system[:said + 4]))
    trial, here = bytearray(names["_start"] - BASE) + system, names["_start"] - BASE + at
    for place, data in blocks:
        here = unpack(trial, here, place - BASE, place - BASE + len(data))
        if trial[place - BASE:][:len(data)] != data:
            sys.exit("mkstart.py: what is packed does not come out again as it was")
    if here != names["packed"] - BASE or trial[here:] != system[said:]:
        sys.exit("mkstart.py: what unpacks the start would be gone")
    open(file, "wb").write(system)
    (fourth, start), room = (len(data) for _, data in blocks), names["packed"] - names["__codec_start"]
    print(f"the start: {start} bytes, packed {len(packed[1])}; the fourth part: {fourth}, packed {len(packed[0])}; "
          f"room for {at - begin} packed bytes more, and {room - start} unpacked ones")


if __name__ == "__main__":
    main()
