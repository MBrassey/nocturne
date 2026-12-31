#!/usr/bin/env python3
"""The part of an installation that could leave a player without a way out: what it starts with, before any system. Nocturne's own
program there is made up, as the maker's is (tools/test_flash.py).

  test_startup.py [--seed N] [--rounds N] [--every N]

The made-up player takes the first copy if the sum of its program is right, else the second. If that is no boot program although its sum
is right, it never starts again. At every write it insists that the other copy is complete, and that its program has started a system on
this very player before. --rounds: so many have random trouble (60), besides those of FOUND. --every: besides all the writing, every Nth
step of this part is cut (12)."""
import argparse
import itertools
import os
import random
import signal
import sys
import tempfile
import traceback

import copies
import mend
import test_flash as t
from test_flash import ALL_COLOURS, ERASED, LOGO, boot_program, bootlogo, flash, image, kept, own_program, put_in, rehearse
from test_kinds import older, snapshot

EARLIER = ALL_COLOURS[:-1] + b"\1"  # stands for the one of an earlier version
SPOILED = ERASED * bootlogo.SECS * 512
# Random players that once ended in a wrong way: {seed: their numbers}. They have the same trouble as then as long as the installer
# does the same steps, so nobody looks at their storage first, and each of these faults has a check of its own besides.
FOUND = {157: (2, 7, 23, 36, 57), 174: (0,), 8: (6, 24, 45, 160, 176, 197, 349), 21: (40, 347), 22: (42,), 23: (163, 226)}
failed = 0


def check(what, ok, more=""):
    global failed
    failed += not ok
    print("PASS" if ok else "FAIL", what, "" if ok else more, flush=True)


class Copy:
    """For test_flash.Player.version_in"""
    programs = {0: boot_program(1000)}

    def __init__(self, d):
        self.d = d

    def area(self, _):
        return self.d

    @staticmethod
    def split(d):
        """The pages of it, as test_flash.Player.areas has them"""
        d = d.ljust(11 * 8192, b"\0")
        return [d[i:i + 8192] for i in range(0, 11 * 8192, 8192)]


def rules():
    """bootlogo.next_step() alone: every state of the two copies, every goal, and every way in which a step can end"""
    def record(version, pic):
        return put_in(Copy.programs[0], version) + pic + bootlogo.BEHIND.ljust(bootlogo.SECS * 512 - bootlogo.PROGRAM - bootlogo.PICTURE, b"\0")
    states = {"spoiled": SPOILED, "the maker's": record(0, LOGO), "with our picture": record(0, bootlogo.picture()), "older": record(1, EARLIER),
              "ours with an older picture": record(2, EARLIER), "ours": record(2, ALL_COLOURS)}
    own_program(2)
    torn = bytearray(record(2, ALL_COLOURS))
    at = PLACES["Nocturne's own program"]
    torn[at:at + 2], torn[at + 4:at + 6] = torn[at + 4:at + 6], torn[at:at + 2]  # nobody but the player sees that
    assert t.fits(bytes(torn)) and bootlogo.works((bytes(torn), []))
    goals = {"install": states["ours"], "alone": states["with our picture"], "restore": states["the maker's"]}
    versions = {}

    def version(d):
        if d not in versions:
            versions[d] = t.Player.version_in(Copy(d), 0)
        return versions[d]

    def comes(copies, seen, want):
        return bootlogo.next_step([(d, []) for d in copies], [want] * 2, seen)

    def undisturbed(copies, seen, want, starts=True):
        """(steps, checks) until all is right. starts: with a program of Nocturne's"""
        steps = checks = 0
        while (step := comes(copies, seen, want)) and steps < 20:
            steps += 1
            if step != bootlogo.RESTART:
                copies, seen = ((step[1], copies[1]), False) if step[0] == 0 else ((copies[0], step[1]), seen)
                continue
            checks += 1
            seen = starts and version(copies[0]) is not None
            if checks == 2 and not seen:
                want = goals["alone"]
        return (steps, checks) if copies == (want, want) else None

    wrong, known, todo, longest = [], set(), [], 0
    for first, second, seen, want in itertools.product(states.values(), [*states.values(), bytes(torn)], (False, True), goals.values()):
        if second == bytes(torn) and (first == SPOILED or not seen):
            continue  # it was written after the player had been seen with what is in the first copy
        if first != SPOILED or second != SPOILED:
            seen = seen and first != SPOILED  # what is in the second copy has run, and what the player was seen with
            todo.append(((first, second), seen, frozenset({0, version(second), version(first) if seen else 0} - {None}), want))
    while todo:
        state = copies, seen, ran, want = todo.pop()
        if state in known:
            continue
        known.add(state)
        now, step, runs = [version(d) for d in copies], comes(copies, seen, want), [
            undisturbed(copies, seen, want, starts) for starts in (True, False)]
        if None in runs:
            wrong.append(("it never ends", now, seen, runs))
            continue
        longest = max(longest, *(n for n, _ in runs))
        if step == bootlogo.RESTART:
            takes = next(v for v in now if v is not None)
            if now[0] == now[1] or not bootlogo.doubtful([(d, []) for d in copies], seen):
                wrong.append(("a check that nobody needs", now, seen))
            todo += [(copies, now[0] is not None, ran | {takes}, want), (copies, False, ran, goals["alone"])]  # it comes back running, or it does not
        elif step:
            which, contents = step
            if now[1 - which] not in ran and now[which] is not None:
                wrong.append((f"copy {which + 1} is written while the other one is not sure", now, seen, ran))
            for d in (contents, SPOILED, contents[:bootlogo.PROGRAM] + ERASED * (len(contents) - bootlogo.PROGRAM)):  # done, or torn off
                todo.append(((d, copies[1]) if which == 0 else (copies[0], d), seen and which == 1, ran, want))
    check(f"the rules for the two copies: {len(known)} states, always a way back, {longest} steps at most", not wrong, wrong[:4])
    calm = [(a, b) for a in states for b in ("the maker's", "with our picture", "older", "ours") for goal in ("restore", "alone") if a != "spoiled"
            and undisturbed((states[a], states[b]), False, goals[goal])[1]]
    calm += [a for a in ("ours", "ours with an older picture") if undisturbed((states[a],) * 2, False, goals["install"])[1]]
    check("  going back, and another picture for the same program: no check in between", not calm, calm[:4])
    own_program(0)


def right(p, main, version=None, logo=None):
    """All is as it should be, and the player starts. logo: the one that it came with"""
    p.start()
    return p.main == main and p.second == main and (p.makers(logo) if logo else p.nocturnes(version)) and not p.never_starts and p.boot_records and \
        not p.noise and p.state in ("nocturne", "normal")


def tried(p, net, first=0, second=0):
    """Nocturne's own program is only being tried: it is in the first copy, and the player starts with it. The second one has the maker's.
    first, second: the colours of their pictures"""
    version, pic = (t.QUIET, bootlogo.picture(first)) if net == "quiet" else (t.OWN, ALL_COLOURS)
    return versions(p) == [version, 0] and p.logos() == [pic, bootlogo.picture(second)] and p.state == "nocturne" and not p.noise and not p.never_starts


def watched(p):
    """Notes in p.story which copy is written, what the display says, and when the player restarts into its own system."""
    p.story, store, start, draw = [], p.store_area, p.start, p.draw

    def noted(block, sec, *a, **k):
        if not sec:
            p.story.append(1 + list(p.areas).index(block))
        store(block, sec, *a, **k)

    def started(mark=False):
        start(mark)
        if p.state in ("nocturne", "normal"):
            p.story.append(p.state)

    def drawn():
        _, x, y, w, h = t.struct.unpack("<I4H", p.peek(t.screen.JOB, 12))
        if h and (x, y, w) == (0, t.screen.TEXT_Y, t.screen.W) and p.peek(t.screen.PIXELS, 2 * w * h) == t.screen.load(p.theme())[-1][:2 * w * h]:
            p.story.append("says so")
        draw()
    p.store_area, p.start, p.draw = noted, started, drawn
    return p


def chosen(p, theme, version=kept.NEWEST):
    """Somebody has chosen these colours on it, and it has settings of that order."""
    values = {"vol": 17, "secs": 300, "look": theme * kept.LEVELS + 5} if version > 7 else {"vol": 17, "secs": 300, "theme": theme, "backlight": 5}
    p.registers.update(zip(kept.REGISTERS, kept.pack(values, version)))


def installations(stage, orig):
    """What is written when, and what the person is told"""
    own_program(1)
    p, home, own, new = stage.scene(orig)
    watched(p)
    chosen(p, 3, 7)
    before = [p.registers[x] for x in kept.REGISTERS]
    kept_program = bootlogo.goal(p.area(min(p.areas)), bootlogo.picture())
    r, lines = rehearse(p, home)
    order = [x for x in p.story if x != "normal"]
    check("installing: the first copy, a restart, the second copy", r is None and order[:4] == ["says so", 1, "nocturne", 2] and right(p, new),
          (r, p.story))
    told = [lines.index(x) for x in ("The player's clock is set.", flash.CHECKING, "It has started.",
                                     "Startup picture, copy 2 of 2: do not unplug the player.")]
    check("  display and computer say so", told == sorted(told) and
          flash.CHECKING == " ".join(("Restarting once", "to check, please", "leave the cable in.")), lines[-12:])
    check("  its settings and the clock were right before that, and are said to be once",
          sum("keeps its settings" in x for x in lines[:told[1]]) == 1 and
          sum("clock is set" in x or "keeps its settings" in x for x in lines) == 2 and p.on_time() and
          [p.registers[x] for x in kept.REGISTERS] == kept.renewed(before), lines[-12:])
    n = p.area_writes
    r, lines = rehearse(p, home)
    check("  the same again: nothing is written, and it does not restart to check", r is None and n == p.area_writes and
          flash.CHECKING not in lines, (r, lines[-6:]))
    own_program(1, EARLIER)
    p.start()
    p.story.clear()
    r, lines = rehearse(p, home)
    check("another picture for the same program: both copies, and no check", r is None and [x for x in p.story if x != "nocturne"] == [1, 2] and
          flash.CHECKING not in lines and right(p, new), (r, p.story))

    own_program(2)
    p.start()
    p.story.clear()
    r, _ = rehearse(p, home)
    check("a newer program of its own: in the same way as the first one", r is None and
          p.story[-5:] == ["says so", 1, "nocturne", 2, "nocturne"] and right(p, new), (r, p.story))
    r, lines = rehearse(p, home, restore=True)
    check("going back: what the player came with byte for byte, without a check", r is None and right(p, own, logo=LOGO) and
          flash.CHECKING not in lines, r)
    saved = list((home / "player").glob("boot-*.bin"))
    check("  the program that starts it was saved before anything of it was written, once and for all these versions", [f.read_bytes() for f in saved] == [kept_program] and
          copies.intact(saved[0]) == kept_program, saved)
    p, home, own, new = stage.scene(orig)
    assert rehearse(p, home)[0] is None
    b = min(p.areas)
    p.areas[b] = Copy.split(bootlogo.goal(bootlogo.makers(p.area(b)), LOGO[:777] + bytes([LOGO[777] ^ 1]) + LOGO[778:]))
    r, _ = rehearse(p, home, restore=True)
    check("  a run was cut there, and one bit of the old picture had not been kept: it is the right one in the end", r is None and right(p, own, logo=LOGO), r)
    p, home, own, new = stage.scene(orig, image.make(orig))
    chosen(p, 6)
    r, _ = rehearse(p, home)
    r2, lines = rehearse(p, stage.computer(), restore=True)
    check("  on a computer that does not know its picture: Nocturne's in the chosen colours, as the maker's program can show it",
          (r, r2) == (None, None) and right(p, own, logo=bootlogo.picture(6)) and any("no copy" in x for x in lines), (r, r2))

    # one of the two copies is not right to begin with
    for which, order in ((0, [1, "nocturne", 2]), (1, [2, 1, "nocturne", 2])):
        p, home, own, new = stage.scene(orig)
        p.areas[list(p.areas)[which]] = [ERASED * 8192] * 11
        watched(p)
        r, _ = rehearse(p, home)
        story = [x for x in p.story if x not in ("normal", "says so")]
        check(f"copy {which + 1} was bad before: {' '.join(map(str, order))}", r is None and story[:len(order)] == order and right(p, new),
              (r, p.story))

    # it does not fit into the maker's program
    usual = bootlogo.patched
    for what, other in (("it finds no place", None), ("it is not known afterwards", lambda d, _: d[:5000] + b"x" + d[5001:]),
                        ("it reaches beyond the sum", lambda d, file: usual(d, file)[:-1] + b"x")):
        def refuses(*_):
            raise bootlogo.Different("no place")
        bootlogo.patched = other or refuses
        p, home, own, new = stage.scene(orig)
        r, lines = rehearse(p, home)
        check(f"a program of its own, but {what}: the maker's alone", r is None and right(p, new, 0) and flash.CHECKING not in lines, r)

    own_program(0)
    p, home, own, new = stage.scene(orig)
    watched(p)
    r, lines = rehearse(p, home)
    check("without a program of its own: the first copy, then the second, no check", r is None and
          [x for x in p.story if x != "normal"][:2] == [1, 2] and flash.CHECKING not in lines and right(p, new, 0), (r, p.story))
    p.start()
    seen = []
    for theme, version, colours in ((5, kept.NEWEST, 5), (5, kept.NEWEST, 5), (4, 6, kept.NEAREST[4]), (kept.NTHEMES, kept.NEWEST, 0),
                                    (8, kept.NEWEST, 8)):
        chosen(p, theme, version)
        n = p.area_writes
        r, _ = rehearse(p, home)
        seen.append(r is None and right(p, new, 0) and p.logos() == [bootlogo.picture(colours)] * 2 and p.area_writes - n)
    check("  the picture follows the chosen colours, and is only written when they have changed", seen == [12, 0, 12, 12, 12], seen)


def versions(p):
    """Of Nocturne's own program in both copies. 0: the maker's alone, None: something else, or its sum is wrong"""
    return [p.version_in(b) for b in p.areas]


def must_wait(p):
    """Nobody knows what is in the first copy, so the player must not restart. That is said, and nobody touches it."""
    return p.state == "loader" and p.holds(*flash.HELD)


PLACES = {"Nocturne's own program": t.ROOM.start + 0x100, "the maker's program": 0x3000}


def not_kept(stage, orig):
    """This place does not keep what is written there, although the sum is right. So the player would start with it, and never again."""
    own_program(1)
    for what, at in PLACES.items():
        p, home, own, new = stage.scene(orig)
        p.changes_places = at
        r, _ = rehearse(watched(p), home)
        story = [x for x in p.story if x != "normal"]
        check(f"words change places in {what}: the copy gets a wrong sum, and the player starts with the other one", str(r).endswith(flash.PICTURE) and
              story == ["says so", 1, 1, 1, 1, "nocturne"] and versions(p) == [None, 0] and p.main == new and not p.never_starts and
              not (home / "player/not-seen").exists(), (r, p.story, versions(p)))
        check("  which takes the picture from the first copy: that has the other one's", p.logos() == [LOGO] * 2)
        p.changes_places = 0
        r, _ = rehearse(p, home)
        check("  the next run puts it right", r is None and right(p, new), r)
        own_program(2)
        store = p.store_area

        def second(block, *a, p=p, at=at, store=store, **k):
            p.changes_places = at if block == max(p.areas) else 0
            store(block, *a, **k)
        p.store_area = second
        p.start()
        r, _ = rehearse(p, home)
        check("  only in the second copy: that one gets a wrong sum", str(r).endswith(flash.PICTURE) and versions(p) == [2, None] and p.state == "nocturne" and
              not t.fits(p.area(max(p.areas))), (r, versions(p)))
        p.store_area = store
        p.changes_places = 0
        r, _ = rehearse(p, home)
        check("  the next run puts that right, too", r is None and right(p, new), r)
        p.changes_places = at
        store(max(p.areas), 0, b"".join(d for _, d in bootlogo.requests(p.area(min(p.areas)))))
        p.changes_places = 0
        assert t.fits(p.area(max(p.areas))) and versions(p) == [2, None]
        p.start()
        r, lines = rehearse(p, home, check=True)
        r2, _ = rehearse(p, home)
        check("  the computer stopped before it saw that in the second copy: the next run repairs it", r is None and "the right one" in " ".join(
              x for x in lines if "Program that starts it" in x) and r2 is None and right(p, new), (r, r2, versions(p)))
        own_program(1)

    p, home, own, new = stage.scene(orig)
    p.changes_places, store, begun = PLACES["the maker's program"], p.store_area, []

    def forgets(block, sec, *a, **k):
        if not sec:
            begun.append(block)
        if len(begun) != 4:
            store(block, sec, *a, **k)
    p.store_area = forgets
    r, _ = rehearse(p, home)
    check("the wrong sum is not kept at the first try: once more", str(r).endswith(flash.PICTURE) and len(begun) == 5 and versions(p) == [None, 0] and
          p.state == "nocturne", (r, begun))

    def afterwards(p, block, what):
        """what() is done after every write to that copy"""
        store = p.store_area
        p.store_area = lambda b, *a, **k: (store(b, *a, **k), b == block and what())
    for copy, name in enumerate(("first", "second")):
        p, home, own, new = stage.scene(orig)
        command, block, written = p.command, sorted(p.areas)[copy], []

        def flagged(cdb, *a, p=p, command=command, block=block, written=written, **k):
            r = command(cdb, *a, **k)
            if cdb[1] == 0x21 and written and p.peek(bootlogo.JOB, 4) == t.struct.pack("<2H", 1, block):
                p.answer = t.struct.pack("<2I", 255, 16).ljust(48, b"\0")
            return r
        p.command = flagged
        afterwards(p, block, lambda written=written: written.append(1))
        r, _ = rehearse(p, home)
        check(f"the storage finds a mistake whenever the new {name} copy is read, but not the computer: it gets a wrong sum, too", str(r).endswith(flash.PICTURE) and
              versions(p) == ([1, None] if copy else [None, 0]) and p.state == "nocturne", (r, versions(p)))

    # not even a wrong sum is kept
    def left(at, before=lambda p, home: None):
        p, home, own, new = stage.scene(orig)
        before(p, home)
        p.changes_places, p.keeps = at, 3
        r, lines = rehearse(watched(p), home)
        return p, home, own, new, r, lines

    def stays(p, r, command="install"):
        """It has not been restarted, and the person knows what to do"""
        return must_wait(p) and "nocturne" not in p.story and str(r).endswith(flash.WAITS.format(command))
    for what, at in PLACES.items():
        p, home, own, new, r, lines = left(at)
        check(f"words change places in {what}, and a wrong sum is not kept either: the player is not restarted, and the person is told what to do",
              stays(p, r) and "does not keep" in r and "written down in this file" in r and versions(p) == [None, 0] and t.fits(p.area(min(p.areas))), (r, p.story))
        n, before = p.area_writes, snapshot(p)
        r, lines = rehearse(p, home, check=True)
        check("  looking at it: it goes on waiting, and that is said", stays(p, r) and "not been finished" in r and n == p.area_writes and before[:3] == snapshot(p)[:3], r)
        r, _ = rehearse(p, home, only_try=True)
        check("  only trying it: the same", stays(p, r) and "not been finished" in r, r)
        r, _ = rehearse(p, home)
        check("  the same command, and it is as bad as before", stays(p, r) and p.area_writes > n, r)
        p.changes_places, p.keeps = 0, None
        p.story.clear()
        r, lines = rehearse(p, home)
        story = list(p.story)
        check("  the next time it is kept: first of all what is in the second copy, then the rest", r is None and right(p, new) and
              story == [1, "says so", 1, "nocturne", 2, "nocturne"] and any("has been waiting" in x for x in lines), (r, story))
    p, home, own, new, r, _ = left(PLACES["the maker's program"])
    p.changes_places, p.keeps, p.deaf = 0, None, True
    start, with_ = p.start, []
    p.start = lambda mark=False: (with_.append(versions(p)), start(mark))
    r, _ = rehearse(p, stage.computer(), person=False)
    check("  at another computer, and USB is stuck: it is reset, but the player is not restarted before all is well", r is None and
          with_[0] == [0, 0] and with_[-1] == [1, 1] and right(p, new), (r, with_))
    p, home, own, new, r, _ = left(PLACES["the maker's program"])
    p.changes_places, p.keeps = 0, None
    command, silent, start, with_ = p.command, [], p.start, []

    def later(cdb, *a, **k):
        if len(silent) < 2:  # to what the computer asks first, and to the first word of what it wants to know then
            silent.append(cdb)
            raise t.usb.NoReply("no answer")
        return command(cdb, *a, **k)
    p.command, p.start = later, lambda mark=False: (with_.append(versions(p)), start(mark))
    r, _ = rehearse(p, home, person=False)
    check("  it does not answer at first: that is no reason to restart it", r is None and len(silent) == 2 and with_[0] == [0, 0] and right(p, new), (r, with_))
    p, home, own, new, r, _ = left(PLACES["the maker's program"])
    p.changes_places, p.keeps = 0, None
    r, _ = rehearse(p, home, restore=True)
    check("  going back instead", r is None and right(p, own, logo=LOGO), r)
    p, home, own, new = stage.scene(orig)
    command, first, other = p.command, min(p.areas), []

    def mistaken(cdb, *a, **k):
        r = command(cdb, *a, **k)
        if cdb[1] == 0x21 and p.area_writes:
            what, block, page = t.struct.unpack("<3H", p.peek(bootlogo.JOB, 6))
            if what == 1 and block != first:
                other.append(block)
            elif what == 1 and page == p.order[0] and other:
                other.clear()
                p.page = p.page[:99] + bytes([p.page[99] ^ 1]) + p.page[100:]
        return r
    p.command, p.changes_places, p.keeps = mistaken, PLACES["the maker's program"], 3
    r, _ = rehearse(watched(p), home)
    check("  a mistake in a single reading makes it look like one that the player does not take: it is not restarted", stays(p, r), (r, p.story))
    p, home, own, new = stage.scene(orig)
    store, first = p.store_area, min(p.areas)
    afterwards(p, first, lambda p=p, first=first: p.unreadable.append(first))
    r, _ = rehearse(watched(p), home)
    check("the new first copy is different at every reading, so nobody knows whether the player would take it: it is not restarted", stays(p, r), (r, p.story))
    p.store_area, p.unreadable = store, []
    r, _ = rehearse(p, home)
    check("  the next run can read it", r is None and right(p, new), r)
    p, home, own, new = stage.scene(orig, image.make(orig))
    assert rehearse(p, home)[0] is None
    p.changes_places, p.keeps = PLACES["the maker's program"], 3
    r, _ = rehearse(watched(p), home, restore=True)
    check("  while going back: the person is told to go on with that", stays(p, r, "restore"), r)

    # nothing arrives there at all
    p, home, own, new = stage.scene(orig)
    p.keeps = 0
    r, _ = rehearse(p, home)
    check("nothing can be written there: the player goes on with what it has", str(r).endswith(flash.PICTURE) and versions(p) == [0, 0] and p.logos() == [LOGO] * 2 and
          p.state == "nocturne" and not (home / "player/not-seen").exists(), r)
    p, home, own, new = stage.scene(orig)
    start = p.start
    p.start = lambda mark=False: (start(mark), setattr(p, "cable", p.state != "nocturne"))
    rehearse(p, home, person="gone")
    p.start, p.cable, p.keeps = start, True, 0
    p.start()
    assert versions(p) == [1, 0]
    own_program(2)
    r, _ = rehearse(p, home)
    check("  also if only the first copy has the program that it is running with", str(r).endswith(flash.PICTURE) and versions(p) == [1, 0] and p.state == "nocturne" and
          not (home / "player/not-seen").exists(), r)
    own_program(1)
    p, home, own, new = stage.scene(orig)
    p.dislikes = 1, "dark"
    rehearse(p, home)
    p.play_held()
    p.keeps = 0
    r, _ = rehearse(watched(p), home)
    check("  not the old program either, while the player does not start with the new one: it is not restarted", stays(p, r) and versions(p) == [1, 0], r)
    p.keeps = None
    r, lines = rehearse(p, home)
    p.play_held()
    r2, lines2 = rehearse(p, home)
    check("  after that it is tried once more, and then it stays as it was", (r, r2) == (None, None) and flash.CHECKING in lines and flash.ALONE in lines2 and
          right(p, new, 0), (r, r2, versions(p)))

    # somebody restarts it all the same
    def reset(stop):
        """The player waits, as the old program is not kept, and does not start with the new one. Then Play is held, now and whenever the
        screen stays dark. stop: where the next run ends"""
        p, home, own, new = stage.scene(orig)
        p.dislikes = 1, "dark"
        rehearse(p, home)
        p.play_held()
        p.keeps = 0
        rehearse(p, home)
        assert must_wait(p)
        p.keeps, p.ops, p.cut, p.how, told = None, 0, stop, "computer", []
        for _ in range(4):
            p.play_held()
            r, lines = rehearse(p, home)
            told += lines
            while r is not None and p.state != "dark" and len(told) < 200:
                r, lines = rehearse(p, home)
                told += lines
            if r is None and lines[-1] != flash.LATER:
                break
        return r is None and right(p, new, 0) and (stop or not any("has been waiting" in x for x in told)), p.ops, r, told[-4:]
    fine, ops, *more = reset(None)
    check("  Play is held although it waits: that is nothing special for the next run", fine, more)
    places = range(1, ops, ops // 50)
    bad = [x for x in t.spread(places, reset) if not x[0]]
    check(f"  that run stops as well, in {len(places)} places: it is finished all the same", not bad, bad[:3])

    # the mark alone says nothing
    def marked(stop=None):
        """It is there from an earlier time, and nothing is drawn over it. stop: where the next run ends"""
        p, home, own, new = stage.scene(orig)
        p.ram[flash.HELD[0] - t.RAM:flash.HELD[0] - t.RAM + len(flash.HELD[1])] = flash.HELD[1]
        p.state, p.guard, p.cut, p.how, p.obeys = "loader", 1, stop, "computer", not stop
        flash.broke_off(home / "player/no-screen", 2)
        ready, step = [], p.step

        def look():
            if isinstance(p.driver, int) and not p.area_writes and not p.holds(*flash.HELD):
                ready.append(p.ops)  # the driver for the first copy is there, and the player need not wait yet
            step()
        p.step = look
        told = []
        for _ in range(1 + bool(stop)):
            r, lines = rehearse(p, home)
            told += lines
        return r is None and right(p, new) and not p.pictures and not any("has been waiting" in x for x in told), ready, r, told[-3:]
    fine, ready, *more = marked()
    check("the mark of an earlier time is there, but not the driver: the player is restarted as usual", fine, more)
    places = sorted({*ready[1::max(1, len(ready) // 12)], *ready[-3:]})
    bad = [x for x in t.spread(places, marked) if not x[0]]
    check(f"  nor does it count when that run stops with the driver there, in {len(places)} places before anything is written", places and not bad, bad[:3])

    # Ctrl-C has to wait there
    for at in (1, 4, 7, 20):
        p, home, own, new = stage.scene(orig)
        store, step = p.store_area, p.step

        def noted(block, sec, *a, p=p, store=store, **k):
            p.begun = getattr(p, "begun", p.ops)
            store(block, sec, *a, **k)

        def stop(p=p, step=step, at=at):
            step()
            if p.ops == getattr(p, "begun", 1e9) + at:
                signal.raise_signal(signal.SIGINT)
        p.store_area, p.step = noted, stop
        r, _ = rehearse(p, home)
        check(f"Ctrl-C while the first copy is written ({at} steps later): it is written to the end", str(r).startswith("Stopped.") and r.endswith(flash.DOUBT) and
              versions(p) == [1, 0] and p.state == "nocturne", (r, versions(p)))
        r, _ = rehearse(p, home)
        check("  and the next run finishes it", r is None and right(p, new), r)
    own_program(0)


def being_tried(stage, orig):
    """Nocturne's own program is not released yet: only a developer puts it on a player, and nothing else touches it there."""
    own_program(1, released=False)
    p, home, own, new = stage.scene(orig)
    r, lines = rehearse(p, home)
    check("a program that is not released: nobody gets it", r is None and right(p, new, 0) and flash.CHECKING not in lines, r)
    for net, version in (("quiet", t.QUIET), ("final", 1)):
        p, home, own, new = stage.scene(orig)
        chosen(p, 4)
        r, lines = rehearse(p, home, net=net)
        check(f"by its name ({net}): into the first copy, and the player is seen starting with it", r is None and p.main == new and flash.CHECKING in lines and tried(p, net, 4, 4),
              (r, versions(p)))
        n = p.area_writes
        r, lines = rehearse(p, home)
        p.play_held()
        r2, _ = rehearse(p, home)
        check("  from then on it stays alone, also if the player waits in USB recovery", (r, r2) == (None, None) and n == p.area_writes and flash.CHECKING not in lines and
              tried(p, net, 4, 4) and not (home / "player/not-seen").exists(), (r, r2, n, p.area_writes))
        chosen(p, 6)
        r, _ = rehearse(p, home)
        check("  other colours: only the picture in the second copy", r is None and p.area_writes == n + 6 and tried(p, net, 4, 6), r)
        p.areas[max(p.areas)] = [ERASED * 8192] * 11
        r, _ = rehearse(p, home)
        check("  the second copy is damaged: it gets the maker's program", r is None and tried(p, net, 4, 6), (r, versions(p)))
        r, _ = rehearse(p, home, restore=True)
        check("  going back takes it out", r is None and right(p, own, logo=LOGO), r)
        assert rehearse(p, home, net=net)[0] is None
        own_program(1)
        r, _ = rehearse(p, home)
        check("  once it is released: into both copies", r is None and right(p, new, 1), (r, versions(p)))
        own_program(1, released=False)
        for had in ("the original system", "Nocturne with its picture in both copies"):
            for how in ("dark", "recovery"):
                p, home, own, new = stage.scene(orig)
                if had != "the original system":
                    assert rehearse(p, home)[0] is None and right(p, new, 0)
                    r, lines = rehearse(watched(p), home, net=net)
                    check(f"  on a player with {had}: it is seen starting there, too", r is None and flash.CHECKING in lines and tried(p, net) and
                          [x for x in p.story if x != "normal"] == ["says so", 1, "nocturne", "nocturne"], (r, versions(p), p.story))
                    assert rehearse(p, home, restore=True)[0] is None and rehearse(p, home)[0] is None and right(p, new, 0)
                p.dislikes = version, how
                r, lines = rehearse(p, home, net=net)
                if how == "dark":
                    check("  a player that does not start with it: the person is told what to do", r is None and lines[-1] == flash.LATER and versions(p) == [version, 0] and
                          (home / "player/not-seen").exists(), (r, lines[-2:], versions(p)))
                    p.play_held()
                    r, lines = rehearse(p, home)
                check(f"  it gets back what it had ({had}, {how})", r is None and flash.ALONE in lines and right(p, new, 0) and not (home / "player/not-seen").exists(),
                      (r, versions(p)))
    p, home, own, new = stage.scene(orig)
    r, _ = rehearse(p, home, net="other")
    check("a name that does not exist", "no startup program called 'other'" in str(r) and not p.ops, r)
    bootlogo.patched = lambda d, _: d
    r, _ = rehearse(p, home, net="quiet")
    check("by its name, but it finds no place: nothing is written there", "finds no place" in str(r) and versions(p) == [0, 0] and not p.area_writes, r)
    own_program(0)


def together(stage, orig):
    """The start takes the picture from the first copy. The maker's program shows the one in all colours as noise, and the quiet one leaves it to
    that. The final one shows no other. test_flash.Player looks at it as well, whenever a copy is written, and at every start."""
    own_program(1, released=False)

    def refused(d, pic):
        try:
            return not bootlogo.goal(d, pic)
        except bootlogo.Different:
            return True
    p = stage.scene(orig)[0]
    maker = p.area(min(p.areas))
    kinds, plain = {"the maker's": maker, **{n: bootlogo.patched(maker, f) for n, f in bootlogo.NETS.items()}}, (LOGO, *map(bootlogo.picture, range(kept.NTHEMES)))
    wrong = [n for n, d in kinds.items() if [refused(d, x) for x in (ALL_COLOURS, EARLIER)] != [n != "final"] * 2 or
             [refused(d, x) for x in plain] != [n == "final"] * len(plain)]
    check("a picture that the program in the same copy cannot show is refused", len(kinds) == 3 and not wrong, wrong)

    def by_hand(name, many, restore=False, pic=None):
        """What becomes of a player whose first copy, or both, has a program and a picture that do not belong together"""
        p, home, own, new = stage.scene(orig, image.make(orig))
        for b in list(p.areas)[:many]:
            d = p.area(b) if name == "the maker's" else bootlogo.patched(p.area(b), bootlogo.NETS[name])
            p.areas[b] = Copy.split(d[:bootlogo.PROGRAM] + (pic or (LOGO if name == "final" else ALL_COLOURS)) + d[bootlogo.PROGRAM + bootlogo.PICTURE:])
        chosen(p, 5)
        p.start()
        assert p.noise
        r, _ = rehearse(p, home, restore=restore)
        p.noise = False
        return r is None and p.main == (own if restore else new) and p, (r, versions(p), [x[:4] for x in p.logos()])
    for name, many in itertools.product(kinds, (1, 2)):
        p, more = by_hand(name, many)
        good = p and (right(p, p.main, 0) if name == "the maker's" else tried(p, name, 5, 5) if many == 1 else
                      p.nocturnes(1) if name == "final" else versions(p) == [t.QUIET] * 2 and p.logos() == [p.plain()] * 2)
        p and p.start()
        check(f"  that is there already ({name}, copies: {many}): the program stays, and gets the right picture", good and not p.noise, more)
        if many == 1:
            p, more = by_hand(name, many, True)
            check("  going back", p and right(p, p.main, logo=LOGO), more)
    p, more = by_hand("final", 2, True, bytes([ALL_COLOURS[0] ^ 1]) + ALL_COLOURS[1:])
    check("  a picture in all colours whose beginning was not kept is never taken for the one that the player came with", p and
          right(p, p.main, logo=bootlogo.picture(5)), more)
    own_program(0)


TOOL = """import sys
from pathlib import Path
copies = [Path(f).read_bytes() for f in sys.argv[1:3]]
with open({log!r}, "a") as f:
    print(len(sys.argv) - 1, Path(sys.argv[-1]).name, *(c[0x100:0x103] == b"NOC" for c in copies), file=f)
print("looking at both copies")
{says}
"""


def cut_twice(stage, orig):
    """Two runs that break off, one after the other: the first one behind the program of the second copy, the next one in the first copy. The
    player starts each time. Once that left no copy with all that belongs to it: from then on every run ended without an error, and the
    first copy stayed broken for good."""
    own_program(1, released=False)
    cuts = []

    def cut(p, copy, pieces):
        """The cable comes off and the power goes after so many of the six pieces of this copy"""
        store, block, left = p.store_area, sorted(p.areas)[copy], [pieces]

        def counted(b, *a, **k):
            store(b, *a, **k)
            left[0] -= b == block
            if not left[0]:
                p.store_area, p.cut, p.how = store, 0, "cable"
                cuts.append(copy)
        p.store_area = counted
    for what, how in ("going back", dict(restore=True)), ("another colour", dict()), ("a program to try", dict(net="quiet")):
        for first, second in itertools.product((3, 4), (1, 2)):  # three pieces: all of the program, and nothing of the picture's end
            p, home, own, new = stage.scene(orig)
            cuts.clear()
            cut(p, 1, first)
            rehearse(p, home)
            starts = [p.state in ("nocturne", "normal") and bootlogo.works((p.area(max(p.areas)), []))]
            if what == "another colour":
                chosen(p, 3)
            cut(p, 0, second)
            rehearse(p, home, **how)
            starts.append(p.state in ("nocturne", "normal"))
            p.cut = None
            r, lines = rehearse(p, home)
            check(f"cut in the second copy after piece {first}, then ({what}) in the first one after piece {second}: the next run puts both right",
                  cuts == [1, 0] and all(starts) and r is None and right(p, new, 0),
                  (cuts, starts, r, versions(p), [x for x in lines if "startup picture" in x]))
    own_program(0)


def second_taken(stage, orig):
    """The first copy is right whenever the computer reads it, and wrong whenever the player starts, as a weak page can be. Then the player
    takes the second one and runs, but nobody has seen it starting with Nocturne's own program: that must not get into the second copy, too."""
    own_program(1)
    p, home, own, new = stage.scene(orig)
    start, first = p.start, min(p.areas)

    def weak(*a, **k):
        is_there = p.areas[first]
        if p.version_in(first) != 0:
            p.areas[first] = [b"\xff" * 8192] * 11
        start(*a, **k)
        p.areas[first] = is_there
    p.start = weak
    r, lines = rehearse(p, home)
    check("the player starts with the second copy, as the first one is read wrong then: it gets the maker's program back", r is None and
          flash.ALONE in lines and right(p, new, 0) and p.state == "nocturne", (r, versions(p), p.ran, [x for x in lines if "start" in x][-4:]))
    own_program(0)


def preflight(stage, orig):
    """A program of a developer says whether the player starts with what is there: NOCTURNE_PREFLIGHT"""
    own_program(1)
    tool, log = stage.folder / "preflight.py", stage.folder / "preflight.txt"
    os.environ["NOCTURNE_PREFLIGHT"] = str(tool)

    def run(says):
        log.write_text("")
        tool.write_text(TOOL.format(log=str(log), says=says))
        p, home, own, new = stage.scene(orig)
        r, lines = rehearse(watched(p), home)
        return p, home, new, r, lines, log.read_text().splitlines()
    p, home, new, r, lines, asked = run("print('YES: they start')")
    check("a program that looks at both copies before each restart after they were written, and once before", r is None and right(p, new) and
          asked == ["3 net.bin False False", "3 net.bin True False", "3 net.bin True False", "3 net.bin True True"] and any("YES" in x for x in lines), (r, asked))
    p, home, new, r, lines, asked = run("import struct\nd = copies[0][:0xB800]\nright = (sum(struct.unpack('<23551H', d[2:])) + 0x1234) & 0xFFFF == struct.unpack_from('<H', d)[0]\n"
                                        "print('NO: not with that' if d[0x100:0x103] == b'NOC' and right else 'YES')")
    check("  it says no to the new program: that gets a wrong sum, and the player starts with the second copy", str(r).endswith(flash.PICTURE) and versions(p) == [None, 0] and
          p.state == "nocturne" and [x for x in p.story if x != "normal"] == ["says so", 1, 1, "nocturne"], (r, p.story, asked))
    p, home, new, r, lines, asked = run("print('NO')")
    check("  it says no to everything: the player is not restarted", str(r).endswith(flash.WAITS.format("install")) and p.state == "loader" and "nocturne" not in p.story, r)
    log.write_text("")
    tool.write_text(TOOL.format(log=str(log), says="print('YES')"))
    r, _ = rehearse(p, home, restore=True)
    own_program(1, released=False)
    r2, _ = rehearse(p, home)
    asked = {x[:2] for x in log.read_text().splitlines()}
    check("  going back, and a program that is not released: only the two copies", (r, r2) == (None, None) and asked == {"2 "}, (r, r2, asked))
    own_program(1)
    p, home, new, r, lines, asked = run("nonsense")
    check("  it does not work: nothing is written there", "does not work" in str(r) and "nonsense" in r and versions(p) == [0, 0] and not p.area_writes and p.state == "nocturne", r)
    del os.environ["NOCTURNE_PREFLIGHT"]
    own_program(0)


def not_back(stage, orig):
    """The player is not there again after the restart, or does not start"""
    own_program(1)

    def unplug(p, home, person="gone"):
        """The cable is pulled out at that restart. The player goes on. person: gone, or puts it in again when asked to"""
        start = p.start

        def started(mark=False):
            start(mark)
            p.cable = p.state != "nocturne"
            p.start = start
        p.start = started if p.state == "nocturne" else lambda mark=False: (start(mark), setattr(p, "cable", p.state != "nocturne"))
        r, lines = rehearse(p, home, person=person)
        p.cable, p.start = True, start
        return r, lines

    def new_and_old(p):
        return [p.version_in(b) for b in p.areas] == [1, 0] and p.logos() == [ALL_COLOURS, LOGO] and p.state == "nocturne" and not p.noise
    p, home, own, new = stage.scene(orig)
    r, lines = unplug(p, home)
    check("the cable is pulled out at the restart: no fault, the player works", r is None and lines[-1] == flash.LATER and new_and_old(p) and
          p.main == new and not list((home / "player").glob("job*")), (r, lines[-2:]))
    before = snapshot(p)
    r, lines = rehearse(p, home, check=True)
    check("  looking at it finds nothing wrong", r is None and lines[-1].endswith("already.") and before[:3] == snapshot(p)[:3], (r, lines[-3:]))
    p.start()
    watched(p)
    r, lines = rehearse(p, home)
    check("  the next run writes the second copy, and needs no other check", r is None and 2 in p.story and 1 not in p.story and
          flash.CHECKING not in lines and right(p, new), (r, p.story))
    p, home, own, new = stage.scene(orig)
    r, lines = unplug(p, home, True)
    check("  it is put in again: the installation goes on", r is None and flash.UNSEEN in lines and flash.LATER not in lines and
          right(p, new), (r, lines[-6:]))
    p, home, own, new = stage.scene(orig)
    start = p.start

    def slowly(mark=False):
        start(mark)
        if p.state == "nocturne":
            p.back = p.now + 75
    p.start = slowly
    r, lines = rehearse(p, home)
    check("it needs more than a minute to start: the computer waits", r is None and flash.LATER not in lines and right(p, new), (r, lines[-6:]))
    p, home, own, new = stage.scene(orig)
    unplug(p, home)
    p.play_held()
    r, lines = rehearse(p, stage.computer())
    check("the cable came out there, and now it waits at another computer in USB recovery: it is checked there", r is None and
          flash.CHECKING in lines and right(p, new), (r, lines[-4:]))
    p, home, own, new = stage.scene(orig)
    unplug(p, home)
    p.play_held()
    p.unreadable, other, n = [max(p.areas)], stage.computer(), p.area_writes
    r, lines = rehearse(p, other)
    check("  the second copy, which may be all that still starts it, cannot be read there: nothing is written", "could not be read" in str(r) and
          r.endswith(flash.DOUBT) and p.area_writes == n and (other / "player/not-seen").exists(), r)
    p.unreadable = []
    p.start()
    r, lines = rehearse(p, other)
    check("  the player is running: the next run writes the second copy", r is None and flash.CHECKING not in lines and right(p, new), (r, lines[-4:]))
    p, home, own, new = stage.scene(orig)
    unplug(p, home)
    r, lines = rehearse(p, home, restore=True)
    check("  going back instead", r is None and right(p, own, logo=LOGO), r)

    # another player is connected at that moment
    for which, alike in itertools.product(("new", "finished"), (False, True)):
        p, home, own, new = stage.scene(orig)
        q = stage.scene(orig, image.make(orig) if which == "finished" else None)[0]
        if alike:  # only what the factory has noted there tells the two apart
            q.areas, q.programs, q.order = *(dict(zip(p.areas, x.values())) for x in (q.areas, q.programs)), p.order
        q.first_write, start = None, p.start
        if which == "finished":
            assert rehearse(q, stage.computer())[0] is None
            q.start()
        before = snapshot(q)

        def started(mark=False):
            start(mark)
            if p.state == "nocturne":
                p.__class__, p.__dict__ = q.__class__, q.__dict__
                p.back = p.now = 0
        p.start = started
        r, _ = rehearse(p, home)
        p.start()
        check(f"another player is there after the restart ({which}{', very much alike' * alike}): it is not touched",
              "not the player that was read before" in str(r) and before[:3] == snapshot(p)[:3], r)

    for how in ("dark", "recovery"):
        p, home, own, new = stage.scene(orig)
        p.dislikes = 1, how
        r, lines = rehearse(p, home)
        runs = [lines]
        if how == "dark":
            check("a player that does not start with it: the person is told what to do", r is None and lines[-1] == flash.LATER and
                  [p.version_in(b) for b in p.areas] == [1, 0], (r, lines[-2:]))
            p.play_held()
            before, p.unreadable = snapshot(p), list(p.areas)
            r, _ = rehearse(p, home)
            check("  this place cannot be read then: nothing is written, and the person is told the same", "could not be read" in str(r) and
                  str(r).endswith(flash.DOUBT) and before[:3] == snapshot(p)[:3], r)
            p.play_held()
            p.unreadable = []
            r, lines = rehearse(p, home)
            runs.append(lines)
        said, checks = (sum(x == what for x in sum(runs, [])) for what in (flash.ALONE, flash.CHECKING))
        check(f"  it gets back what it had ({how})", r is None and said == 1 and checks == (1 if how == "dark" else 2) and right(p, new, 0) and
              not (home / "player/not-seen").exists(), (r, said, checks, runs[-1][-6:]))
        p.dislikes = 0, ""
        own_program(2)
        r, _ = rehearse(p, home)
        check("  a later version of it works", r is None and right(p, new), r)
        own_program(1)
    p, home, own, new = stage.scene(orig)
    p.dislikes = 1, "dark"
    rehearse(p, home)
    p.play_held()
    p.unreadable = [min(p.areas)]
    r, lines = rehearse(p, home)
    check("only the first copy cannot be read then: it is replaced before any restart, as it may be the one that does not start",
          r is None and flash.ALONE in lines and right(p, new, 0), (r, lines[-3:]))
    p, home, own, new = stage.scene(orig)
    p.dislikes = 1, "dark"
    rehearse(p, home)
    p.play_held()
    p.areas[max(p.areas)] = [ERASED * 8192] * 11
    r, lines = rehearse(watched(p), home, person=False)
    check("  the second copy has been damaged since then: that comes first, and still nobody has to do anything", r is None and flash.ALONE in lines and
          p.story[:3] == [2, 1, "nocturne"] and right(p, new, 0), (r, p.story))
    p, home, own, new = stage.scene(orig)
    p.dislikes = 1, "dark"
    rehearse(p, home)
    p.play_held()
    p.unreadable = [max(p.areas)]
    r, lines = rehearse(watched(p), home, person=False)
    check("  the second copy only cannot be read: it is left alone until the first one is right", r is None and flash.ALONE in lines and
          p.story == [1, 2, "nocturne"] and right(p, new, 0), (r, p.story))
    p, home, own, new = stage.scene(orig)
    p.dislikes = 1, "dark"
    rehearse(p, home)
    p.play_held()
    p.storage.fill(0, 2, 510)
    r, lines = rehearse(watched(p), home, person=False)
    check("  its storage needs a repair: first it gets back what it can start with, and then it is refused", flash.ALONE in lines and
          str(r).startswith(mend.DANGER) and str(r).endswith(flash.REPAIR) and p.story == [1, "nocturne"] and versions(p) == [0, 0] and p.main == new and
          not (home / "player/not-seen").exists(), (r, p.story, versions(p)))
    p, home, own, new = stage.scene(orig)
    rehearse(p, home)
    p.start()
    own_program(2)
    p.dislikes = 2, "dark"
    r, _ = rehearse(p, home)
    p.play_held()
    before = versions(p)
    p.unreadable, p.logo_fails = [max(p.areas)], 1
    r, _ = rehearse(watched(p), home, person=False)
    check("  and the first one is not kept: nobody knows what the player would start with, so it waits", before == [2, 1] and must_wait(p) and
          "nocturne" not in p.story and str(r).endswith(flash.WAITS.format("install")), (r, before, p.story))
    p.unreadable, p.logo_fails = [], 0
    r, lines = rehearse(p, home, person=False)
    again = r is None and lines[-1] == flash.LATER and versions(p) == [2, 1]
    p.play_held()
    r, lines = rehearse(p, home, person=False)
    check("  the next run puts it right and tries the new program once more, and the one after that takes it out", again and r is None and
          flash.ALONE in lines and right(p, new, 0), (again, r, versions(p), lines[-8:]))
    own_program(1)
    p, home, own, new = stage.scene(orig)
    p.dislikes = 1, "dark"
    rehearse(p, home)
    p.play_held()
    p.unreadable = list(p.areas)
    p.areas[min(p.areas)][10] = ERASED * 8192  # behind the picture
    r, _ = rehearse(p, home)
    check("  neither copy can be read as a whole then: the person is told what to do", "could not be read" in str(r) and r.endswith((flash.RESCUE, flash.DOUBT)) and
          not p.never_starts, r)
    p, home, own, new = stage.scene(orig)
    p.dislikes = 1, "dark"
    rehearse(p, home)
    p.play_held()
    flash.broke_off(home / "player/no-screen", 1)
    p.logo_fails = 1
    r, _ = rehearse(p, home)
    check("the old program is not kept correctly: the player starts with the second copy. After another run that broke off nothing is drawn any more",
          str(r).endswith(flash.PICTURE) and p.state == "nocturne" and versions(p) == [None, 0] and not (home / "player/not-seen").exists(), r)
    p.play_held()
    p.logo_fails, p.dislikes = 0, (0, "")
    r, _ = rehearse(p, home)
    check("  the next run puts it right", r is None and right(p, new), r)
    own_program(0)


def begun(stage, orig, start):
    """(player, computer, what is to be on it, whether it is to go back). Its system is there already, only what it starts with is missing,
    but for "complete": there everything is still to be done. "tried": it is complete, and gets a program that is not released."""
    own_program(1 if start in ("newer", "complete") else 2, EARLIER if start == "picture" else ALL_COLOURS, start != "tried")
    p, home, own, new = stage.scene(orig, image.make(orig) if start == "new" else None)
    if start != "new":
        assert rehearse(p, home)[0] is None
        p.start()
    own_program(2, released=start != "tried")
    if start == "restore":
        p.main[:] = p.second[:] = own
    elif start == "complete":
        p.main[:] = p.second[:] = flash.personal(older(orig), own)
    p.start()
    p.ops, p.back = 0, 0
    return p, home, own if start == "restore" else new, start == "restore"


class Run:
    """One run of the command, and what is odd about it. unsure: the computer has noted that it does not know whether the player starts"""
    def __init__(self, p, home, back, net=None):
        note, waiting, self.net = home / "player/not-seen", p.state != "nocturne" or not p.shows, net
        before, had = note.exists(), p.version_in(min(p.areas))
        self.said, lines = rehearse(p, home, back, net=net)
        last = max((i for i, x in enumerate(lines) if x == flash.CHECKING), default=0)  # there may be an earlier one, with an older program
        self.unsure, seen, self.alone = note.exists(), flash.SEEN in lines[last:], flash.ALONE in lines
        self.differs = "Its startup picture stays: the program that starts it is a different one." in lines
        self.away = self.said is None and lines[-1] == flash.LATER
        self.odd = []
        if self.unsure and seen:
            self.odd.append("it was seen, and still counts as not seen")
        if self.alone and not (before and waiting) and (seen or lines.count(flash.CHECKING) < 2):
            self.odd.append("it has to do without Nocturne's program, and nobody has tried twice")
        takes = p.version_in(min(p.areas))
        if self.unsure and not waiting and had and had == takes and any(x.startswith("Step 1") for x in lines):
            self.odd.append("it was running at first, and still counts as not seen")
        if not self.unsure and (self.away or takes and takes not in p.ran):
            self.odd.append("it may not start, and nobody knows")
        waits, broke_off = (x.format("restore" if back else "install") for x in (flash.WAITS, flash.BROKE_OFF))
        words = (flash.DOUBT, flash.PICTURE, flash.RESCUE, flash.ONE_LEFT, flash.UNFINISHED, flash.UNCHANGED, flash.UNFIT, flash.AGAIN, waits,
                 broke_off, "run the same command again.")
        if self.said not in (None, "computer stopped"):
            told, there = next((x for x in words if self.said.endswith(x)), None), p.now >= p.back  # else the cable is out: nobody can see that it waits
            assert told, f"nobody knows this end: {self.said}"
            if told == flash.DOUBT and not self.unsure or told == flash.PICTURE and self.unsure or \
                    (told == waits) != (must_wait(p) and there) or must_wait(p) and not there and told != broke_off:
                self.odd.append(f"the person is told the wrong thing: {told}")

    def finished(self, p, main, back):
        if self.net and not self.alone:
            p.start()
            return self.said is None and not self.away and p.main == p.second == main and tried(p, self.net)
        if back and self.differs:  # words have changed places in its second copy, and the computer stopped before it saw that. As the first one
            # has what the player came with, that looks like a player that nobody knows. It works, and nothing is written there any more, also if
            # some of the first one's picture was lost before
            p.start()
            pic = p.logos()[0]
            return self.said is None and p.main == p.second == main and (pic == LOGO or bootlogo.damaged(pic, LOGO)) and versions(p) == [0, None] and \
                p.state == "normal"
        return self.said is None and not self.away and (right(p, main, logo=LOGO) if back else right(p, main, 0 if self.alone else None))


def calm(stage, orig):
    """What this part is without any trouble: {start: (the steps at which something is written, how many there are)}"""
    found = {}
    for start in ("new", "newer", "picture", "restore", "tried"):
        p, home, main, back = begun(stage, orig, start)
        writes, command, net = [], p.command, "quiet" if start == "tried" else None

        def noted(cdb, out=None, size=0, writes=writes, command=command, p=p):
            if cdb[1] == 0x10 and out:
                writes.append(p.ops + 1)
            return command(cdb, out, size)
        p.command = noted
        run = Run(p, home, back, net)
        assert run.finished(p, main, back) and not run.odd and len(writes) >= (6 if net else 12), (start, run.said, run.odd)
        found[start] = writes, p.ops
    return found


def interrupted(stage, orig, steps, seed, every):
    """Trouble at every step of this part. steps: calm()"""
    rng, cases = stage.rng, []
    for start, (writes, length) in steps.items():
        cases += [(start, how, k, 0) for how in ("cable", "computer") for k in writes * 3 + list(range(1 + seed % every, length + 1, every))]
        # from the first write of the first copy on, and longer than it takes to know what is in there
        cases += [(start, "computer", k, place) for place in PLACES.values() for k in range(writes[0] - 1, writes[0] + 1200, every + 1)]

    def cut_at(case):
        i, (start, how, k, place) = case
        rng.seed(f"startup {seed} {case}")
        p, home, main, back = begun(stage, orig, start)
        p.cut, p.how, p.obeys, p.changes_places, net = k, how, rng.random() < .8, place, "quiet" if start == "tried" else None
        if how == "cable" and rng.random() < .5:
            p.how = "waits"
        runs = [Run(p, home, back, net)]
        p.cut = None  # now and then a run is shorter than the one before, and is not cut
        if place:  # the next run has the same trouble there
            runs.append(Run(p, home, back, net))
            p.changes_places = 0
        if not must_wait(p):
            p.start()
        works = not p.never_starts and p.state in ("nocturne", "normal") and not p.noise and p.main == main or must_wait(p)
        if rng.random() < .3 and p.state == "nocturne":
            p.play_held()
        if net and rng.random() < .5:  # the usual command in between. It leaves alone what is there
            runs.append(Run(p, home, back))
            works &= runs[-1].said is None and (tried(p, net) or right(p, main, 0))
        runs.append(Run(p, home, back, net))
        odd = sum((run.odd for run in runs), [])
        return None if works and not odd and runs[-1].finished(p, main, back) else (case, [run.said for run in runs], works, odd, versions(p), p.never_starts)
    bad = list(filter(None, t.spread(enumerate(cases), cut_at)))
    check(f"cut in {len(cases)} places, for the first time, with a newer program, with another picture, going back, and with a program that is being "
          "tried, some where words change places: it starts at any time, and the next run finishes it", not bad, bad[:4])
    own_program(0)


def at_random(stage, orig, steps, seed, players):
    """Several runs with random trouble, one after the other. steps: calm(). players: their numbers"""
    rng, length = stage.rng, max(n for _, n in steps.values())

    def unlucky(i):
        rng.seed(f"startup at random {seed} {i}")
        start = rng.choice(("new", "newer", "picture", "restore", "complete", "tried"))
        p, home, main, back = begun(stage, orig, start)
        net, version = ("quiet", t.QUIET) if start == "tried" else (None, 2)
        if start in ("new", "newer", "complete", "tried"):  # the others have been running with it
            p.dislikes = rng.choice(((0, ""), (0, ""), (version, "dark"), (version, "recovery")))
        n, was, odd = 0, p.dislikes, []
        for n in range(1, 16):
            faulty = n < 12
            p.bad_reads, p.bad_writes, p.logo_fails = (rng.choice(x) if faulty else 0 for x in ((0, .01, .1), (0, .05, .25), (0, .05, .3)))
            p.changes_places, p.keeps = (rng.choice(x) if faulty else x[0] for x in ((0, 0, 0, *PLACES.values()), (None, None, None, None, 0, 1, 2, 3, 4)))
            p.cut = p.ops + rng.randrange(length + 200) if faulty and rng.random() < .7 else None
            p.how, p.obeys, p.loses = rng.choice(("cable", "computer")), rng.random() < .8, rng.randrange(2) if faulty else 0
            if p.changes_places or n > 1 and must_wait(p):  # with the cable off as well nobody could help
                p.how = "computer"
            second = max(p.areas)
            if p.version_in(second) is None and t.fits(p.area(second)):
                p.bad_reads = 0  # words have changed places there, and nobody saw it. A first copy that cannot be read as well would be too much
            run = Run(p, home, back, net)
            odd += run.odd
            if p.never_starts or not p.boot_records or p.noise or run.said is None and not run.away:
                break
            if p.state == "dark":
                p.play_held()
            elif p.state != "recovery" and not must_wait(p):
                p.start()
        p.dislikes = 0, ""
        return n if run.finished(p, main, back) and not odd else (
            i, n, was, run.said, odd, [p.version_in(b) for b in p.areas], p.never_starts, p.noise)
    def whole(i):
        try:
            return unlucky(i)
        except AssertionError as e:  # the player did not put up with something
            return i, str(e), traceback.format_exc().splitlines()[-24:]
    got = t.spread(players, whole)
    bad = [x for x in got if not isinstance(x, int)]
    runs = sum(x for x in got if isinstance(x, int))
    check(f"random interruptions and failures, some players do not start with it (seed {seed}: {len(got)} players, {runs} runs)", not bad, bad[:4])
    own_program(0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--rounds", type=int, default=60)
    ap.add_argument("--every", type=int, default=12)
    a = ap.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("stopped"))  # so that the folder is removed
    signal.signal(signal.SIGINT, signal.default_int_handler)  # a shell turns it off for what it starts in the background
    rules()
    with tempfile.TemporaryDirectory() as tmp:
        rng = random.Random(a.seed)
        stage, orig, flash.RUNS = t.Stage(tmp, rng), t.made_up(rng), 1
        t.use(t.made_up_kit(rng, orig))
        installations(stage, orig)
        not_kept(stage, orig)
        being_tried(stage, orig)
        together(stage, orig)
        cut_twice(stage, orig)
        second_taken(stage, orig)
        preflight(stage, orig)
        not_back(stage, orig)
        steps = calm(stage, orig)
        interrupted(stage, orig, steps, a.seed, a.every)
        at_random(stage, orig, steps, a.seed, range(a.rounds))
        mend.check, t.Storage.change = lambda kit, session: session, lambda self, now: None  # they were found before the tables had a say
        for seed, players in FOUND.items():
            rng = random.Random(seed)
            stage, orig = t.Stage(tmp, rng), t.made_up(rng)
            t.use(t.made_up_kit(rng, orig))
            at_random(stage, orig, calm(stage, orig), seed, players)
    print(f"{failed} failed")
    sys.exit(failed > 0)


if __name__ == "__main__":
    main()
