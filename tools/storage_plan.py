#!/usr/bin/env python3
"""The first writes to the built-in storage of a real player, each compared with what has to happen there.

  storage_plan.py before LOOK                may the trials begin?
  storage_plan.py plan   LOOK                what they will do on exactly this storage, and the numbers to go by
  storage_plan.py dry    LOOK NOTES          has `dry` listed what the model does, and nothing else?
  storage_plan.py start  LOOK NOTES          has `start` done that, and are the tables now those of the model?
  storage_plan.py write  BEFORE NOTES        has `write` done only what saving may do? BEFORE: the look right before it
  storage_plan.py same   NOTES LOOK          the look after a trial: are the tables what they were at its end?
  storage_plan.py sums   SUMS SUMS [FILES BYTES]    is every file still the same?
  storage_plan.py files  NOTES 0|1           the first or the second run of `files`

Nothing in here talks to a player. LOOK, NOTES and SUMS are files that `tools/player.py try WORD` has kept. A script calls the functions of the same names with
what is in these files; each returns a list with one line for everything that is not as it should be. An empty one means: go on. Anything else means: stop, write
nothing more, keep the notes. plan() needs the start program of a player ($BOOTRECORD, see tools/parts.py) and the system as built here, which has to be the one that
runs on the player: it makes the same storage in the model of storage_sim.py, and lets the system do the trials there."""
import collections, functools, os, random, struct, sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import storage_notes as N

ROOM = 64                # pages that have to be left behind the lists and the logs before the first trial: they need 42 of the list
FRONT = 72               # nand.c looks for a block for its lists among so many,
KEPT = 0x7FFD            # ..and among those that were emptied less often than this, which is what it notes for the one that it keeps for them
MOVES = 451              # a piece only moves to another block when its log has come so far
TAIL = 8                 # so many pages of a log in order may be missing when the map names it: nand.c
MOST = 40                # pages of data that `write` saves besides what it copies: with a small file and the settings it is 16
SETTINGS = "A02OS.CFG"   # the only file that may change, or be new
READS, WRITES, TRIES, NOTED = range(4)
TRIAL, MAGIC, WORDS = 0x137F00, 0x4C414952, {"dry": 4, "start": 64}    # struct trial in os/src/trial.h
LISTS = {9: "directory", 10: "image", 11: "part", 12: "list"}


class Wrong(Exception): pass


def checked(f):
    @functools.wraps(f)
    def g(*a, **k):
        try:
            return f(*a, **k) or []
        except Wrong as e:
            return [str(e)]
        except struct.error:
            return ["the notes are not complete"]
    return g


def ended(raw, allowed):
    """The tables that a trial has copied at its end. It has to have gone through, with nothing refused or strange"""
    _, writes, why, state, repaired = struct.unpack_from("<I4B", raw)
    late = N.given_up(raw)
    if late: raise Wrong(late[0])
    rest = raw[8 + N.STEP.size:]
    if len(rest) < N.look_size() or struct.unpack_from("<I", rest)[0] != N.LOOK: raise Wrong("it ended before the tables were copied")
    look = N.Look(rest)
    if state: raise Wrong(f"the storage was not found: nand_init {state}")
    if writes != allowed: raise Wrong(f"this trial {N.WRITES[writes]}, and it should be one that {N.WRITES[allowed]}")
    if repaired: raise Wrong(f"the player started anew for its storage: {repaired}")
    if why: raise Wrong(f"it stopped writing: {why} = {N.WHY[why]}")
    if look.doubt: raise Wrong(f"closed: {look.doubt} = {N.DOUBTS.get(look.doubt)}")
    found = N.problems(look)
    if found: raise Wrong("does not fit the rules: " + "; ".join(found[:4]))
    if look.steps > N.STEPS or look.runs > N.RUNS or look.pages > N.PAGES: raise Wrong(f"not everything has found room in the notes: {look.steps} steps, {look.runs} runs, {look.pages} pages")
    return look


# what: 1 a page, 2 a block emptied; more: so many pages behind it; mark: a list whose sum is wrong on purpose, as long as something is being changed
Step = collections.namedtuple("Step", "what chip block page more kind piece of there turn mark alone")      # alone: says of a piece that it is only in its log


def steps(look):
    out = []
    for s in map(N.STEP.unpack, look.step):
        what, there, chip, block, page, more, *extra = s[:10]
        kind = extra[0] >> 12 if what == 1 else 0
        out.append(Step(what, chip, block, page if what == 1 else 0, more if what == 1 else 0, kind, extra[1] if kind == 4 else 0, extra[2] & 0xFFF if kind == 4 else 0, there, s[-2], kind in LISTS and not extra[1], kind == 4 and extra[2] >= 0xF000))
    return out


def words(s):
    if s.what == 2: return f"chip {s.chip} block {s.block} emptied"
    return f"chip {s.chip} block {s.block} page {s.page}" + (f" to {s.page + s.more}" if s.more else "") + ": " + N.KINDS.get(s.kind, f"kind {s.kind}") + (f" of piece {s.piece}, page {s.of}" if s.kind == 4 else "")


def logs(chip): return {l[0]: l for l in chip.logs if l[0] != 0xFFFF}


def order(chip): return [chip.order >> i & 1 for i, l in enumerate(chip.logs) if l[0] != 0xFFFF]


def tables(look):
    return [{"directory": c.directory, "list of logs": c.list, "parts of the map": parts(c), "map": c.map, "logs": list(logs(c).values()), "empty blocks": c.empty, "order of the logs": order(c), "signature": c.signed} for c in look.chip]


def differ(want, got, but=()):
    for z, (a, b) in enumerate(zip(tables(want), tables(got))):
        for name in a:
            if name not in but and a[name] != b[name]:
                if name == "map": a[name], b[name] = ({n: block for n, block in x.items() if y.get(n) != block} for x, y in ((a[name], b[name]), (b[name], a[name])))
                raise Wrong(f"chip {z}, {name}: {str(b[name])[:160]}, and it should be {str(a[name])[:160]}")
    if want.image_list != got.image_list: raise Wrong(f"the blocks of the firmware image: {got.image_list}, and they should be {want.image_list}")


def parts(chip):
    """The block of each part of the map, by what its first page says"""
    return {extra[2] & 0xFFF: block for block, (_, extra) in chip.pages.items() if extra[0] >> 12 == 11}


def part(look, z, n):
    """block and page of a part of the map, if the driver had it in memory at the end; else None"""
    for i in range(3):
        at = 0x203790 + 12 * i
        if look.tables[at - 0x203600] == 0xB0 | z and look.tables[at + 1 - 0x203600] == n: return look.r16(at + 4), look.r16(at + 6)


def bad_ones(chip): return [block for block, (_, extra) in chip.pages.items() if extra[0] & 0xFF != 0xFF]


def with_data(chip): return [block for block in chip.map.values() if block not in chip.blank]


def to_spare(look, chip):
    """so many more blocks of this chip can become bad before the boot program makes the disk smaller"""
    good = look.blocks - len(bad_ones(chip))
    return (good - good // 256 - 29) % 16


@checked
def before(raw, first=True):
    """Is the storage in order, and is there room enough? Then the trials meet only what is simple. first: nothing has been written yet, or only by `start` and `write`. Later the driver has
    moved its lists by itself when they were full, so they may be at any page"""
    look = ended(raw, READS)
    out = []
    if look.steps: out.append(f"{look.steps} steps in a trial that only reads")
    if look.lost_logs: out.append(f"{look.lost_logs} logs that the boot program has lost")
    most = look.per_block - 1 - ROOM
    for c in look.chip:
        out += [f"chip {c.z}: log {n} is at page {l[2]}: it should be copied before the first trial, above {look.per_block - 9} the start does that" for n, l in logs(c).items() if l[2] != 0xFFFF and l[2] > look.per_block - 9]
        here = part(look, c.z, 0)
        for name, page in ("list of logs", c.list[1]), ("directory", c.directory[1]), ("first part of the map", here[1] if here else 0):
            if first and page > most: out.append(f"chip {c.z}: the {name} is at page {page}, at most {most}")
        # Without one the start copies a block with data elsewhere: find_spare() in nand.c. That is never to happen in the first writes
        if (logs(c) or with_data(c)) and not [b for b, n in c.empty if b < FRONT and n <= KEPT]:
            out.append(f"chip {c.z}: no empty block among the first {FRONT}: the start would have to copy one with data elsewhere")
        if not to_spare(look, c): out.append(f"chip {c.z}: no block to spare")
    return out


def calm(f, on=True):
    """No last page of a block is weaker than any other page. This system moves a list away from a weak one, and no plan can know where they are: the notes do not say it"""
    import storage_sim as sim
    f.faint = None if on else sim.ENDS
    if f.real: f.real.end = 4 if on else None


def model(look, sim, syms, boot):
    """A storage for storage_sim.py with the tables that the look shows. What was in the pages it does not say, and it does not matter here: each says of itself what it has to"""
    per = look.per_block
    f = sim.factory(look.per_page, per, look.chips, look.blocks, syms, boot, look.image_list, [c.z * sim.CHIP + block for c in look.chip for block in bad_ones(c)])
    calm(f)
    m, data = sim.Maker(f, syms, boot, look.chips, look.blocks), b"\x33" * (look.per_page * 512)
    for c in look.chip:
        def put(block, page, what, *extra):
            f.p[c.z * sim.CHIP + block, page] = what, struct.pack("<4H", *extra)
            f.top[c.z * sim.CHIP + block] = max(page, f.top.get(c.z * sim.CHIP + block, -1))
        kind, in_order = 0x48FF | c.z << 8, dict(zip(logs(c), order(c)))
        for n, block in c.map.items():
            if block in c.blank: continue
            log, age = logs(c).get(n), 0
            if log and log[2] != 0xFFFF:
                first = c.pages[log[1]][1]                          # its first page: which one of the piece it is, and the age
                age, at, table = first[2] >> 12, first[2] & 0xFFF, [0xFFFF] * 512
                pages = log[2] + 1 - (not in_order[n] and log[2] > 0)
                for page in range(pages):
                    table[(at + page) % per] = page
                    put(log[1], page, data, kind, n, (at + page) % per | age << 12, first[3] if not page else 0)
                if pages <= log[2]:                                 # and its table at the end
                    t = struct.pack("<512H", *table)
                    m.w(sim.BUF, t)
                    put(log[1], pages, t + bytes(len(data) - 1024), 0xD8FF | c.z << 8, m.call(0x1160C8, sim.BUF, 1024) & 0xFFFF, 0, 0)
            if log and not age:                                     # nothing was ever written to the block itself but the mark that says so
                put(block, 0, data, kind, n, 0xF000, 0)
                continue
            for page in range(per): put(block, page, data, kind, n, page | (age - 1 & 15) << 12 if log else page, 0)
        for block, (_, extra) in c.pages.items():                    # what was put aside
            if extra[0] == kind and 0x800 <= extra[1] < 0x7800: put(block, 0, data, *extra)
        # The tables, each written as often as in reality. Where a part of the map is that was not in memory, the look does not say
        moves, places = {}, parts(c)
        for n in range(c.parts):
            slot = 0x203790 + 12 * m.call(0x115914, c.z, n)
            blocks = [c.map.get(256 * n + i, 0xFFFF) for i in range(256)]
            known, new = part(look, c.z, n), blocks != [*m.r16(m.r32(slot + 8), 256)]      # in a chip without data the start may have given one empty block for another
            m.w(m.r32(slot + 8), struct.pack("<256H", *blocks))
            for k in range(known[1] if known else 2 * bool(new or set(c.map.values()) - c.blank)): m.call(0x11579E, slot, 1 - k % 2)
        # This system may have put any of them into another block since then. The directory names the parts; the others are found by what their pages say
        times = c.directory[1] // 2
        for n in reversed(range(c.parts)):
            slot = 0x203790 + 12 * m.call(0x115914, c.z, n)
            there, now = m.r16(slot + 4)[0], places.get(n)
            if now is not None and there != now:
                m.w(slot + 4, struct.pack("<H", now))
                m.call(0x1156C4, slot)
                moves[there], times = now, times - 1
        m.call(0x115AE6, c.z)
        m.w(sim.LOGS, struct.pack("<144H", *look.lists[c.z]))
        m.w(sim.PLACES + 20 * c.z + 15, struct.pack("<H", c.order))
        for k in range(c.list[1]): m.call(0x1159D4, c.z, 0, 1 - k % 2)
        for _ in range(times): m.call(0x1156C4, slot)
        moves.update({there: now for there, now in ((m.r16(sim.PLACES + 20 * c.z)[0], c.directory[0]), (m.r16(sim.PLACES + 20 * c.z + 4)[0], c.list[0])) if there != now})
        lifted = {now: [f.p.pop((c.z * sim.CHIP + there, page)) for page in range(f.top.pop(c.z * sim.CHIP + there) + 1)] for there, now in moves.items()}
        for block, pages in lifted.items():
            if c.z * sim.CHIP + block in f.top: raise Wrong(f"chip {c.z}: block {block} is in use in the model")
            f.top[c.z * sim.CHIP + block] = len(pages) - 1
            f.p.update({(c.z * sim.CHIP + block, page): what for page, what in enumerate(pages)})
    f.wrong, f.theirs, f.steps, f.boots, f.ends, f.programs, f.erases, f.board = [], [], [], [], [], 0, 0, None
    f.guest = f.foreign = True                                       # it was the original system, or the installer, that has written last
    return f


@checked
def plan_into(out, raw, record=None, system=None, words=("dry", "start")):
    look = ended(raw, READS)
    system = str(system or Path(__file__).resolve().parent.parent / "os")
    record = record or os.environ.get("BOOTRECORD")
    if not record: raise Wrong("the player's start program is needed: BOOTRECORD=file, see tools/parts.py")
    import storage_sim as sim
    syms, boot, state = sim.symbols(system + "/a02os.elf"), Path(record).read_bytes()[:0xB508], random.getstate()
    random.seed(1)
    try:
        flash = model(look, sim, syms, boot)
        def trial(f, mode, what):
            p = sim.Player(f, syms, boot, system, look.chips, look.blocks, mode)
            p.w(TRIAL, struct.pack("<II4B", MAGIC, ~MAGIC & 0xFFFFFFFF, 1, 0, what, 1))
            p.w(syms["trial_on"], struct.pack("<I", 1))
            p.bring_back()
            p("trial_storage")
            return N.fetch(p.r)
        there = ended(trial(flash.twin(), READS, 2), READS)
        differ(look, there)                                          # is it the same storage?
        for word, mode in ("dry", TRIES), ("start", NOTED):
            if word not in words: continue
            f = flash.twin()
            out[word] = trial(f, mode, WORDS[word])
            ended(out[word], mode)
            if f.wrong: raise Wrong(f"in the model, {word}: {f.wrong[:2]}")
            after = trial(f, READS, 2)
            found = same(out[word], after)
            if found: raise Wrong(f"in the model, after {word}: {found[0]}")
        out["look"] = raw
    finally:
        random.setstate(state)


def plan(raw, record=None, system=None, words=("dry", "start")):
    """What `dry` and `start` do on exactly the storage of this look: {"look", "dry", "start"}, each as notes of a trial. "wrong": why there is no plan, else empty. words: only these of the two"""
    out = {}
    out["wrong"] = plan_into(out, raw, record, system, words)
    return out


def marks(all):
    """The blocks that get the two marks of a piece that is only in its log"""
    return {(s.chip, s.block) for s in all if s.alone}


def without_marks(all, those):
    """Whether these marks are there already the look does not say: they may be missing in the steps, each with the emptying before it"""
    left = []
    for s in all:
        if s.alone and (s.chip, s.block) in those:
            if left and left[-1].what == 2 and (left[-1].chip, left[-1].block) == (s.chip, s.block): left.pop()
            continue
        left.append(s)
    return left


def step_by_step(want, got):
    """The look does not say at which page of its block a part of the map is, if it was not in memory: there each only has to go on from the first one"""
    want = without_marks(want, marks(want) - marks(got))
    shift, emptied = [{}, {}], set()                                 # in a trial that writes nothing, what it has emptied is still there
    def moved(s, side):
        if not s or s.kind != 11: return s
        return s._replace(page=s.page - shift[side].setdefault((s.chip, s.block), s.page))
    for i in range(max(len(want), len(got))):
        a, b = (x[i] if i < len(x) else None for x in (want, got))
        if not a or not b or moved(a, 0)._replace(there=0, turn=0) != moved(b, 1)._replace(there=0, turn=0):
            raise Wrong(f"step {i + 1} is {words(b) if b else 'missing'}, and it should be {words(a) if a else 'none'}")
        if b.what == 1 and b.there != 255 and (b.chip, b.block) not in emptied: raise Wrong(f"step {i + 1}, {words(b)}: this page was not empty before ({N.READS.get(b.there)})")
        if b.what == 2: emptied.add((b.chip, b.block))
        if a.there != b.there: raise Wrong(f"step {i + 1}, {words(b)}: before it was {N.READS.get(b.there)}, in the model {N.READS.get(a.there)}")


@checked
def dry_start(planned, raw):
    """The first turn of `dry`: the start, with a save in each chip. Step by step what the model does"""
    if planned.get("wrong"): return planned["wrong"]
    look = ended(raw, TRIES)
    differ(ended(planned["look"], READS), look)
    step_by_step([s for s in steps(ended(planned["dry"], TRIES)) if not s.turn], [s for s in steps(look) if not s.turn])


@checked
def dry(planned, raw):
    """Nothing is written yet. The other turns are the small file, each as if nothing of what comes before it had happened: only what a save may do"""
    found = dry_start(planned, raw)
    if found: return found
    all = steps(ended(raw, TRIES))
    for turn in sorted({s.turn for s in all} - {0}): allowed(ended(planned["look"], READS), [s for s in all if s.turn == turn])


@checked
def start(planned, raw):
    """What the start had to put right, and nothing else"""
    if planned.get("wrong"): return planned["wrong"]
    want, look = ended(planned["start"], NOTED), ended(raw, NOTED)
    step_by_step(steps(want), steps(look))
    differ(want, look)
    return [f"chip {c.z}: its list is not signed" for c in look.chip if c.signed != 1]


@checked
def write(was, raw):
    """A small file and the settings. Which pages that takes depends on what is on the disk, but there are rules for each of them"""
    was, look = ended(was, READS), ended(raw, NOTED)
    magic, *went = N.TRIAL_WROTE.unpack_from(raw, 8 + N.STEP.size + N.look_size())
    if magic != N.WROTE: raise Wrong("nothing is noted of the small file")
    if any(went[:8]): raise Wrong("the small file: " + ", ".join(f"{name}: {r}" for name, r in zip(N.FILE, went) if r))
    allowed(was, steps(look), look)
    return [f"chip {c.z}: its list is not signed" for c in look.chip if c.signed != 1]


def allowed(was, all, now=None):
    """Only what a save may do: pages go into logs, empty blocks and lists, each one the next that is free there. A block is only emptied if it was empty, or if everything in it was
    written to another one before, and then the map and the list have named that one: else the power going away would lose both. now: the tables after it, if it was really written"""
    copied, other = [], 0
    for c in was.chip:
        use = {block: ("map", n) for n, block in c.map.items()}
        use.update({l[1]: ("log", n) for n, l in logs(c).items()})
        use.update({block: ("empty", 0) for block, _ in c.empty if block < 0xFFFE})
        use.update({block: ("part", 0) for block, (_, e) in c.pages.items() if e[0] >> 12 == 11 and block not in use})
        use[c.directory[0]], use[c.list[0]] = ("directory", 0), ("list", 0)
        top = {l[1]: l[2] if l[2] != 0xFFFF else -1 for l in logs(c).values()}
        top[c.list[0]], top[c.directory[0]] = c.list[1], c.directory[1]
        old, count = {n: [block] + [l[1] for l in [logs(c).get(n)] if l] for n, block in c.map.items()}, collections.Counter()
        named = {}                                                   # a copy, but for its last pages, that the map names (11), and then the list as well (12)
        for i, s in enumerate(all):
            if s.chip != c.z: continue
            role, n = use.get(s.block, ("in no table", 0))
            say = f"step {i + 1}, {words(s)}; this block is: {role}" + (f" {n}" if role in ("map", "log") else "")
            if s.what == 1 and s.there != 255 or s.what == 2 and not s.there: raise Wrong(f"{say}; before it was {N.READS.get(s.there)}")
            if s.what == 2:
                if role == "in no table": raise Wrong(say)
                if role in ("map", "log") and not any(k == was.per_block and use.get(b) == ("log", n) and b != s.block for b, k in count.items()) and s.block in old.get(n, []):
                    raise Wrong(f"{say}; nothing has copied all of its pages before")
                if role in ("map", "log") and s.block in old.get(n, []) and not any(k == 12 and use.get(b) == ("log", n) and b != s.block for b, k in named.items()):
                    raise Wrong(f"{say}; the map and the list in the flash do not name its copy yet")
                if role in ("directory", "part") or role == "list" and not any(use.get(b) == ("list", 0) and b != s.block and k > 1 for b, k in count.items()): raise Wrong(f"{say}; it is still in use")
                use[s.block], top[s.block], count[s.block] = ("empty", 0), -1, 0
                named.pop(s.block, None)
                continue
            if role in ("in no table", "map"): raise Wrong(say)
            if s.kind == 4 and role != "empty" and (role, n) != ("log", s.piece) or s.kind == 13 and role != "log" or s.kind in LISTS and role not in ("empty", LISTS[s.kind]) or s.kind not in (4, 13, *LISTS):
                raise Wrong(say)
            if role == "empty": use[s.block], top[s.block] = (LISTS.get(s.kind, "log"), s.piece), -1
            if s.block in top and s.page != top[s.block] + 1: raise Wrong(f"{say}; the next page there is {top[s.block] + 1}")
            top[s.block] = s.page + s.more
            count[s.block] += 1 + s.more
            if s.kind == 11 and not s.mark: named.update({b: 11 for b, k in count.items() if k >= was.per_block - TAIL and use[b][0] == "log" and b not in named})
            if s.kind == 12 and not s.mark: named.update({b: 12 for b, k in named.items() if k == 11})
            if s.kind == 4 and s.more == was.per_block - 1: copied.append((c.z, s.piece, s.block))
            elif s.kind == 4: other += 1 + s.more
        if now:
            a = now.chip[c.z]
            if (a.size, a.parts) != (c.size, c.parts): raise Wrong(f"chip {c.z} has {a.size} blocks, before {c.size}")
            for n in sorted(set(c.map) | set(a.map)):
                if c.map.get(n) != a.map.get(n) and (c.z, n, a.map.get(n)) not in copied: raise Wrong(f"chip {c.z}: piece {n} has moved from block {c.map.get(n)} to {a.map.get(n)}, and was not copied")
            for name, block, page in [("list of logs", *a.list), ("directory", *a.directory)] + [(f"log {n}", l[1], l[2] if l[2] != 0xFFFF else -1) for n, l in logs(a).items()]:
                if page != top.get(block, -1) or name[:4] == "log " and use.get(block) != ("log", int(name[4:])): raise Wrong(f"chip {c.z}: the {name} is in block {block} at page {page}, but was written to page {top.get(block, -1)}")
            here, there = {b for b, _ in a.empty if b < 0xFFFE}, {b for b, (role, _) in use.items() if role == "empty"}
            if here != there: raise Wrong(f"chip {c.z}: in the list of empty blocks and not empty, or the other way round: {sorted(here ^ there)[:9]}")
    for z, n, block in copied:
        log = logs(was.chip[z]).get(n)
        if not log or log[2] == 0xFFFF or log[2] < was.per_block - 512 + MOVES: raise Wrong(f"chip {z}: piece {n} is copied to block {block}, and it had no log that was nearly full")
    if len(copied) > 1: raise Wrong(f"{len(copied)} pieces are copied, at most one is expected")
    if other > MOST: raise Wrong(f"{other} pages of data besides that, at most {MOST} are expected")
    if any(s.chip for s in all if s.kind == 4): raise Wrong("a page of data in another chip than the first one")


@checked
def same(notes, raw):
    """The boot program has started once more since then. It has nothing to put right after this system"""
    differ(ended(notes, notes[4]), ended(raw, READS))


@checked
def sums(first, raw, files=None, size=None):
    """All files are the same. But that of the settings, which may be new: this system could not save them before. And every page in use says that it is the one it is read as"""
    for s in first, raw:
        if N.given_up(s): raise Wrong(N.given_up(s)[0])
        if N.sums(s) is None: raise Wrong("these are not the sums of files")
        if N.sums(s)[1]: raise Wrong(f"{N.sums(s)[1]} files could not be read")
    was, now, own = N.sums(first)[0], N.sums(raw)[0], N.name_sum(SETTINGS)
    if files is not None and (len(was), sum(f[1] for f in was)) != (files, size): raise Wrong(f"{len(was)} files with {sum(f[1] for f in was)} bytes before the trials, and it should be {files} with {size}")
    here, there, astray = collections.Counter(now), collections.Counter(was), (N.places(raw) or (0, 0))[1]
    return [f"{astray} pages are read as another one than they say"] * bool(astray) + [f"a file with {f[1]} bytes (name {f[0]:08x}, sum {f[2]:08x}) {'is new or has changed' if x is here else 'is gone or has changed'}"
            for x, y in ((there, here), (here, there)) for f in sorted((x - y).elements()) if f[0] != own]


@checked
def files(raw, again):
    """The longer trial: a hundred files and a large one"""
    if raw[4] == READS and struct.unpack_from("<I", raw, 8 + N.STEP.size)[0] == N.LOOK: look = ended(raw, READS)
    else: look = ended(raw, WRITES)
    magic, large, second, stages, _, *all = N.TRIAL_FILES.unpack_from(raw, 8 + N.STEP.size + N.look_size())
    if magic != N.FILED: raise Wrong("nothing is noted of the files")
    if second != again: raise Wrong(f"this was the {('first', 'second')[second]} run")
    want = ((102, 50, 102, 102) if again else (1, 100, 1, 102))[:4]
    out = [f"it ended in stage {stages} of 4"] if stages != 4 else []
    for name, n, (done, bad, which, why, *_) in zip(N.STAGES[again], want, zip(*[iter(all)] * 6)):
        if bad or done != n: out.append(f"{name}: {done} of {n}, {bad} not as they should be, the first one is number {which}: {N.OTHER.get(why, f'error {why}')}")
    return out + [f"chip {c.z}: its list is not signed" for c in look.chip if c.signed != 1]


def numbers(planned):
    """What to go by, as text"""
    look, out = N.Look(planned["look"][8 + N.STEP.size:]), []
    for c in look.chip:
        here, front = part(look, c.z, 0), sorted(b for b, _ in c.empty if b < FRONT)
        out.append(f"chip {c.z}: directory in block {c.directory[0]} at page {c.directory[1]}, list of logs in {c.list[0]} at {c.list[1]}" + (f", first part of the map in {here[0]} at {here[1]}" if here else "") +
                   f"; {len(with_data(c))} blocks with data, {to_spare(look, c)} to spare, empty in the front: {' '.join(map(str, front)) or 'none'}")
        if logs(c): out.append("   logs (piece block page): " + ", ".join(f"{n} {l[1]} {l[2]}" for n, l in logs(c).items()))
    never = sorted({*range(N.BOOT), look.r16(0x2037B8), *look.image_list})
    out.append("never: chip 0 block " + " ".join(map(str, never)) + ", and every block with data that is in no log")
    for word in "dry", "start":
        all = steps(ended(planned[word], TRIES if word == "dry" else NOTED))
        out.append(f"{word}: {len(all)} steps, {sum(s.what == 2 for s in all)} blocks emptied")
        out += [f"   {i + 1:3} {words(s)}" for i, s in enumerate(all)]
    return out


def main(a):
    if len(a) < 2 or a[0] not in ("before", "plan", "dry", "start", "write", "same", "sums", "files"): return __doc__
    read = lambda i: Path(a[i]).read_bytes()
    try:
        if a[0] == "plan":
            planned = plan(read(1))
            if not planned["wrong"]: print("\n".join(numbers(planned)))
            found = planned["wrong"] + before(read(1))
        elif a[0] in ("dry", "start"): found = {"dry": dry, "start": start}[a[0]](plan(read(1)), read(2))
        elif a[0] == "before": found = before(read(1))
        elif a[0] == "files": found = files(read(1), int(a[2]))
        elif a[0] == "sums": found = sums(read(1), read(2), *map(int, a[3:5]))
        else: found = {"write": write, "same": same}[a[0]](read(1), read(2))
    except (IndexError, OSError, ValueError) as e:
        return f"{e}\n\n{__doc__}"
    print("\n".join(["STOP"] + found) if found else "GO ON")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
