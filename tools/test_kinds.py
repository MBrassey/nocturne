#!/usr/bin/env python3
"""Whatever is on a player, installing ends with exactly the same system on it. Made-up players (tools/test_flash.py) of every
kind are looked at, which must not change anything, get Nocturne, are compared byte for byte, and go back to what they came with.

  test_kinds.py [--seed N] [--every N] [--rounds N] [--parts FOLDER] [--versions FOLDER] [--own N]

--every: players with another version of the original system are interrupted at every Nth step (151). --rounds: so many have random
trouble (12). --parts: the real firmware as well (the folder made by 'nocturne install'). --versions: a folder with releases of
Nocturne, which are then the older ones. --own 1: with a program of Nocturne's own in the boot program, 0: without."""
import argparse
import hashlib
import importlib.util
import os
import random
import signal
import sys
import tempfile
from pathlib import Path

import test_flash as t
from test_flash import (ERASED, LOGO, LOGO2, OURS, another, boot_program, bootlogo, clock, copies, flash, from_before, image, kept, nocturne, parts, rehearse,
                        with_files)

LANGUAGES = "de_DE.UTF-8", "pt_BR.UTF-8", "ru_RU.UTF-8", "ja_JP.UTF-8", "ar_EG.UTF-8"  # of the computers that install
WRONG_TIME = {clock.CONTROL: clock.RUNS | clock.SOURCES, clock.TIME: 3 << 16 | 7 << 8 | 9, clock.DATE: 18 << 16 | 1 << 8 | 1}  # it goes, but not right
failed = 0


def check(what, ok, more=""):
    global failed
    failed += not ok
    print("PASS" if ok else "FAIL", what, "" if ok else more, flush=True)


def digits(b):
    return hashlib.sha256(b).hexdigest()


def computer_speaks(language):
    for name in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
        os.environ[name] = language


def settings(rng, version):
    """Registers with settings as that version of their order keeps them, everything at random"""
    return dict(zip(kept.REGISTERS, kept.pack({name: rng.randrange(1 << bits) for name, bits in kept.fields(version)}, version)))


def released(folder, orig):
    """The image that this released version makes."""
    spec = importlib.util.spec_from_file_location("old_image", folder / "tools/image.py")
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    old.KER_INIT, old.sum32 = image.KER_INIT, image.sum32
    return old.make(orig)


def refused(orig, tmp, size, word):
    """Is no image made with a file of this size, and is the reason said?"""
    odd = Path(tmp, "odd.bin")
    odd.write_bytes(bytes(size))
    try:
        with_files(orig, (*image.ADD, ("NOCODD  APP", str(odd), 0x2A00)))
    except image.Bad as e:
        return word in str(e)


def older(orig, *more, number="0.8.0"):
    """The image of a Nocturne with that number, as it was then, with a file less and with other contents"""
    img = from_before(with_files(orig, image.ADD[:-1], *more))
    files, ours, now = image.parse(img), [name for name, *_ in image.ADD], image.version(img).encode() + b"\0"
    for f in files:
        if now in f[2] and f[0] in ours:
            f[2] = f[2].replace(now, number.encode().ljust(len(now), b"\0"))
        elif f[0] in ours:
            f[2] = f[2].translate(bytes(range(255, -1, -1)))
    return image.build(img[:512], files)


def break_off(p, home, request, restore=False, how="cable"):
    """Leaves the player unfinished: trouble at that request to write the system. The first one holds the list of files. how: cable (then somebody has
    restarted it), waits (the cable, too, but the player goes on waiting with what runs there) or computer"""
    p.at_write, p.how, p.first_write, before = request, how, None, bytes(p.main)
    r, _ = rehearse(p, home, restore)
    assert r == "computer stopped" if how == "computer" else flash.UNFINISHED in r, r
    if how == "cable":
        p.start()
    if p.main == before:  # nothing had arrived: it is as before, and the note about it is of no use, nor does it do harm
        for f in (home / "player").glob("job*"):
            f.unlink()


def snapshot(p):
    return bytes(p.main), bytes(p.second), {b: list(d) for b, d in p.areas.items()}, dict(p.registers), p.boot_records, p.finished, p.area_writes, p.storage.state()


def kept_by(home):
    """What this computer knows about players. Without the reports about a driver that never came to its end: those are for whoever can help"""
    return {f.name: f.read_bytes() for f in (home / "player").glob("*") if not f.name.startswith("hung-")}


def in_order(state):
    """That snapshot of a player as it is after its own start: that puts its storage in order"""
    return *state[:-1], (*state[-1][:-1], False)


INSTALL_IT = f"To install it, type:  {flash.NOCTURNE} install"  # the last line of 'nocturne check', whenever there is something to install


def looked_at(p, home):
    """(what 'nocturne check' ended with, its last sentence about the player, whether the player and the computer were as before afterwards)"""
    before, mode = (in_order(snapshot(p)), kept_by(home)), p.system() if p.state == "loader" else p.state
    r, lines = rehearse(p, home, check=True)
    p.plugged()
    p.back = 0
    return r, lines[-1 - (lines[-1] == INSTALL_IT)], before == (snapshot(p), kept_by(home)) and p.state == mode


def same_on_all(files):
    """The files of a system without the two that tell what a player came with and make it as large as it has to be, and the unused
    dictionary only as far as it is there on every player"""
    return [(name, body[:512] if name in image.DONORS else body) for name, _, body in files
            if name != image.FILLER and not image.MARK.fullmatch(name)]


def differences(p, home, came, registers, reference):
    """What is not as on every other player, after installing"""
    wrong, main = [], bytes(p.main)
    p.start()
    if p.state != "nocturne" or p.second != p.main or not p.boot_records or p.never_starts:
        wrong.append("it does not start Nocturne")
    if image.common(main) != image.common(reference) or (main[512:] != reference[512:] if not came else
                                                         same_on_all(image.parse(main)) != same_on_all(image.parse(reference))):
        wrong.append("the system")
    if image.came_with(main) != (came and came[:8]):
        wrong.append("the note about what it came with")
    if not p.nocturnes():
        wrong.append("what it starts with")
    if not p.on_time():
        wrong.append("the clock")
    now, before = ([r.get(at, 0) for at in kept.REGISTERS] for r in (p.registers, registers))
    if now != (kept.renewed(before) or before):
        wrong.append("the settings")
    if list((home / "player").glob("job*")) or (home / "player/no-screen").exists():
        wrong.append("something is left on the computer")
    return wrong


def kinds(stage, orig, others, folders, requests):
    """{what a player is: a function that makes one: (the player, a computer, the system it came with, the one it should get, whether
    it can go back on that computer to the pictures it has)}"""
    scene, reference = stage.scene, image.make(orig)

    def broken_off(request, came=None, restore=False, elsewhere=False, how="cable"):
        p, home, own, new = scene(orig, came=came)
        if restore:
            assert rehearse(p, home)[0] is None
            p.start()
        break_off(p, home, request, restore, how)
        return p, stage.computer() if elsewhere else home, own, new

    def pictures(*logos, came=None, start=None, half=None):
        p, *rest = scene(orig, start, came)
        p.hang_logo(*logos)
        if half is not None:
            b = list(p.areas)[half]
            p.areas[b] = p.areas[b][:7] + [ERASED * 8192] * 4
        return p, *rest

    def one_copy():
        p, *rest = scene(orig)
        p.main[:16384] = ERASED * 16384
        p.start()
        return p, *rest

    versions = {"": None, **others}
    return {
        **{f"new{name}": lambda came=came: scene(orig, came=came) for name, came in versions.items()},
        "an older Nocturne with fewer files": lambda: scene(orig, older(orig)),
        "a newer Nocturne with more files": lambda: scene(orig, with_files(orig, (*image.ADD, ("NOCEXTRABIN", *image.ADD[1][1:])))),
        "the same Nocturne": lambda: scene(orig, reference),
        **{f"Nocturne {(f / 'VERSION').read_text().strip()}": lambda f=f: scene(orig, released(f, orig)) for f in folders},
        **{f"broken off at request {n} by the {how}{name}": lambda n=n, came=came, how=how: broken_off(n, came, how=how)
           for name, came in versions.items() for n in requests for how in ("cable", "computer", "waits")},
        **{f"going back broken off at request {n}{name}": lambda n=n, came=came: broken_off(n, came, True)
           for name, came in versions.items() for n in requests},
        "broken off, and brought to another computer": lambda: broken_off(2, elsewhere=True),
        "broken off, and it waits at another computer": lambda: broken_off(2, elsewhere=True, how="waits"),
        "only the second copy of the system is right": one_copy,
        "another startup picture": lambda: pictures(LOGO2),
        **{f"another startup picture{name}": lambda came=came: pictures(LOGO2, came=came) for name, came in others.items()},
        "two different startup pictures": lambda: pictures(LOGO, LOGO2),
        "first startup picture half written": lambda: pictures(OURS, LOGO, start=reference, half=0),
        "second startup picture half written": lambda: pictures(LOGO, OURS, half=1),
    }


def older_than_0_9(name):
    """The computer does not see those while they run."""
    return name.startswith("Nocturne 0.") and int(name.split(".")[1]) < 9


def everything(stage, orig, others, folders, title, requests=(1, 2, 9), registers=("none", "settings", "junk"), jobs=99):
    """All kinds, each with a clock that was never set and no settings, with settings of any version and a wrong time, and with
    nonsense in the place of both: looked at, installed by computers with all kinds of languages, compared, and brought back"""
    rng, reference, made = stage.rng, image.make(orig), kinds(stage, orig, others, folders, requests)

    def one(case):
        try:
            return through(case)
        finally:
            stage.clear()
            computer_speaks("C")

    def through(case):
        name, what = case
        rng.seed(f"{title} {SEED} {case}")
        p, home, own, new = made[name]()
        came = digits(own) if own != flash.personal(orig, own) else None
        logo = next((x for x in p.logos() if x in (LOGO, LOGO2)), None)
        p.shows = p.main == new or not older_than_0_9(name) and rng.random() < .7
        computer_speaks(rng.choice(LANGUAGES))
        p.registers = {"none": {}, "settings": {**settings(rng, rng.choice(list(kept.ORDERS))), **WRONG_TIME}, "junk": {at: rng.randrange(1 << 32) for at in (*kept.REGISTERS, *WRONG_TIME)}}[what]
        bad, before = [], dict(p.registers)
        r, last, unchanged = looked_at(p, home)
        if r is not None or not last.startswith("This player ") or not unchanged:
            bad.append(("looking at it", r, last, unchanged))
        p.first_write = None if "broken" in name else p.first_write
        r, _ = rehearse(p, home)
        wrong = [r] if r is not None else differences(p, home, came, before, reference) + ["its own fields"] * (p.main != new)
        if wrong:
            return [(case, "installing", *bad, *wrong)]
        r, last, unchanged = looked_at(p, home)
        if r is not None or not last.endswith(" already.") or not unchanged:
            bad.append(("looking at it again", r, last, unchanged))
        logo = logo or (LOGO if (home / "player/startup-original.pic").exists() else p.plain())
        r, _ = rehearse(p, home, restore=True)
        p.start()
        if r is not None or p.main != own or p.second != own or p.state != "normal" or not p.makers(logo) or p.noise:
            bad.append(("going back", r, p.main == own, [{LOGO: "the maker's", LOGO2: "another"}.get(x, "ours or none") for x in p.logos()]))
        return [(case, *bad)] if bad else []
    cases = [(name, what) for name in made for what in registers]
    bad = sum(t.spread(cases, one, jobs), [])
    check(f"{title}: {len(cases)} players of {len(made)} kinds end up the same, and can go back", not bad, bad[:6])


def interrupted(stage, orig, others, every, rounds):
    """Another version of the original system, with trouble at every Nth step or at random"""
    rng = stage.rng

    def finish(p, home, own, new, restore, tries):
        for _ in range(tries):
            r, _ = rehearse(p, home, restore)
            if r is None:
                break
        return None if r is None and p.main == (own if restore else new) and p.boot_records and not p.never_starts and \
            (p.makers() if restore else p.nocturnes()) else r or "not right"

    def begun(name, restore):
        p, home, own, new = stage.scene(orig, came=others[name])
        if restore:
            assert rehearse(p, home)[0] is None
            p.start()
            p.ops = 0
        return p, home, own, new
    steps = {}
    for name in others:
        for restore in (False, True):
            p, home, own, new = begun(name, restore)
            assert finish(p, home, own, new, restore, 1) is None
            steps[name, restore] = p.ops

    def cut_at(case):
        name, restore, how, k = case
        rng.seed(f"cut {SEED} {case}")
        p, home, own, new = begun(name, restore)
        p.cut, p.how, p.obeys = k, how, rng.random() < .8
        r = finish(p, home, own, new, restore, 2)
        return None if r is None else (case, r)
    cases = [(name, restore, how, k) for (name, restore), n in steps.items() for how in ("cable", "computer") for k in range(1 + SEED % every, n + 1, every)]
    bad = list(filter(None, t.spread(cases, cut_at)))
    check(f"other versions, cut at every {every}th of up to {max(steps.values())} steps, installing and going back ({len(cases)} runs)", not bad, bad[:4])

    def looked(case):
        how, k, start = case
        rng.seed(f"look {SEED} {case}")
        p, home, *_ = stage.scene(orig, image.make(orig) if start == "nocturne" else None, others[start] if start in others else None)
        before, mode, p.cut, p.how = snapshot(p), p.state, k, how
        cut, _ = rehearse(p, home, check=True)
        p.cut = None  # now and then a run is shorter than the one that was counted, and is not cut
        p.start()
        p.back, same = 0, before == snapshot(p) and p.state == mode
        r, _ = rehearse(p, home, check=True)
        p.start()
        return None if same and r is None and before == snapshot(p) and p.state == mode else (case, cut, r)
    p, home, *_ = stage.scene(orig, came=next(iter(others.values())))
    r, _ = rehearse(p, home, check=True)
    cases = [(how, k, start) for how in ("cable", "computer") for k in range(1 + SEED % 13, p.ops + 1, max(1, every // 2)) for start in ("new", "nocturne", *others)]
    bad = list(filter(None, t.spread(cases, looked)))
    check(f"only looking, cut at every {max(1, every // 2)}th step ({len(cases)} runs): nothing has changed", r is None and not bad, bad[:4])

    def unlucky(i):
        rng.seed(f"random {SEED} {i}")
        name, restore = rng.choice(list(others)), rng.random() < .5
        p, home, own, new = begun(name, restore)
        n = 0
        for n in range(1, 13):
            faulty = n < 10
            p.bad_reads, p.bad_writes, p.logo_fails = (rng.choice(x) if faulty else 0 for x in ((0, .01, .05), (0, .05, .25), (0, .05, .3)))
            p.cut = p.ops + rng.randrange(2 * steps[name, restore]) if faulty and rng.random() < .7 else None
            p.how, p.obeys, p.loses = rng.choice(("cable", "computer", "waits")), rng.random() < .8, rng.randrange(2) if faulty else 0
            if rehearse(p, home, restore)[0] is None or p.never_starts or not p.boot_records:
                break
        return (i, name, restore, n) if p.main != (own if restore else new) or p.never_starts or not p.boot_records else n
    got = t.spread(range(rounds), unlucky)
    bad = [x for x in got if not isinstance(x, int)]
    check(f"other versions, random interruptions, bad reads and bad writes ({rounds} players, {sum(x for x in got if isinstance(x, int))} runs)", not bad, bad[:4])


def sentences(stage, orig, others):
    """What 'nocturne check' says"""
    now, came = nocturne.VERSION, next(iter(others.values()))
    can, first = f"This player can take Nocturne {now}.", "not on this computer yet. Installing makes one first."

    def installed(came=None, request=None, restore=False, how="cable"):
        p, home, *rest = stage.scene(orig, came=came)
        if request is None or restore:
            assert rehearse(p, home)[0] is None
            p.start()
        if request is not None:
            break_off(p, home, request, restore, how)
        return p, home, *rest

    def moved(make):
        p, _, *rest = make()
        return p, stage.computer(), *rest

    def ruined():
        p, *rest = stage.scene(orig)
        p.main[:16384], p.second[:512] = ERASED * 16384, ERASED * 512
        p.start()
        return p, *rest
    for what, make, system, copy, end in (
            ("a new player", lambda: stage.scene(orig), "the usual original system", first, can),
            ("one with another version", lambda: stage.scene(orig, came=came), "another version of the original system", first, can),
            ("an older Nocturne", lambda: stage.scene(orig, older(orig)), "Nocturne 0.8.0", first, f"{can} It has 0.8.0 now."),
            ("this Nocturne", installed, f"Nocturne {now}", None, f"This player has Nocturne {now} already."),
            ("  on a player that came with another version", lambda: installed(came), f"Nocturne {now}", None, f"This player has Nocturne {now} already."),
            ("  and at another computer", lambda: moved(lambda: installed(came)), f"Nocturne {now}",
             "on the computer that installed Nocturne on it first", f"This player has Nocturne {now} already."),
            ("installing was broken off", lambda: installed(request=5), "Nocturne, but it is not complete", None,
             f"{can} Its system is not complete now: '{flash.NOCTURNE} install' puts that right."),
            ("  only the computer stopped, and the player still waits", lambda: installed(request=5, how="computer"), "Nocturne, but it is not complete", None,
             f"{can} Its system is not complete now: '{flash.NOCTURNE} install' puts that right."),
            ("going back was broken off", lambda: installed(came, 5, True), "another version of the original system, but it is not complete", None,
             f"{can} Its system is not complete now: '{flash.NOCTURNE} install' puts that right."),
            ("nobody knows what it was", ruined, "not complete", "not on this computer", flash.DAMAGED)):
        p, home, own, _ = make()
        before, waited = (in_order(snapshot(p)), kept_by(home)), p.storage.changing
        r, lines = rehearse(p, home, check=True)
        rows = {k.strip(): v.strip() for k, _, v in (x.partition(":") for x in lines if x.startswith("  "))}
        saved = home / "player" / f"original-{digits(own)[:12]}.lfi"
        ok = rows.get("System on it") == system and rows.get("Copy of its original system") == (copy or str(saved)) and saved.exists() == (copy is None)
        ok = ok and "right" in rows.get("Model", "") and rows.get("Program that starts it") == "the right one"
        ok = ok and rows.get("Its storage") == (None if end == flash.DAMAGED else "in order")
        last = [end, INSTALL_IT] if end.startswith(can) else [end]
        ended = str(r) == f"{end}\n{flash.INCOMPLETE} until then." if end == flash.DAMAGED else r is None and lines[-len(last):] == last
        check(f"looking at {what}", ok and before == (snapshot(p), kept_by(home)) and ended and (flash.IN_ORDER in lines) == waited, (r, lines[-7:]))


def unknown(stage, orig, others):
    """Players that are made differently, and what is refused"""
    rng, size = stage.rng, len(orig) // 512

    def report(home, r):
        found = list((home / "documents/Nocturne").glob("*.txt"))
        return found[0].read_text() if len(found) == 1 and str(found[0]) in r and "https://" in r else ""
    strange = boot_program(size, code=11, own=rng.randbytes(64))
    for name, came in {", the usual system": None, **others}.items():
        what = name.removeprefix(", ")
        p, home, own, _ = stage.scene(orig, came=came, program=boot_program(len(came or orig) // 512, code=11, own=rng.randbytes(64)))
        before = snapshot(p)
        r, _ = rehearse(p, home)
        said = report(home, str(r))
        check(f"a boot program that is not known, {what}: refused, with a report", "made differently" in str(r) and flash.UNFIT in r and before == snapshot(p) and
              "copy 1: another one" in said and "copy 2: another one" in said and digits(own) in said and p.state == "normal" and
              not kept_by(home), (r, said[:300], list(kept_by(home))))
        for f in (home / "documents/Nocturne").glob("*"):
            f.unlink()
        r, last, unchanged = looked_at(p, home)
        check("  and that is what looking at it says, too", "made differently" in str(r) and unchanged and report(home, r), (r, last, unchanged))
        check("  and it does not advise to do anything to it", f"{flash.NOCTURNE} restore" not in str(r), r)
        r, _ = rehearse(p, home, restore=True)
        check("  going back has nothing to do", r is None and before[:3] == snapshot(p)[:3] and not p.area_writes and not p.finished, r)
        # its own system gets damaged: nobody here knows what it needs, whatever this computer has noted about others
        for lost in ("a file", "the list", "the list and the header"):
            p, home, *_ = stage.scene(orig, came=came, program=boot_program(len(came or orig) // 512, code=11))
            for at in (p.main, p.second):
                at[{"a file": 20000, "the list": 700, "the list and the header": 8}[lost]] ^= 1
            p.start()
            p.back, before, bad = 0, snapshot(p), []
            copies.Copies(home / "player").note(orig[:512], size=len(p.main), came=None, boot=True, what="a leftover")
            for restore in (False, True):
                usual = came is None and lost == "a file"  # its list says that it is the usual one
                r, _ = rehearse(p, home, restore)
                if usual and restore:
                    bad += [r] if r is not None or not p.valid(p.main) else []
                elif "made differently" not in str(r) or before != snapshot(p) or (f"{flash.NOCTURNE} restore" in r) != usual:
                    bad.append((restore, r))
            check(f"  {lost} is damaged: {'only the usual system can be put back' if usual else 'nothing is written'}", not bad, bad)
    p, home, own, new = stage.scene(orig, older(orig), program=strange)
    r, lines = rehearse(p, home)
    check("  Nocturne is on it already: it gets the new one, and keeps its picture", r is None and p.main == new and not p.area_writes and
          any("picture stays" in x for x in lines), (r, lines[-3:]))
    break_off(p, home, 2, restore=True)
    r, _ = rehearse(p, home)
    check("  it was left unfinished: it is finished", r is None and p.main == new and not p.area_writes, r)
    r, _ = rehearse(p, home, restore=True)
    check("  going back", r is None and p.main == own and not p.area_writes, r)

    bad = []
    for what, program in (("another program", strange), ("for a system of another size", boot_program(size + 9))):
        for which, start, restore in ((c, s, r) for c in (0, 1) for s in (None, older(orig)) for r in (False, True)):
            p, home, own, new = stage.scene(orig, start)
            p.programs[list(p.areas)[which]] = program
            p.hang_logo(LOGO, OURS)
            before = snapshot(p)
            r, _ = rehearse(p, home, restore)
            if start or restore:
                good = r is None and p.main == (own if restore else new) and p.areas == before[2]
            else:
                good = flash.STRANGE in str(r) and before == snapshot(p) and report(home, r)
            if not good:
                bad.append((what, which, start and "Nocturne", restore, r, p.areas == before[2]))
    check("one copy of the boot program is another one: new players are refused, and in no case is that place written", not bad, bad[:3])
    p, home, own, new = stage.scene(orig)
    areas = dict(p.areas)
    p.areas.update({x: [ERASED * 8192] * 11 for x in p.areas})
    before = snapshot(p)
    r, _ = rehearse(p, home)
    check("neither copy can be read: refused, with a report", flash.UNREAD in str(r) and before == snapshot(p) and report(home, r), r)
    p.areas.update(areas)
    p.never_starts = False
    r, _ = rehearse(p, home)
    check("  it was only the reading: the next time all is well", r is None and p.main == new and p.nocturnes(), r)
    home = None
    while not home or not list((home / "player").glob("job*")):  # now and then nothing had arrived
        p, home, own, new = stage.scene(orig)
        break_off(p, home, 1, how="computer")
    p.main[:16384], p.second[:512] = ERASED * 16384, ERASED * 512
    p.start()
    areas = dict(p.areas)
    p.areas.update({x: [ERASED * 8192] * 11 for x in p.areas})
    before = snapshot(p)
    r, _ = rehearse(p, home)
    same = before == snapshot(p)
    p.areas.update(areas)
    p.never_starts = False
    again, _ = rehearse(p, home)
    check("  the same with a player whose list of files is lost", flash.UNREAD in str(r) and same and again is None and p.main == new, (r, same, again))

    p, home, *_ = stage.scene(orig)
    p.chip_id = bytes.fromhex("9842a5315f5d0000")
    before = snapshot(p)
    r, _ = rehearse(p, home)
    check("other storage: refused, with a report", "different storage" in str(r) and before == snapshot(p) and "98 42 a5 31" in report(home, r), r)
    r, last, unchanged = looked_at(p, home)
    check("  and that is what looking at it says, too", "different storage" in str(r) and unchanged, (r, unchanged))
    small = flash.personal(image.build(orig[:512], [f for f in image.parse(orig) if f[0] not in image.DONORS]), orig)
    p, home = t.Player(small, rng), stage.computer()
    p.start()
    p.back, before = 0, snapshot(p)
    r, _ = rehearse(p, home)
    check("a system that is too small: refused, with a report", "not enough room" in str(r) and before == snapshot(p) and report(home, r), r)


def two_copies(stage, orig):
    """The boot program and its picture are there twice, and the two need not be the same."""
    rng, size = stage.rng, len(orig) // 512

    def programs(p):
        return [p.area(b)[:bootlogo.PROGRAM] for b in p.areas]
    p, home, own, new = stage.scene(orig)
    p.programs[list(p.areas)[1]] = boot_program(size, own=rng.randbytes(64))
    p.hang_logo(LOGO, LOGO2)
    before = snapshot(p)
    r = rehearse(p, home, restore=True)[0]
    check("two startup pictures that are not Nocturne's: going back leaves them alone", r is None and before[2] == snapshot(p)[2] and not p.area_writes, r)
    was, seen = programs(p), []
    for restore in (False, True):
        seen.append((rehearse(p, home, restore)[0], programs(p) == [t.put_in(d, 0 if restore else t.OWN) for d in was]))
        p.start()
    check("each copy keeps the notes in its program", was[0] != was[1] and seen == [(None, True)] * 2, seen)

    bad = []
    for which in (0, 1):  # the player's own picture is still in this one, and the computer knows another player's
        for restore in (False, True):
            p, home, own, new = stage.scene(orig, older(orig))
            parts.save(home / "player/startup-original.pic", LOGO)
            p.hang_logo(*((LOGO2, OURS) if not which else (OURS, LOGO2)))
            r, _ = rehearse(p, home, restore)
            if r is not None or not (p.makers(LOGO2) if restore else p.nocturnes()) or not any(b == LOGO2 for b in kept_by(home).values()):
                bad.append((which, restore, r))
    check("one of them has been exchanged already: the other one tells what the player came with, and is saved first", not bad, bad)


def misread(stage, orig, others):
    """Two sectors in the wrong order: all sums are right, so only a second reading can tell"""
    rng, bad = stage.rng, []
    for name, came in {"the usual system": None, **others}.items():
        once = -(-len(came or orig) // 16384)  # requests to read all of it. The one before that is for its list of files
        for when, at in (("first", {1 + rng.randrange(3, once)}), ("second", {1 + once + rng.randrange(3, once)}), ("every", range(5, 9999, once + 1))):
            p, home, own, new = stage.scene(orig, came=came)
            p.mixed, before = at, snapshot(p)
            r, _ = rehearse(p, home)
            if when == "every":
                good = "same answer twice" in str(r) and before == snapshot(p) and not kept_by(home)
            else:
                good = r is None and p.main == new and len(list((home / "player").glob("original-*"))) == 1
            if not good:
                bad.append((name, when, r))
    check("two sectors in the wrong order at one reading: read until it was the same twice; at every one: refused", not bad, bad[:4])


def unseen(stage, orig, others):
    """Two sectors have changed places on a player that this computer knows: all sums are right, but the saved copy tells"""
    rng, bad = stage.rng, []

    def damage(p, home):
        now, at = bytes(p.main), rng.randrange(len(p.main) // 1024, len(p.main) // 512 - 9)
        while True:
            a = at * 512
            other = now[:a] + now[a + 512:a + 1024] + now[a:a + 512] + now[a + 1024:]
            if other != now and p.valid(other):
                break
            at = at % (len(now) // 512 - 9) + 1
        p.main[:] = p.second[:] = other
        said = looked_at(p, home)
        return image.kind(other, orig)[1] and said[0] is None and said[2] and "not complete" in said[1]
    for name, came in {"the usual system": None, **others}.items():
        p, home, own, new = stage.scene(orig, came=came)
        first, back = rehearse(p, home)[0], rehearse(p, home, restore=True)[0]
        good = [first is None and back is None and p.main == own, damage(p, home), rehearse(p, home, restore=True)[0] is None and p.main == own]
        good += [damage(p, home), rehearse(p, home)[0] is None and p.main == new, len(list((home / "player").glob("original-*"))) == 1]
        if not all(good):
            bad.append((name, good))
    check("damage that no sum shows: the copy on this computer tells, and it is put right", not bad, bad)


def elsewhere(stage, orig, others):
    """Several computers and several players"""
    for name, came in others.items():
        p, home, own, new = stage.scene(orig, came=came)
        first = rehearse(p, home)[0]
        p.start()
        other, before = stage.computer(), snapshot(p)
        r, _ = rehearse(p, other, restore=True)
        check(f"new{name}: another computer cannot bring it back, and says which one can", first is None and str(r).startswith(flash.ELSEWHERE) and
              before == snapshot(p), (first, r))
        old = flash.personal(older(orig, len(own) // 512, digits(own)), own)
        p.main[:] = p.second[:] = old
        r, lines = rehearse(p, other)
        check("  but it can install, and what it came with is not forgotten", r is None and p.main == new and old != new, (r, lines[-3:]))
        p.main[:] = p.second[:] = old
        p.start()
        break_off(p, other, 9)
        r, _ = rehearse(p, home, restore=True)
        check("  the first one still brings it back, even when it was left unfinished elsewhere", r is None and p.main == own and p.makers(), r)

        p, home, own, new = stage.scene(orig, came=came)
        break_off(p, home, 1, how="computer")
        p.main[:16384], p.second[:512] = ERASED * 16384, ERASED * 512
        p.start()
        other = stage.computer()
        r, _ = rehearse(p, other)
        check("  its list of files is lost: another computer sends it to the first", str(r).startswith(flash.DAMAGED) and p.state == "recovery", r)
        r1, _ = rehearse(p, other, restore=True)
        p.start()
        works = p.state == "normal" and image.whose(bytes(p.main), orig) in ("original", "other")
        r2, _ = rehearse(p, other)
        p.start()
        check("  or gives it the usual original system, and then Nocturne", (r1, r2, works, p.state) == (None, None, True, "nocturne"), (r1, r2, works, p.state))

        p, home, own, new = stage.scene(orig, came=came)
        for at in (p.main, p.second):
            at[20000] ^= 1
        p.start()
        p.back, p.first_write = 0, None
        r1, r2 = rehearse(p, home)[0], rehearse(p, home, restore=True)[0]
        check("  one of its files is damaged, and nobody has a copy: it gets the usual one, and keeps its own fields", str(r1).startswith(flash.DAMAGED) and
              r2 is None and p.main == flash.personal(image.fitted(orig, len(own) // 512), own), (r1, r2))

    # a family's players cannot be told apart: all have the same fields of their own
    def sibling(came=None, start=None):
        p, home, own, new = stage.scene(orig, start, came)
        for at in (p.main, p.second):
            at[:] = flash.personal(bytes(at), orig)
        return p, flash.personal(own, orig), flash.personal(image.make(orig, len(own) // 512, came and digits(flash.personal(own, orig))), orig)
    bad = []
    for a_came, b_came in [(x, y) for x in (None, *others.values()) for y in (None, *others.values())]:
        home = stage.computer()
        a, a_own, a_new = sibling(a_came)
        b, b_own, b_new = sibling(b_came)
        break_off(a, home, 1, how="computer")
        a.main[:16384], a.second[:512] = ERASED * 16384, ERASED * 512
        a.start()
        if not list((home / "player").glob("job*")):
            continue
        b.first_write = None
        r = [rehearse(b, home)[0], rehearse(a, home)[0]]
        done = a.main == a_new and b.main == b_new and not list((home / "player").glob("job*"))
        r += [rehearse(b, home, restore=True)[0], rehearse(a, home, restore=True)[0]]
        if r != [None] * 4 or not done or a.main != a_own or b.main != b_own:
            bad.append((r, done, a.main == a_own, b.main == b_own))
    check("two players that look the same, the first left unfinished while the second is done: each gets its own", not bad, bad[:3])

    # the saved copy is damaged later
    p, home, own, new = stage.scene(orig, came=next(iter(others.values())))
    assert rehearse(p, home)[0] is None
    f = next((home / "player").glob("original-*.lfi"))
    b = bytearray(f.read_bytes())
    b[len(b) // 2] ^= 1
    f.write_bytes(b)
    before = snapshot(p)
    r, _ = rehearse(p, home, restore=True)
    check("a saved copy that is damaged is not used", "copy of this player's original system is damaged" in str(r) and before == snapshot(p), r)


def main():
    global SEED
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--every", type=int, default=151)
    ap.add_argument("--rounds", type=int, default=12)
    ap.add_argument("--parts", type=Path)
    ap.add_argument("--versions", type=Path)
    ap.add_argument("--own", type=int, default=t.OWN)
    a = ap.parse_args()
    t.own_program(a.own)
    SEED, rng = a.seed, random.Random(a.seed)
    folders = sorted(f for f in a.versions.iterdir() if (f / "tools/image.py").exists()) if a.versions else []
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("stopped"))  # so that the folder is removed
    check("no file of Nocturne has the name of a note", not any(image.MARK.fullmatch(n) or n == image.FILLER for n in (image.OURS, *(name for name, *_ in image.ADD))))
    check("its startup pictures are known in all colours, and others are not", all(map(bootlogo.ours, (bootlogo.startup(), *map(bootlogo.picture, range(kept.NTHEMES))))) and
          not any(map(bootlogo.ours, (LOGO, LOGO2, bytes(bootlogo.PICTURE), ERASED * bootlogo.PICTURE))))
    with tempfile.TemporaryDirectory() as tmp:
        stage, flash.RUNS = t.Stage(tmp, rng), 1
        orig = t.made_up(rng, [n for n in image.SHORTENED if n not in image.DONORS], bool(folders))
        t.use(t.made_up_kit(rng, orig))
        check("a file that is empty or too big is not put together to a system", all(refused(orig, tmp, size, word) for size, word in ((0, "empty"), (0x2A01, "too big"))))
        more = len(orig) // 512 // 2
        others = {", another version": another(orig, rng), ", another version, larger": another(orig, rng, more),
                  ", another version, smaller": another(orig, rng, -more // 8)}
        everything(stage, orig, others, folders, "made-up firmware")
        sentences(stage, orig, others)
        unknown(stage, orig, others)
        two_copies(stage, orig)
        misread(stage, orig, others)
        unseen(stage, orig, others)
        elsewhere(stage, orig, others)
        interrupted(stage, orig, others, a.every, a.rounds)
        if a.parts:
            real = parts.load(a.parts)
            if not real:
                raise SystemExit("the parts are not complete")
            t.use(real)
            orig, image.ADD = real["original.lfi"], t.WHOLE
            everything(stage, orig, {", another version, larger": another(orig, rng, 63000)}, folders, "real firmware", (2,), ("settings",), 2)
    print(f"{failed} failed")
    sys.exit(failed > 0)


if __name__ == "__main__":
    main()
