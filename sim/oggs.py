"""Ogg Vorbis files made here: the packets of others in pages as other programs lay them, and streams that hold everything the format
allows, though no usual encoder makes it"""
import math, random, struct, zlib
MIRRORED = bytes(int(f"{x:08b}"[::-1], 2) for x in range(256))


def page(serial, number, ends, flags, lengths, body):
    b = b"OggS\0" + struct.pack("<BqIII", flags, ends, serial, number, 0) + bytes([len(lengths), *lengths]) + body
    crc = zlib.crc32(b.translate(MIRRORED), 0xffffffff) ^ 0xffffffff  # the usual one, but with the first bit of everything last
    return b[:22] + struct.pack("<I", int(f"{crc:032b}"[::-1], 2)) + b[26:]


def pages(data):
    """(flags, time, serial number, lengths, body) of each"""
    at = 0
    while data[at:at + 4] == b"OggS":
        flags, ends, serial = struct.unpack_from("<BqI", data, at + 5)
        n = data[at + 26]
        lengths = list(data[at + 27:at + 27 + n])
        body = at + 27 + n
        at = body + sum(lengths)
        yield flags, ends, serial, lengths, data[body:at]


def packets(data):
    out, part = [], b""
    for _, _, _, lengths, body in pages(data):
        for n in lengths:
            part, body = part + body[:n], body[n:]
            if n < 255:
                out.append(part)
                part = b""
    return out


def sizes(headers):
    """The block size for each kind of packet, from the end of the third header"""
    small, big = 1 << (headers[0][28] & 15), 1 << (headers[0][28] >> 4)
    x = int.from_bytes(headers[2], "little")
    end = x.bit_length() - 1
    n = next(n for n in range(64, 0, -1) if n * 41 + 6 < end and x >> end - 41 * n - 6 & 63 == n - 1 and not any(x >> end - 41 * k & 0x1fffffffe for k in range(1, n + 1)))
    return [big if x >> end - 41 * (n - k) & 1 else small for k in range(n)]


class Packets(list):
    """kinds: the block size for each kind of them"""


def times(all_packets):
    """The time at the end of each packet with sound"""
    kinds, was, t, out = getattr(all_packets, "kinds", None) or sizes(all_packets), 0, 0, []
    for p in all_packets[3:]:
        if p and not p[0] & 1:
            size = kinds[p[0] >> 1 & (1 << (len(kinds) - 1).bit_length()) - 1]
            t += (was + size) // 4 if was else 0
            was = size
        out.append(t)
    return out


def stream(all_packets, serial=1, most=4096, per_page=255, pieces=255, start=0, end=0, last=4, headers_apart=False):
    """A whole stream, as a list of pages. A page is closed when it has `most` bytes or `per_page` packets, or in the middle of a
    packet with so many pieces of 255 bytes. Times begin at `start` and end `end` samples before the last block does"""
    out = [page(serial, 0, 0, 2, [len(all_packets[0])], all_packets[0])]
    ends = [0, 0] + [start + t for t in times(all_packets)]
    ends[-1] -= end
    lengths, body, time, count, goes_on = [], b"", -1, 0, 0

    def close(flags=0):
        nonlocal lengths, body, time, count, goes_on
        out.append(page(serial, len(out), time, goes_on | flags, lengths, body))
        goes_on = lengths[-1] == 255 if lengths else 0
        lengths, body, time, count = [], b"", -1, 0
    for i, p in enumerate(all_packets[1:]):
        for n in [255] * (len(p) // 255) + [len(p) % 255]:
            if len(lengths) == pieces:
                close()
            lengths.append(n)
            body, p = body + p[:n], p[n:]
        time, count = ends[i], count + 1
        if (len(body) >= most or count == per_page or i == 1 or headers_apart and i == 0) and i + 2 < len(all_packets):
            close()
    close(last)
    return out


class Bits:
    def __init__(self):
        self.parts, self.n = [], 0

    def put(self, value, bits):
        assert 0 <= value < 1 << bits, (value, bits)
        self.parts.append((value, bits))
        self.n += bits

    def bytes(self):
        out, w, n = bytearray(), 0, 0
        for value, bits in self.parts:
            w |= value << n
            n += bits
            while n >= 8:
                out.append(w & 255)
                w >>= 8
                n -= 8
        return bytes(out + bytes([w])) if n else bytes(out)


def packed(x):
    """A number as the code books hold it"""
    m, e = abs(x), 788
    while m and m != int(m) or m and m < 1 << 19:
        m, e = m * 2, e - 1
    while m >= 1 << 21:
        m, e = m / 2, e + 1
    return (x < 0) << 31 | e << 21 | int(m)


class Book:
    """entries: with a code. deep: how likely the longest code is split further. room: entries without a code.
    values = (lowest, step, bits, sum) or None: all combinations of a few, and `listed` writes them one by one"""
    listed = False

    def __init__(self, r, entries, dims=1, deep=.1, room=0, ordered=False, values=None):
        a, longest = [0] if entries > 1 else [1], 0
        while len(a) < entries:
            i = longest if r.random() < deep else r.randrange(len(a))
            if a[i] < 32:
                a[i] += 1
                a.append(a[i])
                if a[i] > a[longest]:
                    longest = i
        a += [0] * (0 if ordered else room)
        r.shuffle(a)
        if ordered:
            a.sort()
        self.lengths, self.dims, self.ordered, self.codes = a, dims, ordered, {}
        free = {0: 0}
        for e, n in enumerate(a):  # each gets the lowest code that is free
            if not n:
                continue
            d = max(d for d in free if d <= n)
            code = free.pop(d) << n - d
            for k in range(d + 1, n + 1):
                free[k] = code >> n - k | 1
            self.codes[e] = int(f"{code:0{n}b}"[::-1], 2), n
        self.used, self.values = list(self.codes), values
        if values:
            many = max(n for n in range(1, len(a) + 1) if n ** dims <= len(a))
            self.numbers = [r.randrange(1 << values[2]) for _ in range(many)]

    def vector(self, e):
        """what an entry stands for"""
        low, step, _, add = self.values
        many, out = len(self.numbers), []
        for i in range(self.dims):
            x = low + step * self.numbers[e // many ** i % many]
            out.append(x + out[-1] if add and out else x)
        return out

    def write(self, b):
        b.put(0x564342, 24)
        b.put(self.dims, 16)
        b.put(len(self.lengths), 24)
        b.put(self.ordered, 1)
        if self.ordered:
            b.put(self.lengths[0] - 1, 5)
            e = 0
            for n in range(self.lengths[0], self.lengths[-1] + 1):
                many = self.lengths.count(n)
                b.put(many, (len(self.lengths) - e).bit_length())
                e += many
        else:
            sparse = 0 in self.lengths
            b.put(sparse, 1)
            for n in self.lengths:
                if sparse:
                    b.put(n > 0, 1)
                if n:
                    b.put(n - 1, 5)
        if not self.values:
            b.put(0, 4)
            return
        low, step, bits, add = self.values
        b.put(1 + self.listed, 4)
        b.put(packed(low), 32)
        b.put(packed(step), 32)
        b.put(bits - 1, 4)
        b.put(add, 1)
        many = len(self.numbers)
        for n in [self.numbers[e // many ** i % many] for e in range(len(self.lengths)) for i in range(self.dims)] if self.listed else self.numbers:
            b.put(n, bits)


class Curve:
    """Floor 1: points joined by lines"""

    def __init__(self, r, books, lines):
        self.scale = r.randint(1, 4)
        self.most = (256, 128, 86, 64)[self.scale - 1]
        size = lines.bit_length() - 1
        room = min(63, (1 << size) - 1)
        self.groups = []
        for _ in range(r.randint(1, 4)):
            sub, dims = r.randint(0, 3), r.randint(1, 8)
            master = len(books)
            if sub:
                books.append(Book(r, r.choice((1, 5, 60))))
            of = []
            for _ in range(1 << sub):
                of.append(-1 if r.random() < .15 else len(books))
                if of[-1] >= 0:
                    books.append(Book(r, r.choice((1, 2, 9, 32, 64, self.most)), ordered=r.random() < .3))
            self.groups.append((dims, sub, master, of))
        self.parts = []
        while len(self.parts) < r.choice((1, 4, 8, 31)) and sum(self.groups[p][0] for p in self.parts) + 8 <= room:
            self.parts.append(r.randrange(len(self.groups)))
        n = sum(self.groups[p][0] for p in self.parts)
        self.size, self.x = size, [0, 1 << size, *r.sample(range(1, 1 << size), n)]

    def write(self, b):
        b.put(1, 16)
        b.put(len(self.parts), 5)
        for p in self.parts:
            b.put(p, 4)
        for dims, sub, master, of in self.groups[:max(self.parts, default=-1) + 1]:
            b.put(dims - 1, 3)
            b.put(sub, 2)
            if sub:
                b.put(master, 8)
            for k in of:
                b.put(k + 1, 8)
        b.put(self.scale - 1, 2)
        b.put(self.size, 4)
        for x in self.x[2:]:
            b.put(x, self.size)

    def sound(self, r, b, books):
        """the points of one block: some where they are expected, the others anywhere in between"""
        bits, low, high = (self.most - 1).bit_length(), self.most * 3 // 10, self.most * 7 // 10
        y = [r.randint(low, high), r.randint(low, high)]
        b.put(y[0], bits)
        b.put(y[1], bits)
        i = 2
        for p in self.parts:
            dims, sub, master, of = self.groups[p]
            which = 0
            if sub:
                which = r.choice(books[master].used)
                b.put(*books[master].codes[which])
            for _ in range(dims):
                x, k = self.x[i], of[which & (1 << sub) - 1]
                which >>= sub
                lo = max((j for j in range(i) if self.x[j] < x), key=self.x.__getitem__)
                hi = min((j for j in range(i) if self.x[j] > x), key=self.x.__getitem__)
                d, w = y[hi] - y[lo], self.x[hi] - self.x[lo]
                expected = y[lo] + (abs(d) * (x - self.x[lo]) // w) * (1 if d > 0 else -1)
                want = expected if k < 0 or r.random() < .4 else r.randint(low, high)
                d, above = want - expected, self.most - expected
                near = min(above, expected)
                code = 2 * d if 0 <= d < near else -2 * d - 1 if -near <= d < 0 else d + expected if d > 0 else above - 1 - d
                if k >= 0:
                    if code not in books[k].codes:
                        code, want = 0, expected
                    b.put(*books[k].codes[code])
                y.append(want)
                i += 1


class Filter:
    """Floor 0: angles of a filter, which only the first encoders made"""

    def __init__(self, r, books, lines, hz):
        self.points, self.hz, self.map, self.bits, self.loud = r.randint(1, 32), min(hz, 65535), r.choice((64, 100, 256, 512)), r.randint(4, 10), r.randint(90, 130)
        self.books = []
        for _ in range(r.randint(1, 5)):
            self.books.append(len(books))
            step, bits = 3.14 / (self.points + 1), r.randint(1, 5)  # from one to the next: so the curve is not too far from flat
            books.append(Book(r, r.randint(2, 200), r.randint(1, 6), values=(step * .8, step * .4 / (1 << bits), bits, 1)))

    def write(self, b):
        b.put(0, 16)
        for x, n in ((self.points, 8), (self.hz, 16), (self.map, 16), (self.bits, 6), (self.loud, 8), (len(self.books) - 1, 4)):
            b.put(x, n)
        for k in self.books:
            b.put(k, 8)

    def sound(self, r, b, books):
        """angles, and as loud as it gets with them without being too loud anywhere"""
        which = r.randrange(len(self.books))
        book = books[self.books[which]]
        codes, angles, last = [], [], 0
        while len(angles) < self.points:
            codes.append(r.choice(book.used))
            for x in book.vector(codes[-1]):
                angles.append(last + x)
            last = angles[-1]
        c, least = [2 * math.cos(x) for x in angles[:self.points]], 9
        for k in range(self.map):
            w = 2 * math.cos(math.pi * k / self.map)
            p, q = math.prod(x - w for x in c[1::2]) ** 2, math.prod(x - w for x in c[::2]) ** 2
            least = min(least, p * (4 - w * w) + q if self.points % 2 else p * (2 - w) + q * (2 + w))
        most = (1 << self.bits) - 1
        b.put(max(0, min(most, int((1 - r.randint(40, 70) / self.loud) * math.sqrt(least / 4) * most))), self.bits)
        if not b.parts[-1][0]:
            return
        b.put(which, len(self.books).bit_length())
        for e in codes:
            b.put(*book.codes[e])


def strange(seed, blocks=60, listed=False, **chosen):
    """The packets of a stream made by chance: whatever is chosen for `seed` can be overruled"""
    r = random.Random(seed)
    k = {"hz": r.choice((8000, 11025, 16000, 22050, 32000, 44100, 48000)), "channels": r.randint(1, 2), "small": r.randint(6, 11), "big": 0,
         "floor": r.choice((0, 1, 1, 1)), "residue": None, "couple": None, "parts": r.choice((1, 1, 2, 3)), "maps": 0, "modes": r.choice((1, 2, 2, 3, 7)), "deep": r.choice((0, .1, .9)), "room": 3500, "entries": 625, **chosen}
    k["big"] = k["big"] or r.randint(k["small"], 12)
    books, floors, residues, maps, modes = [], [], [], [], []
    for i in range(k["maps"] or r.randint(2, 4)):  # by turns for short and for long blocks
        lines = (1 << k["big" if i % 2 else "small"]) // 2
        first, parts = len(floors), r.randint(1, k["parts"])
        for _ in range(parts):
            floors.append(Curve(r, books, lines) if k["floor"] else Filter(r, books, lines, k["hz"]))
            kind = r.randrange(3) if k["residue"] is None else k["residue"]
            all_lines = lines * (k["channels"] if kind == 2 else 1)
            classes, dims, size = r.randint(2, 8), r.randint(1, 3), r.choice((8, 16, 32, 48))
            class_book = len(books)
            books.append(Book(r, classes ** dims, dims))
            begin = r.choice((0, 0, r.randrange(all_lines // 2) & ~1))
            end = r.choice((all_lines, all_lines, r.randrange(begin, all_lines + 1)))
            size = max(size, -(-(end - begin) // 500 // 16) * 16)
            cascade = []
            for _ in range(classes):
                stages = {}
                for stage in r.sample(range(8), r.choice((0, 1, 1, 2))):
                    stages[stage] = len(books)
                    many, bits, step = min(k["entries"], r.choice((2, 9, 81, 81, 256, 625))), r.randint(1, 4), r.choice((.25, .5, 1))
                    books.append(Book(r, many, r.choice((1, 2, 4, 8)), k["deep"], r.choice((0, 0, 7)), many > 1 and r.random() < .2, (-step * (1 << bits) / 2, step, bits, r.random() < .1)))
                cascade.append(stages)
            residues.append((kind, begin, end, size, dims, class_book, cascade))
        couple = (r.random() < .5 if k["couple"] is None else k["couple"]) and k["channels"] == 2
        maps.append((parts, [r.randrange(2)] if couple else [], [r.randrange(parts) for _ in range(k["channels"])], [(first + r.randrange(parts), first + r.randrange(parts)) for _ in range(parts)]))
    for i in range(k["modes"]):
        big = i % 2 if i < 2 else r.randrange(2)
        modes.append((big, r.randrange(big, len(maps), 2)))
    if sum(len(x.codes) for x in books) > k["room"]:  # more than usual encoders need, and than there is room for
        return strange(seed + 10 ** 6, blocks, listed, **chosen)
    head = b"\1vorbis" + struct.pack("<IBIiiiB", 0, k["channels"], k["hz"], 0, 0, 0, k["big"] << 4 | k["small"]) + b"\1"
    b = Bits()
    b.put(len(books) - 1, 8)
    for x in books:
        x.listed = listed
        x.write(b)
    b.put(0, 6 + 16)
    b.put(len(floors) - 1, 6)
    for x in floors:
        x.write(b)
    b.put(len(residues) - 1, 6)
    for kind, begin, end, size, _, class_book, cascade in residues:
        for x, n in ((kind, 16), (begin, 24), (end, 24), (size - 1, 24), (len(cascade) - 1, 6), (class_book, 8)):
            b.put(x, n)
        for stages in cascade:
            mask = sum(1 << s for s in stages)
            b.put(mask & 7, 3)
            b.put(mask > 7, 1)
            if mask > 7:
                b.put(mask >> 3, 5)
        for stages in cascade:
            for s in sorted(stages):
                b.put(stages[s], 8)
    b.put(len(maps) - 1, 6)
    for parts, couple, which, of in maps:
        b.put(0, 16)
        b.put(parts > 1, 1)
        if parts > 1:
            b.put(parts - 1, 4)
        b.put(len(couple), 1)
        if couple:
            b.put(0, 8)
            b.put(couple[0], 1)
            b.put(1 - couple[0], 1)
        b.put(0, 2)
        if parts > 1:
            for x in which:
                b.put(x, 4)
        for floor, residue in of:
            b.put(0, 8)
            b.put(floor, 8)
            b.put(residue, 8)
    b.put(len(modes) - 1, 6)
    for big, m in modes:
        b.put(big, 1)
        b.put(0, 32)
        b.put(m, 8)
    b.put(1, 1)
    out = Packets([head, comments(), b"\5vorbis" + b.bytes()])
    out.kinds = [1 << k["big" if big else "small"] for big, _ in modes]
    chosen = [r.randrange(len(modes)) for _ in range(blocks)]
    for i, m in enumerate(chosen):
        big, which = modes[m]
        b = Bits()
        b.put(0, 1)
        b.put(m, (len(modes) - 1).bit_length())
        if big:  # the sizes of its neighbours
            b.put(modes[chosen[max(i - 1, 0)]][0], 1)
            b.put(modes[chosen[min(i + 1, blocks - 1)]][0], 1)
        for part in maps[which][2]:
            heard = r.random() < .85
            floor = floors[maps[which][3][part][0]]
            if k["floor"]:
                b.put(heard, 1)
            elif not heard:
                b.put(0, floor.bits)
            if heard:
                floor.sound(r, b, books)
        b.put(r.getrandbits(-b.n % 8), -b.n % 8)  # any bits are codes of the rest
        out.append(b.bytes() + r.randbytes(min(5800 - b.n // 8, out.kinds[m] * 3 + 400)))
    return out


def comments(*said, vendor="nobody"):
    texts = [vendor.encode(), *(x if isinstance(x, bytes) else x.encode() for x in said)]
    out = [struct.pack("<I", len(x)) + x for x in texts]
    return b"\3vorbis" + out[0] + struct.pack("<I", len(said)) + b"".join(out[1:]) + b"\1"
