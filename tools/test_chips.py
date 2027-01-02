#!/usr/bin/env python3
"""The storage chips of the model against those of a player: does chips_sim.py do what was measured?

    tools/test_chips.py [SEED]

What was measured is here once more, in numbers of its own, so that a mistake in the one is found by the other. Needs no file of the player."""
import os, random, struct, sys, types

os.environ["CHIPS"] = "real"
import chips_sim as chips
import storage_sim as sim

PAGES, SECTORS, GONE = 512, 4, 41
failed = []


def check(good, what, seen=""):
    print("PASS" if good else "FAIL", what, "" if good else seen)
    if not good:
        failed.append(what)


def page(n, of=0):
    """a page with songs: what it holds, and the eight bytes beside it"""
    return random.Random(f"{n} {of}").randbytes(SECTORS * 512), struct.pack("<4H", 0x48FF, 7, 3 << 12 | n, 1)


def chip(upto, pages=PAGES):
    f = sim.Flash(SECTORS, pages)
    f.board = types.SimpleNamespace(moved=True, blocks=64)
    for n in range(upto):
        f.program(1, n, page(n))
    return f


def bits(f, n):
    """what a reading of this page finds: None, it looks empty; GONE: it cannot be read; or so many wrong bits. What can be read has to be right"""
    at = 1, n
    if at not in f.p:
        return None
    if at in f.fail or None in f.hard.get(at, {}).values():
        return GONE
    assert f.p[at] in (page(n), page(n, 1), (bytes(SECTORS * 512), bytes(8))), at
    return max(f.real.counts(f, at))


def cut(f, n, us, of=0):
    f.cut, f.way = 0, us
    gone = f.off("program", 1, n, page(n, of))
    f.cut = f.way = None
    assert gone


def fill(f, n, to=None):
    for k in range(n, min(to or f.ppb, f.ppb)):
        f.program(1, k, page(k))


def share(seen, good):
    return sum(map(good, seen)) / len(seen)


gone, empty = (lambda n: n == GONE), (lambda n: n is None)
fine = lambda n: n is not None and n < GONE
few = lambda most: lambda n: n is not None and n <= most
TIMES = 60  # cuts for each row. The shares asked for are at least four standard deviations below those of the model: no seed fails by chance


def rows(seed):
    """One page is broken off after so many microseconds, then the rest of the block is written, and that page stays as it is"""
    fast = [n for n in range(14, 490) if n % 4 > 1]
    slow = [n for n in range(16, 490) if n % 4 == 0]  # those with the number 4k + 1 take their partner along a little later
    slower = [n for n in range(17, 490) if n % 4 == 1]
    # which pages, from, to | the page itself, at once; its partner, at once; the page, and its partner, when the block is full: how many of them at least, and what
    table = (
        (fast, 0, 45, (1, empty), None, (1, empty), (1, few(7))),
        (fast, 55, 150, (1, empty), None, (0.9, empty), (0.95, gone)),
        (fast, 160, 200, (0.6, empty), None, (0.1, gone), (1, gone)),
        (fast, 225, 280, (0.3, gone), None, (0.7, gone), (1, gone)),
        (fast, 300, 340, (0.9, gone), None, (0.6, gone), (0.6, gone)),
        (fast, 350, 370, (1, gone), None, (0.9, gone), (0.5, fine)),
        (fast, 380, 430, (1, lambda n: n and n > 20), None, (0.5, fine), (1, few(25))),
        (fast, 450, 606, (1, few(14)), None, (1, few(14)), (1, few(14))),
        (slow, 0, 90, (1, empty), (1, few(7)), (1, empty), (1, few(7))),
        (slow, 120, 200, (1, empty), (1, lambda n: 2 < n < 10), (0.75, empty), (0.97, gone)),
        (slow, 240, 440, (1, empty), (1, gone), (0.75, empty), (1, gone)),
        (slow, 460, 800, (0.3, empty), (1, gone), (0.3, gone), (1, gone)),
        (slow, 900, 1300, (1, gone), (1, gone), (1, gone), (1, gone)),
        (slow, 1400, 1540, (1, gone), (1, gone), (1, gone), (0.4, lambda n: fine(n) and n > 20)),
        (slow, 1700, 2000, (1, gone), (1, few(19)), (1, gone), (1, few(19))),
        (slow, 2100, 2250, (0.3, gone), (1, few(19)), (0.4, fine), (1, few(19))),
        (slow, 2400, 2600, (1, few(26)), (1, few(19)), (1, few(26)), (1, few(19))),
        (slower, 120, 280, (1, empty), (1, few(7)), (0.75, empty), (1, few(7))),
        (slower, 300, 420, (1, empty), (1, few(9)), (0.75, empty), (1, few(20))),
        (slower, 530, 800, (0.3, empty), (1, gone), (0.2, gone), (1, gone)),
    )
    for pages, low, high, *want in table:
        seen = [[], [], [], []]
        others = 0
        for _ in range(TIMES):
            n = random.choice(pages)
            f = chip(n)
            other = f.real.first.get(n) if pages is not fast else n + 6
            cut(f, n, random.uniform(low, high))
            seen[0].append(bits(f, n))
            seen[1].append(bits(f, other) if pages is not fast else None)
            others += any(not fine(bits(f, k)) for k in range(n) if k != other)
            fill(f, n + 1)
            seen[2].append(bits(f, n))
            seen[3].append(bits(f, other))
            others += any(not fine(bits(f, k)) for k in range(PAGES) if k not in (n, other))
        got = [None if not w else share(s, w[1]) for s, w in zip(seen, want)]
        name = "fast" if pages is fast else "slow, 4k" if pages is slow else "slow, 4k+1"
        check(all(w is None or g >= w[0] for g, w in zip(got, want)) and not others, f"a {name} page, broken off after {low} to {high} us: the page and its partner, at once and when "
              "the block is full, as on a player; no other page is hurt", (got, others))


def again():
    """The same place once more, whole: with the same contents, and with others. Each time the rest of the block is written after that"""
    def once_more(pages, low, high):
        """the page, and its partner: after the cut, and when the block is full"""
        seen = []
        for _ in range(TIMES):
            n = random.choice([n for n in range(16, 490) if n % 4 in pages])
            other = n + 6 if n % 4 > 1 else n - 6
            f = chip(n)
            cut(f, n, random.uniform(low, high))
            before = bits(f, other)
            f.program(1, n, page(n))
            assert f.p[1, n] == page(n)
            fill(f, n + 1)
            seen.append((bits(f, n), before, bits(f, other)))
        return seen

    for what, pages, low, high in (("fast", (2, 3), 0, 420), ("slow", (0, 1), 0, 200)):
        seen = once_more(pages, low, high)
        check(all(few(7)(a) and few(9)(c) for a, _, c in seen), f"the same contents once more over a {what} page that was broken off after {low} to {high} us: whole, and so is its partner", seen)
    seen = once_more((0,), 320, 800)
    check(all(few(7)(a) and gone(b) and gone(c) for a, b, c in seen), "  over a slow one, after 320 to 800 us: whole, and the partner is gone, as it was", seen)
    seen = once_more((0, 1), 1600, 2000)
    check(all(few(7)(a) and gone(c) for a, _, c in seen) and share([b for _, b, _ in seen], fine) > 0.8, "  after 1600 to 2000 us: whole, and the partner, which could still be read, is gone now", seen)
    for what, low, high, pages in (("fast", 60, 110, (2, 3)), ("fast", 130, 300, (2, 3)), ("slow", 300, 1000, (0,)), ("slow", 20, 90, (0, 1)), ("fast", 0, 45, (2, 3))):
        now, then, partner = [], [], []
        for _ in range(2 * TIMES):
            n = random.choice([n for n in range(16, 490) if n % 4 in pages])
            f = chip(n)
            cut(f, n, random.uniform(low, high))
            f.program(1, n, page(n, 1))
            now.append(bits(f, n))
            fill(f, n + 1)
            then.append(bits(f, n))
            partner.append(bits(f, n + 6 if what == "fast" else n - 6))
        if high < 100 and low < 50:
            check(all(few(19)(x) for x in now) and all(few(7)(x) for x in then + partner), f"other contents, a {what} page broken off after {low} to {high} us: it was untouched", (now, then, partner))
        elif (what, low) == ("fast", 130):
            check(share(now, gone) == 1 and share(partner, gone) == 1, "other contents, a fast page broken off after 130 to 300 us: nobody can read it, and its partner neither")
        else:
            limit = 17 if what == "fast" else 9
            check(all(few(limit)(x) for x in now) and share(then, lambda x: x > 20) > 0.9 and share(then, gone) > 0.5 and share(partner, gone) == 1,
                  f"other contents, a {what} page broken off after {low} to {high} us: it reads well at first, with {limit} wrong bits at most, and when the block is full it is gone, as its partner is",
                  (now[:9], then[:9], partner[:9]))


def broken_off(us):
    """A full block whose emptying was broken off then, and how many bits are wrong in each of its pages"""
    f = chip(PAGES)
    f.cut, f.way = 0, us
    f.off("erase", 1, 0)
    f.cut = f.way = None
    return f, [bits(f, n) for n in range(PAGES)]


def emptied():
    """A full block is emptied, and that is broken off"""
    alone = {0, 2, 3, 4, 502, 506, 509, 510}
    slow = {6, 9, 511} | {n for n in range(12, 510) if n % 4 < 2 and n not in (509, 506)}
    fast = set(range(PAGES)) - alone - slow
    for us, whole, looks_empty, lost in ((300, PAGES, 0, None), (900, 260, 0, None), (1600, 8, 0, None), (1900, 7, 0, None), (2400, 0, 0, None), (3250, 0, None, 0.95), (3500, 0, PAGES, 0.92),
                                         (3900, 0, PAGES, 0.72), (4050, 0, PAGES, 0.25), (4300, 0, PAGES, 0), (5500, 0, PAGES, 0)):
        good, story = True, []
        gone_later, gone_now, n = 0, 0, 0
        for _ in range(4):
            f, seen = broken_off(us)
            there, none = {n for n in range(PAGES) if fine(seen[n])}, seen.count(None)
            good &= abs(len(there) - whole) <= 6 and (us != 900 or there == fast | alone) and (us != 1600 or there == alone)
            good &= looks_empty is None or abs(none - looks_empty) <= (40 if looks_empty < PAGES else 0)
            if lost is not None:
                if none < PAGES:  # those that can be seen to be broken are in the way
                    f.p.clear(); f.fail.clear(); f.hard.clear(); f.top[1] = -1
                for k in range(64):
                    f.program(1, k, page(k, 1))
                    gone_now += gone(bits(f, k))
                fill(f, 64, 128)
                gone_later += sum(gone(bits(f, k)) for k in range(64))
                n += 64
            story.append((len(there), none))
            # emptied once more, to its end
            f.erase(1)
            fill(f, 0, 40)
            good &= all(few(19)(bits(f, k)) for k in range(40)) and not f.real.shallow
        if lost is not None:
            good &= abs(gone_later / n - lost) < 0.13 and (us != 4050 or gone_now == 0) and gone_now <= gone_later
        check(good, f"an emptying that is broken off after {us} us: {whole} pages can still be read, {'most' if looks_empty is None else looks_empty} look empty" +
              (f", and {lost:.0%} of what is written there is lost" if lost else ", and it is good" if lost == 0 else "") + "; emptied once more it is good", (story, gone_now, gone_later, n))
    # On the player that was one block each: 0, 257, 440, 509 and 512 pages. One is faster than another: after 2900 us it was 310, more than after 3000
    look_empty = {us: sum(broken_off(us)[1].count(None) for _ in range(24)) / 24 for us in (2500, 3000, 3100, 3300, 3500)}
    check(all(abs(look_empty[us] - seen) <= most for us, seen, most in ((2500, 0, 2), (3000, 257, 90), (3100, 440, 120), (3300, 509, 25), (3500, PAGES, 0))),
          "  until then more and more pages look empty, about as many as on the player", look_empty)
    f = chip(20)  # only the pages that were there are like that
    f.cut, f.way = 0, 3500
    f.off("erase", 1, 0)
    f.cut = f.way = None
    fill(f, 0)
    check(share([bits(f, k) for k in range(14)], gone) > 0.5 and all(few(19)(bits(f, k)) for k in range(26, PAGES)), "  only where something was written: a block with 20 pages is good behind them")


def zeros():
    nothing = bytes(SECTORS * 512), bytes(8)
    for n, hurt in ((0, None), (2, None), (3, None), (20, 14), (21, 15), (199, None)):
        f = chip(200)
        before = {k: bits(f, k) for k in range(200)}
        f.program(1, n, nothing)
        good = gone(bits(f, n)) and (hurt is None or gone(bits(f, hurt))) and f.p[1, n][1][0] != 0xFF
        check(good and all(fine(bits(f, k)) for k in before if k not in (n, hurt)), f"zeros over page {n} of 200: it cannot be read" + (f", and page {hurt} neither" if hurt else ""), (n, bits(f, n)))
    for n in (1, 22, 103):
        f = chip(200)
        f.program(1, n, nothing)
        partner = f.real.second[n]
        check(f.p[1, n] == page(n) and fine(bits(f, n)) and gone(bits(f, partner)), f"zeros over page {n}, and page {partner} is written: it stays as it was, and that one is gone")


def ends():
    """The last page of a block is weak if its number can be divided by four"""
    for end, want in ((None, None), (38, 38), ("level", "level"), ("lost", "lost")):
        fresh, rested, behind, others = [], [], [], []
        for _ in range(TIMES):
            n = 4 * random.randrange(3, 125)
            f = chip(n + 1)
            f.real.end = end
            fresh.append(bits(f, n))
            f.real.rest(f)
            rested.append((max(f.real.counts(f, (1, n))), f.real.needs(f, (1, n))))
            g = f.twin()
            g.program(1, n + 1, page(n + 1))
            behind.append((bits(g, n), g.real.needs(g, (1, n))))
            m = random.choice([k for k in range(5, 500) if k % 4])
            others.append(bits(chip(m + 1), m))
        good = all(3 < x < 20 for x in fresh) and all(few(7)(x) and not y for x, y in behind) and all(few(13)(x) for x in others)
        good &= {"None": all(13 < x < 41 for x, _ in rested), "38": all(x == (38, {}) for x in rested), "level": all(len(y) == 1 and None not in y.values() for _, y in rested),
                 "lost": all(list(y.values()) == [None] for _, y in rested)}[str(end)]
        check(good, "the last page of a block, if its number is 4k: up to 19 wrong bits at first, and after a while " +
              {"None": "14 to 40", "38": "38, if that was asked for", "level": "another level is needed, if that was asked for", "lost": "nobody can read it, if that was asked for"}[str(end)] +
              "; well again as soon as there is one more page; any other one has few", (fresh[:5], rested[:5], behind[:5], others[:5]))


def rules():
    """What a system must not do with such chips is noticed, and what it may do is not"""
    def table(kind, n):
        data = bytes([n]) * (SECTORS * 512)
        return data, struct.pack("<4H", kind << 12 | 0x8FF, sum(struct.unpack("<512H", data[:1024])) & 0xFFFF, n, 1)

    mark = bytes(SECTORS * 512), struct.pack("<4H", 0xFF, 0, 0, 0)

    def told(*steps):
        """what comes of these steps: ("erase", block), (block, page, what is written), ("cut", block, page, what was to be written), "start" """
        f = sim.Flash(SECTORS, 64)
        f.board = types.SimpleNamespace(moved=True, blocks=64)
        f.real.rules = True
        for step in steps:
            if step == "start":
                f.real.rest(f)
            elif step[0] == "erase":
                f.erase(step[1])
            elif step[0] == "cut":
                f.cut, f.way = 0, 130
                f.off("program", *step[1:])
                f.cut = f.way = None
            else:
                f.program(*step)
        return [w[0] for w in f.wrong]

    lists = [("erase", 6), (6, 0, table(10, 0)), (6, 1, table(10, 1))]  # the plain model has rules of its own for the other ones
    log = [("erase", 1), *[(1, n, page(n)) for n in range(15)]]
    check(told(*lists, *log) == [] and told(*lists, (6, 2, mark), (6, 3, table(10, 2)), *log) == [] and told(*log, "start", (1, 15, page(15))) == [],
          "what such chips forgive is not wrong: a block emptied right before its first page, a mark with its list behind it, a log that goes on")
    check(told(*log, ("cut", 1, 15, page(15)), "start", (1, 15, page(15)), (1, 16, page(16))) == [], "  nor the same once more over a page that was broken off")
    seen = [told((1, 0, page(0))), told(("erase", 1), "start", (1, 0, page(0))), told(*log, ("cut", 1, 15, page(15)), "start", (1, 15, page(15, 1))), told(*log, ("cut", 1, 15, page(15)), "start", (1, 16, page(16))),
            told(*lists, (6, 2, mark), ("erase", 2)), told(*lists, ("erase", 2), (6, 2, mark), (2, 0, page(0))), told(*lists, (6, 2, mark), (6, 3, mark))]
    want = ["the first page of a block that was not emptied in this run"] * 2 + ["something else over", "written behind", "block 2 is emptied while a mark is the last page of a list"] + \
        ["something else is written while a mark is the last page of a list"] * 2
    check(all(w in s for w, s in zip(want, seen)), "  a block that is not emptied in the same run, other contents over such a page, a page behind it, and anything else between a mark and its list: each is wrong", seen)

    f, left = chip(0, 64), []
    for n in range(40):
        f.program(1, n, page(n))
        f.real.ours.add(1)
        left.append(sorted(q for _, q in f.real.exposed(f)))
    first = f.real.second
    right = all(left[n] == [q for q in range(n + 1) if first.get(q, -1) > n or (q + 7 in f.real.first and q + 7 > n)] for n in range(40))
    check(right and left[17] == [13, 14, 15, 17] and left[4] == [1, 2], "what a later cut can still take along", (left[17], left[4]))
    good = True
    for q in range(10, 38):
        f = chip(q + 1, 64)
        f.real.ours.add(1)
        more = {1: 7, 0: 5, 3: 6, 2: 7}[q % 4]
        for n in range(q + 1, q + 1 + more):
            before = f.real.exposed(f)
            f.program(1, n, (page(n)[0], struct.pack("<4H", 0xD8FF, 0, 0, 0)))
        good &= bool(before) and not f.real.exposed(f) and f.real.can_be_weak(q + more) == (q % 4 == 1)
    check(good, "  and nothing of it with the table of the log 7, 5, 7 or 6 times behind the last page, if that has the number 4k + 1, 4k, 4k + 2 or 4k + 3; once less is too few. In the first "
          "case an eighth time, as the last page would be a weak one")


def rest():
    want = {6: 1, 9: 5, 12: 7, 13: 8, 508: 503, 511: 507}
    want.update({n + 6: n for n in range(10, 500) if n % 4 in (2, 3)})
    check(chips.pairs(512) == want, "which pages share their cells")
    good = True
    for n in (32, 64, 128, 256):
        p = chips.pairs(n)
        good &= len(set(p.values())) == len(p) == (n - 8) // 2 and not set(p) & set(p.values()) and {0, 2, 3, 4} == set(range(6)) - set(p) - set(p.values())
    check(good and not chips.pairs(16), "  and in smaller blocks; none in one with 16 pages")

    f = chip(30)
    cut(f, 30, 130)
    g = f.twin()
    g.program(1, 30, page(30, 1))
    g.real.age(g)
    check((1, 30) not in f.p and (1, 30) in f.real.cut and (1, 30) not in g.real.cut and (1, 36) in g.real.doomed and not f.real.soon, "what happens to a copy does not happen to the other one")

    good = True
    for us in (10, 130, 300, 590):  # looks empty, or is broken, or was done
        f = chip(30)
        cut(f, 30, us)
        good &= f.top[1] == (30 if (1, 30) in f.p else 29) and (us != 590 or f.top[1] == 30) and (us > 130 or f.top[1] == 29)
    check(good, "the last page of a block is the last one where something can be seen")

    f = chip(100, 128)
    kinds = [f.real.kind(what, n) for what, n in (("program", 20), ("program", 22), ("erase", 0))]
    seen = {(k, w): [f.real.moment(what, n, w) for _ in range(50)] for k, what, n in zip(kinds, ("program", "program", "erase"), (20, 22, 0)) for w in
            [None, 77, ("before", 0), ("after", 0), *(("half", i) for i in range(4)), *chips.AIMED]}
    whole = {"fast": 606, "slow": 2600, "erase": 6000}
    good = kinds == ["slow", "fast", "erase"] and all(0 <= x <= whole[k] for (k, _), v in seen.items() for x in v)
    good &= all(set(seen[k, 77]) == {77} and set(seen[k, ("before", 0)]) == {0} and set(seen[k, ("after", 0)]) == {whole[k]} for k in kinds)
    for k in kinds:
        for i, (low, high) in enumerate(chips.ROWS[k]):
            good &= all(low <= x <= high for x in seen[k, ("row", i)])
    check(good, "the power goes away when it is told to: after so many microseconds, in one of the rows, in one of the ways of the plain model, or by chance")

    looks = {}
    for what, n in (("program", 20), ("program", 22)):
        for i in range(4):
            for _ in range(20):
                f = chip(n)
                cut(f, n, ("half", i))
                looks.setdefault(i, []).append(bits(f, n))
    check(all(x is None for x in looks[3]) and share(looks[0], empty) == 0 and share(looks[1], empty) == 0, "  and what those ways say of a page is what they say in the plain model", looks)

    code = "import storage_sim as s; f = s.Flash(4, 32); print(f.real, s.CHIPS == '')"
    import subprocess
    plain = subprocess.run([sys.executable, "-c", code], cwd=os.path.dirname(os.path.abspath(__file__)), env={**os.environ, "CHIPS": ""}, capture_output=True, text=True).stdout.strip()
    check(plain == "None True", "without CHIPS all is as it was", plain)


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    random.seed(seed)
    rest()
    rows(seed)
    again()
    emptied()
    zeros()
    ends()
    rules()
    print(f"{len(failed)} failed; seed {seed}" if failed else f"0 failed; seed {seed}")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
