"""How pictures are packed: for mkassets.py, which makes them, and gfx.c, which unpacks them.

Each of them is one long number. All that are possible are parted among the shades of the first pixel, as large a part for each as it is likely, and
the part that the number lies in is parted among those of the next pixel, and so on. So a shade that was to be expected costs next to nothing. What
is likely follows from the pixels to the left and above: each leaves one of 16 states, and a table says which of 16 lists of parts belongs to these
two. The lists are worked out from the pictures, and the table for large ones, too."""
import math

LARGE = 18  # from this width on a picture is a large one
HOT = 14  # not a shade, but another color: what matters most in a large one
SHADES = (0, 15, 3, 12, 9, 6), (0, 15, 2, 10, 5, HOT)  # of a small and of a large one, the most frequent first
DARK = 0, 15, 5, 13, 11, 8  # instead of those of a small one where it is dark on light: that swallows soft edges, and letters looked too thin
LISTS = 16
# The state that a pixel leaves: by that of the one to its left (a word for each; 0 at the beginning of a row) and the number of its shade.
# The best of some millions that were tried. Any other would do, too: the pictures stay the same and only need more room.
STATES = "09f42e82 5b57da20 8b876a4e 84c75e78 8b51335c 84c7eee5 0457d3bc aba71ac1 07f2ef2f 2b8138a3 0b5dda8d 8b3615bc 04c4e3e3 5457da8e 04f2d1f3 8457e33c".split()
ABOVE = 10  # what stands above the first row
# The list that belongs to two states: that of the pixel above (a word for each) and that of the one to the left. First for small pictures, where it is settled,
# then for large ones, where the search for a better one begins. So the other pictures are packed as before when one of them changes.
TABLES = [table.split() for table in (
    """bf0b0bf0b2b0e60f aa210a10f000ff00 ff0a05e00a0d2622 aa0a0bb0b01e0f00 00d00202020d2d22 1b0b0baabfa0bf00 fa0a2ff2f0f0d000 a05f0ff000022002
       1ba1fbaa1eaf6b0a 22d222d2222222d2 aa0b0af0b0a0af00 f02a2000a202e620 100f0005f0f290d7 b00a0a05a2f20550 f020d000f20da222 f00d2002fdfd2d2d""",
    """115108b512a08ffe 1621d166127d16e1 62222622f0226d50 faaa217612250020 0d222dd202220dd2 8c060e6610ad4464 16d1db6df57516e6 b5d7265da2726662
       110101ba10ba1111 2222220220222022 10002e00127d806e f622255db20dfdd2 1c0b741010a03c64 16d6dc65109d496e 0a672c55f072c65c 80602e76e222e07e""")]


def shaded(px, shades):
    return [min(shades, key=lambda s: abs(s - round(15 * p))) for p in px]


def inside(pic):
    """A large picture without its empty edges: how much that is at each side, how much above and below, and what is left."""
    w, h, px = pic
    if w < LARGE:
        return 0, 0, pic
    rows, columns = [y for y in range(h) if any(px[y * w:(y + 1) * w])], [x for x in range(w) if any(px[x::w])]
    side, end = min(columns[0], w - 1 - columns[-1], 15), min(rows[0], h - 1 - rows[-1], 15)
    return side, end, (w - 2 * side, h - 2 * end, [v for y in range(end, h - end) for v in px[y * w + side:(y + 1) * w - side]])


def coded(pic):
    """The number of each shade, and its place in the table of lists. The second half of that is for large pictures."""
    large = pic[0] >= LARGE
    w, _, px = inside(pic)[2]
    above = [ABOVE] * w
    for i in range(0, len(px), w):
        state = 0
        for x, v in enumerate(px[i:i + w]):
            v = SHADES[large].index(v)
            yield large, above[x], state, v
            above[x] = state = int(STATES[state][v], 16)


def parts(count):
    """Whole numbers with the sum of 256, so that these shades cost the least."""
    all_ = sum(count)
    n = [max(256 * c // all_, 1) if c else 0 for c in count]
    while sum(n) != 256:
        more = 1 if sum(n) < 256 else -1
        n[min((i for i, c in enumerate(count) if c and n[i] + more), key=lambda i: count[i] * math.log2(n[i] / (n[i] + more)))] += more
    return n


def cost(count, part):
    return sum(c * (8 - math.log2(p) if p else math.inf) for c, p in zip(count, part) if c)


def pack(pics, others=()):
    """Finds the lists. Returns them, which one serves each place in the tables, and what packs a picture into a string of bits that others
    follow. pics: those in the system; others: those that are not. They hardly count, but every shade that they have gets a part."""
    seen = {}
    for some, weight in (pics, 1000), (others, 1):
        for pic in some:
            for *place, v in coded(pic):
                seen.setdefault(tuple(place), [0] * len(STATES[0]))[v] += weight

    def suiting(use):
        """the lists with which these places cost the least, and how much that is"""
        lists = [parts([sum(c) for c in zip(*those)]) if (those := [seen[p] for p in seen if use[p] == n]) else [256 // len(STATES[0])] * len(STATES[0])
                 for n in range(LISTS)]
        return lists, sum(cost(c, lists[use[p]]) for p, c in seen.items())
    use = {(large, up, left): int(TABLES[large][up][left], 16) for large, up, left in sorted(seen)}
    lists, now = suiting(use)
    while True:
        better = {p: min(range(LISTS), key=lambda n: cost(seen[p], lists[n])) if p[0] else use[p] for p in use}
        others, least = suiting(better)
        if least >= now:
            break
        use, lists, now = better, others, least
    assert max(map(max, lists)) < 256
    return lists, use, packer(lists, use)


def packer(lists, use):
    """..the last of these, for lists that are there already"""
    def packed(pic, rest):
        low, size, bits = 0, 1 << 24, 24
        for *place, v in coded(pic):
            part = lists[use[tuple(place)]]
            low += (size >> 8) * sum(part[:v])
            size = (size >> 8) * part[v]
            if size < 1 << 24:
                low, size, bits = low << 8, size << 8, bits + 8
        for n in range(0, bits + 1, 4):  # the shortest beginning that is right with what follows; None: whatever that is
            open_ = bits - n
            tail = int((rest or "")[:open_].ljust(open_, "0") or "0", 2)
            head = -(tail - low >> open_)
            if (head << open_) + (tail if rest is not None else (1 << open_) - 1) < low + size:
                break
        edges = "{:04b}{:04b}".format(*inside(pic)) if pic[0] >= LARGE else ""
        return edges + (f"{head:0{n}b}" if n else "") + (rest or "")
    return packed


def chained(pics, packed):
    """All of them in one string of bytes, each beginning where the one before it still leaves it open what follows; and where, in half bytes."""
    start, bits = [], ""
    for pic in reversed(pics):
        bits = packed(pic, bits)
        start.insert(0, len(bits))
    return octets(bits), [(len(bits) - n) // 4 for n in start]


def octets(bits):
    return bytes(int(bits[i:i + 8].ljust(8, "0"), 2) for i in range(0, len(bits), 8))
