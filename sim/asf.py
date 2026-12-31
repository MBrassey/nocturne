"""Windows Media Audio made here: streams that hold everything the format allows, though no usual encoder makes it, and files as
different programs write them. The code books are read from the player's own table, os/src/wma_tables.h."""
import math, random, re, struct, uuid
from pathlib import Path

HEADER = (Path(__file__).resolve().parent / "../os/src/wma_tables.h").read_text()


def table(name):
    body = re.sub(r"/\*.*?\*/", "", re.search(name + r"\[[^]]*\] = \{(.*?)\};", HEADER, re.S)[1], flags=re.S)
    return [float(x) if "." in x else int(x) for x in re.findall(r"-?\d*\.\d+|-?\d+", body)]


def unpacked(at, bits="".join(f"{b:08b}" for b in table("books"))):
    """{(level, run): code} of the book that begins there"""
    def take(n):
        nonlocal at
        at += n
        return int(bits[at - n:at] or "0", 2)

    def number(): return take(2 * (bits.index("1", at) - at) + 1) - 1
    left, total, first, level = {}, 0, 0, 0
    while total < 1 << 22:
        size = first
        for run in range(number() + 1):
            v = number()
            size += v + 1 >> 1 if v & 1 else -(v >> 1)
            if not run:
                first = size
            left.setdefault(size, []).append((level, run))
            total += 1 << 22 - size
        level += 1
    codes, now, size = {}, 0, 0
    while now < 1 << 22:
        while not take(1):
            size += 1
        same = left[size]
        codes[same.pop(take((len(same) - 1).bit_length()))] = f"{now >> 22 - size:0{size}b}"
        now += 1 << 22 - size
        size = 23 - (now & -now).bit_length()
    return codes


BOOKS = [unpacked(8 * at) for at in table("book_at")]
SCALES, LOUD = [[code for _, code in sorted(b.items())] for b in BOOKS[:2]]
PAIRS = [table("pairs")[max(16 * k - 8, 0) - 8 * (k == 9):][:16 if 0 < k < 8 else 8] for k in range(10)]
LIMITS, BANDS = table("limits"), [[]]
for v in table("bands"):
    BANDS[-1].append(4 * v)
    if not v:
        BANDS[-1].pop()
        BANDS.append([])


def digits(v, n): return f"{v:0{n}b}" if n else ""


class Sound:
    """What is known about a stream before its first bit. options: 1 = loudness band by band, not as a curve; 2 = frames go on in the
    next unit; 4 = blocks of several sizes, 8 and 16 = of more; but 13 is what one program writes that has only one size. frames: as many
    are in a unit, about"""

    def __init__(self, version, hz, channels, rate, options, frames=4):
        self.version, self.hz, self.channels, self.rate, self.options = version, hz, channels, rate // 8 * 8, options
        self.bits = 9 if hz <= 16000 else 10 if hz <= (32000 if version == 1 else 22050) else 11
        self.lines = lines = 1 << self.bits
        self.reservoir = options >> 1 & 1
        self.sizes = min((options >> 3 & 3) + 1 + 2 * (rate / channels >= 32000), self.bits - 7) + 1 if options & 4 and (version, options) != (2, 13) else 1
        each = rate / channels / hz
        both = each * 1.6 if channels == 2 else each
        self.average = rate * lines / hz  # bits of a frame
        self.align = math.ceil(self.average * (frames if self.reservoir else 1) / 8)
        self.wide = int(each * lines / 8 + .5).bit_length() + 4
        near = hz if version == 1 else next(v for v in (44100, 22050, 16000, 11025, 8000) if hz >= v)
        self.noise, part = {44100: (both < .61, 40), 22050: (both < 1.16, 70 if both >= .72 else 60), 16000: (True, 50 if each > .5 else 30), 11025: (True, 70),
                            8000: (each <= .75, 50 if each <= .625 else 65)}.get(near, (True, 75 if each >= .8 else 60 if each >= .6 else 50))
        self.books = BOOKS[6 if hz < 32000 or both >= 1.16 else 2 if both < .72 else 4:]
        self.start = 3 if version == 1 else 0
        self.bands, self.high = [], []  # how many there are; the lines where those that can be noise begin and end
        for k in range(self.sizes):
            n, end = lines >> k, lines - lines * 9 // 100 >> k
            edges = [min(((2 * n * v + hz // 2) // hz if version == 1 else (2 * n * v + 2 * hz) // (4 * hz) * 4), n) for v in LIMITS]
            if version == 2 and hz >= 22050 and n <= 512:
                widths = BANDS[(6 if hz >= 44100 else 3 if hz >= 32000 else 0) + n.bit_length() - 8]
                edges = [sum(widths[:i + 1]) for i in range(len(widths))]
            edges = sorted({v for v in edges if v})
            self.bands.append(len(edges))
            self.high.append(sorted({int(n * part / 100 + .5), *(min(v, end) for v in edges if v > int(n * part / 100 + .5))}))

    def lines_of(self, r, n, mid, level_bits, room):
        """Codes for n lines, in about so many bits"""
        book, out, at = self.books[mid], [], 0
        known = [k for k in book if k[0]]
        while room > 0:
            level, run = r.choice(known) if r.random() < .3 else (1 + int(r.expovariate(1)), int(r.expovariate(1)))
            if at + run >= n:
                break
            level = min(level, (1 << level_bits) - 1)
            code = book.get((level, run))
            if not code or r.random() < .02:
                code = book[0, 0] + digits(level, level_bits) + digits(run, self.bits)
            out.append(code + r.choice("01"))
            room -= len(code) + 1
            at += run + 1
        return "".join(out) + ("" if at == n else book[0, 1])

    def block(self, r, size, at, rich, state):
        """The bits of a block. at: the bit it begins at in the unit; rich: how much is in it, 0 to 1; state: what goes on from block to block"""
        n, both = self.lines >> size, range(self.channels)
        state["lines"] += n
        mid = r.random() < .5 and self.channels == 2
        coded = [c for c in both if rich and (self.noise or r.random() < .9)]
        out = ("01"[mid] if self.channels == 2 else "") + "".join("01"[c in coded] for c in both)
        if not coded:
            return out
        gain = r.randint(state["gain"] - 12, state["gain"] + 12)
        level_bits = 13 if gain < 15 else 12 if gain < 32 else 11 if gain < 40 else 10 if gain < 45 else 9
        out += "1" * 7 * ((gain - 1) // 127) + digits((gain - 1) % 127, 7)
        noisy, edges = {}, self.high[size]
        if self.noise:
            noisy = {c: [r.random() < .6 for _ in edges[1:]] for c in coded}
            out += "".join("01"[v] for c in coded for v in noisy[c])
            for c in coded:
                loud = None
                for _ in range(sum(noisy[c])):
                    if loud is None:
                        loud = r.randint(0, 40)
                        out += digits(loud + 19, 7)
                    else:
                        step = r.randint(max(-18, -loud), min(18, 60 - loud))
                        loud += step
                        out += LOUD[step + 18]
        fresh = not size or any(state["lines"] - state["sent"].get(c, -1e9) > 4 * self.lines for c in coded) or r.random() < rich
        if size:
            out += "01"[fresh]
        for c in coded if fresh else ():
            state["sent"][c] = state["lines"]
            if self.options & 1:
                v = 36
                for i in range(self.bands[size]):
                    if not i and self.version == 1:
                        v = r.randint(10, 41)
                        out += digits(v - 10, 5)
                        continue
                    to = r.randint(-60, 95) if r.random() < rich / 10 else max(-60, min(95, v + round(r.gauss(0, 9 * rich))))
                    to = max(v - 60, min(v + 60, to))
                    out += SCALES[to - v + 60]
                    v = to
            else:
                chosen = []  # two that are nearly the same would make a peak of which nobody knows how high it is
                for values in PAIRS:
                    i = r.choice([i for i, v in enumerate(values) if all(abs(v - u) > .04 for u in chosen)])
                    chosen.append(values[i])
                    out += digits(i, len(values).bit_length() - 1)
        for c in both:
            many = (self.lines - self.lines * 9 // 100 >> size) - self.start - sum(b - a for a, b, v in zip(edges, edges[1:], noisy.get(c, ())) if v)
            out += self.lines_of(r, many, bool(c and mid), level_bits, rich * n * self.average / self.lines / len(coded) * r.uniform(.6, 1.8)) if c in coded else ""
            if self.version == 1 and self.channels == 2:
                out += "0" * (-(at + len(out)) % 8)
        return out

    def frame(self, r, sizes, before, after, first, at, rich, state):
        """The bits of a frame. sizes: of its blocks; before, after: those next to it; first: in its unit; rich: how much is in it"""
        out, n = "", (self.sizes - 1).bit_length()
        for i, k in enumerate(sizes):
            if n:
                out += (digits(before, n) + digits(k, n) if first and not i else "") + digits((*sizes, after)[i + 1], n)
            out += self.block(r, k, at + len(out), rich, state)
        return out

    def units(self, seconds, seed=1, gain=75):
        """The stream: units, each with how many frames begin in it. It ends with silent frames, where other decoders lose the last one."""
        r, count, whole = random.Random(seed), math.ceil(seconds * self.hz / self.lines), 8 * self.align
        state, plan = {"lines": 0, "sent": {}, "gain": gain}, []
        for _ in range(count):
            sizes, left = [], self.lines
            while left:
                sizes.append(0 if left == self.lines and r.random() < .5 else r.choice([k for k in range(self.sizes) if self.lines >> k <= left]))
                left -= self.lines >> sizes[-1]
            plan.append(sizes)
        plan += [[0]] * 50

        def frame(k, first, at, most):
            """Again with less in it, until there is room for it"""
            nonlocal state
            # Silent now and then: for 8192 lines, then the noise goes on as if none had been left out
            rich, was = 0 if k >= count or k * self.lines * self.channels // 8192 % 7 == 3 else r.uniform(.1, 1), repr(state)
            while True:
                bits = self.frame(r, plan[k], plan[k - 1][-1] if k else 0, plan[k + 1][0], first, at, rich, state)
                if len(bits) <= most:
                    return bits
                state, rich = eval(was), rich * .7

        def unit(bits): return int(bits[:whole].ljust(whole, "0"), 2).to_bytes(self.align, "big")
        if not self.reservoir:
            return [(unit(frame(k, not k, 0, whole)), 1) for k in range(count + 1)]
        out, k, tail, longest = [], 0, "", min(whole - 8 - self.wide, 1 << self.wide) - 1
        while k <= count + 1 or tail:
            bits, n = tail, 0
            while n < 15 and 8 + self.wide + len(bits) < whole:
                bits += frame(k + n, not n, 8 + self.wide + len(bits), longest)
                n += 1
            bits, k = digits(len(out) & 15, 4) + digits(n, 4) + digits(len(tail), self.wide) + bits, k + n
            out.append((unit(bits), n))
            tail = bits[whole:]
        return out


def guid(s): return uuid.UUID(s).bytes_le


def obj(kind, *parts):
    body = b"".join(parts)
    return guid(kind) + struct.pack("<Q", 24 + len(body)) + body


def wide(s): return s.encode("utf-16le") + b"\0\0"


AUDIO, VIDEO, SCRIPT = "F8699E40-5B4D-11CF-A8FD-00805F5C442B", "BC19EFC0-5B4D-11CF-A8FD-00805F5C442B", "59DACFC0-59E6-11D0-A3AC-00A0C90348F6"
MIXED, PLAIN = "BFC3CD50-618F-11CF-8BB2-00AA00B4E220", "20FB5700-5B55-11CF-A8FD-00805F5C442B"
CIPHERS = ("2211B3FB-BD23-11D2-B4B7-00A0C955FC6E", "298AE614-2622-4C17-B935-DAE07EE9289C", "43058533-6981-49E6-9B74-AD12CB86D58C")


def sort(sound, tag=None):
    """The description of the sound, as in a WAV file"""
    extra = struct.pack("<HH", sound.lines, sound.options) if sound.version == 1 else struct.pack("<IHI", sound.lines, sound.options, 0)
    return struct.pack("<HHIIHHH", tag or 0x15f + sound.version, sound.channels, sound.hz, sound.rate // 8, sound.align, 16, len(extra)) + extra


def stream(number, kind, about, mix=None, flags=0):
    """What a stream is. mix: how the chunks of its objects are mixed: how many parts, the bytes of one, those of a chunk"""
    more = struct.pack("<BHHHB", *mix, 1, 0) if mix else b""
    return obj("B7DC0791-A9B7-11CF-8EE6-00C00C205365", guid(kind), guid(MIXED if mix else PLAIN), struct.pack("<QIIHI", 0, len(about), len(more), number | flags, 0), about, more)


def extended(number, inside, names=(), more=()):
    """The longer description, with the other one in it"""
    return obj("14E6A5CB-C672-4332-8399-A96952065B5A", struct.pack("<QQ8IHHQHH", 0, 0, *[0] * 8, number, 0, 0, len(names), len(more)),
               *[struct.pack("<HH", i, len(wide(n))) + wide(n) for i, n in enumerate(names)], *[bytes(16) + struct.pack("<HI", 0, len(m)) + m for m in more], inside)


def extension(*objects): return obj("5FBF03B5-A92E-11CF-8EE3-00C00C205365", guid("ABD3D211-A9BA-11CF-8EE6-00C00C205365"), struct.pack("<HI", 6, sum(map(len, objects))), *objects)


def names(title="", artist=""):
    s = [wide(v) if v else b"" for v in (title, artist, "someone's", "", "")]
    return obj("75B22633-668E-11CF-A6D9-00AA0062CE6C", struct.pack("<5H", *map(len, s)), *s)


def more_names(**k):
    out = [wide("WM/" + n) for n in k]
    values = [(1, v) if isinstance(v, bytes) else (0, wide(v)) for v in k.values()]
    return obj("D2D0A440-E307-11D2-97F0-00A0C95EA850", struct.pack("<H", len(k)), *[struct.pack("<H", len(n)) + n + struct.pack("<HH", t, len(v)) + v for n, (t, v) in zip(out, values)])


def number(v, kind): return v.to_bytes((0, 1, 2, 4)[kind], "little") if kind else b""


def asf(units, sound, per=1, size=3000, most=63, small=False, marked=True, told=0, pad=2, sequence=0, numbers=1, offsets=3, lengths=2, about=8, single=False, mix=None, described=None,
        said=b"", before=b"", after=b"", others=(), broadcast=False, short=0, late=2.03, preroll=3000, own=1, behind=b"", length=None):
    """The file. units: as Sound makes them; per: how many in an object; size: of a packet; most: pieces in one; small: whole objects behind
    one head; marked: packets begin with three certain bytes; told, pad, sequence, numbers, offsets, lengths: how many bytes
    the numbers in the heads take, 0 to 3 for none, 1, 2, 4; about: bytes that say more about an object; single: packets of one piece without
    its length; mix: as in stream(); before, after, said, described: objects of the header; others: (number of the stream, [(ms, bytes)...]);
    short: bytes that packets are shorter than their place; late: frames by which the objects' times are behind, None = they
    only say how much of the file has passed; own: number of the stream"""
    objects, frames = [], 0
    for i in range(0, len(units), per):
        data = b"".join(u for u, _ in units[i:i + per])
        if mix:
            span, whole, chunk = mix
            data = data.ljust(span * whole, b"\0")
            rows = whole // chunk
            data = b"".join(data[(i % rows * span + i // rows) * chunk:][:chunk] for i in range(span * rows))
        ms = (i / len(units) * sum(n for _, n in units) if late is None else max(0, frames - late)) * sound.lines * 1000 / sound.hz
        objects.append((preroll + int(ms), own, i // per, data))
        frames += sum(n for _, n in units[i:i + per])
    for stream_number, parts in others:
        objects += [(preroll + ms, stream_number, i, data) for i, (ms, data) in enumerate(parts)]
    objects.sort(key=lambda o: o[:3])
    room = size - 3 * marked - 2 - len(number(0, told) + number(0, sequence) + number(0, pad)) - 6 - (not single) - short
    packets, pieces, left = [], [], room

    def close():
        nonlocal pieces, left
        if not pieces:
            return
        used = (b"\x82\0\0" if marked else b"") + bytes([(not single) | sequence << 1 | pad << 3 | told << 5, about_kind | offsets << 2 | numbers << 4 | 1 << 6])
        used += number(size - short, told) + number(len(packets) & 255, sequence) + number(min(left, 255) if pad == 1 and not single else left, pad) + struct.pack("<IH", pieces[0][0] - preroll, 100)
        used += b"" if single else bytes([len(pieces) | lengths << 6])
        packets.append((used + b"".join(p for _, p in pieces)).ljust(size, b"\0"))
        pieces, left = [], room
    about_kind = 1 if about < 256 else 2
    while objects:
        ms, stream_number, n, data = objects.pop(0)
        at, first = 0, bytes([stream_number | 128]) + number(n & (1 << 8 * len(number(0, numbers))) - 1, numbers)
        if small and stream_number == own:  # as many as there is room for, behind one head
            group, step = [data], 0
            fits = left - len(first) - 6 - (0 if single else len(number(0, lengths)))
            while objects and objects[0][1] == own and sum(len(g) + 1 for g in group) + len(objects[0][3]) + 1 <= fits:
                step = step if len(group) > 1 else objects[0][0] - ms
                group.append(objects.pop(0)[3])
            body = b"".join(bytes([len(g)]) + g for g in group)
            head = first + number(ms, offsets) + number(1, about_kind) + bytes([step]) + (b"" if single else number(len(body), lengths))
            if len(head) + len(body) > left:
                close()
            pieces.append((ms, head + body))
            left -= len(head) + len(body)
            if single or len(pieces) >= most:
                close()
            continue
        while at < len(data):
            head = first + number(at, offsets) + number(about, about_kind) + (struct.pack("<II", len(data), ms) + bytes(about - 8) if about else b"")
            head += b"" if single else number(0, lengths)
            if left < len(head) + 8:
                close()
            n = min(len(data) - at, left - len(head), 255 if lengths == 1 else 65535)
            head = head[:len(head) - len(number(0, 0 if single else lengths))] + (b"" if single else number(n, lengths))
            pieces.append((ms, head + data[at:at + n]))
            left -= len(head) + n
            at += n
            if single or len(pieces) >= most or left < 30:
                close()
    close()
    play = math.ceil(((frames * sound.lines if length is None else length) / sound.hz + preroll / 1000) * 1e7)
    body, k = b"".join(packets), not broadcast
    described = described or stream(own, AUDIO, sort(sound), mix)

    def head(n): return obj("8CABDCA1-A947-11CF-8EE4-00C00C205365", bytes(16), struct.pack("<QQQQQQIIII", k * n, 0, k * len(packets), k * play, k * play, preroll, 3 - k, size, size, sound.rate))
    objects = before + head(0) + described + said + after
    n = 30 + len(objects) + 50 + len(body) + len(behind)
    count = 3 + sum(map(bool, (before, said, after)))
    return obj("75B22630-668E-11CF-A6D9-00AA0062CE6C", struct.pack("<IBB", count, 1, 2), before + head(n) + described + said + after) + \
        guid("75B22636-668E-11CF-A6D9-00AA0062CE6C") + struct.pack("<Q", k * len(body) + 50) + bytes(16) + struct.pack("<QH", k * len(packets), 0x101) + body + behind
