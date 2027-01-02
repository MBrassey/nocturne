#!/usr/bin/env python3
"""The finished system in an emulator: tools/memotest.py runs against it as it does against a real player, so what is built for the player
records, too. As in test_drive.py the chip and its USB controller are models, and the storages are files. The microphone hears the noise
of memotest.py, by a clock of its own (needs the unicorn and numpy packages, a C compiler, ffmpeg and mkfs.fat).

  test_memotest.py [NAME...]    only these runs; -v shows what each of them prints"""
import contextlib
import io
import multiprocessing
import os
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import drivetest
import livetest
import memotest
import player
import test_drive
import test_live
from emulator import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, watch
from usb import Problem

sys.path.insert(0, str(player.ROOT / "sim"))
import drive_test  # noqa: E402
import fat  # noqa: E402

PLAN = "play 3.5 down 1 m 4 play 3 play 3 m 2 back"
OTHERS = {"/REC/MEMO0007.WAV": 2026, "/REC/MEMO0007.MRK": 2026, "/REC/Radio 9 1.WAV": 2031}  # recorded before; one when the clock was wrong: it stays on top
OLDER = "/REC/MEMO0008.WAV"  # somebody else's, of the number that the new one gets: its storage was not to be read when the player looked for a free one
FAST = 1 + 40e-6  # the clock of the microphone: it is never quite that of the computer


class Player(test_drive.Player):
    """With a microphone: its functions belong to a program, which is only read when somebody records. And the DMA channel of the sound output
    takes its time, for memos: without that a song would be over as fast as it is decoded."""
    DONE, CHANNEL = 0xC0070000, 0xC0070300

    def __init__(self, library, own, card, writes, stops=0, locked=False):
        """stops: so many seconds after the beginning a write takes 0.3 s longer, once, and nobody looks after the microphone meanwhile"""
        self.begun, self.stops, self.locked, self.loud = None, stops, locked, []
        does = {"adc_open": (3, self.adc_open), "adc_queue": (2, self.adc_queue), "adc_done": (0, self.adc_done), "adc_close": (0, self.adc_close)}
        self.mic = {livetest.symbol(name) & ~1: what for name, what in does.items()}
        super().__init__(library, own, card, writes)
        self.noise = np.clip(memotest.noise() * 3000, -32768, 32767).astype("<i4") << 16
        self.over, self.done = None, 0  # when the piece that is heard ends, and whether one has ended
        for at, size in (self.DONE, 4), (self.CHANNEL, 32):
            watch(self.u, UC_HOOK_MEM_READ, self.asked, at, at + size - 1)
            watch(self.u, UC_HOOK_MEM_WRITE, self.told, at, at + size - 1)

    def files(self):
        """In the recorder the functions for the microphone are calls of this one"""
        lines = subprocess.run(["arm-none-eabi-objdump", "-h", player.ROOT / "os/a02os.elf"], capture_output=True, text=True, check=True).stdout.splitlines()
        files, base = dict(super().files()), next(int(x.split()[3], 16) for x in lines if x.split()[1:2] == [".recorder"])
        recorder = bytearray(files["NOCRECORAPP"])
        for at in self.mic:
            recorder[at - base:at - base + len(test_drive.STUB)] = test_drive.STUB
        return [*{**files, "NOCRECORAPP": bytes(recorder)}.items()]

    def heard(self):
        """The next piece begins as soon as one is over: what is in the registers then, if need be the same once more."""
        while self.over and self.us.value >= self.over:
            self.done, self.over = 4, self.over + self.lasts()

    def lasts(self):
        return max(self.io[(self.CHANNEL - 0xC0000000 + 0x18) // 4], 4) / 4 / memotest.RATE * 1e6

    def asked(self, u, kind, at, *_):
        self.heard()
        self.io[(self.DONE - 0xC0000000) // 4] = self.done
        self.io[(self.CHANNEL - 0xC0000000 + 0x1C) // 4] = int((self.over - self.us.value) * memotest.RATE / 1e6) * 4 if self.over else 0

    def told(self, u, kind, at, size, value, _):
        self.heard()
        if at == self.DONE:
            self.done &= ~value
        elif at == self.CHANNEL + 4:
            self.over = (self.over or self.us.value + self.lasts()) if value & 1 else None

    def replace(self):
        super().replace()
        self.calls.update({at + 2: what for at, what in self.mic.items()})

    def replaced(self):
        """But for those that lie where another program is by now"""
        return all(self.u.mem_read(at - 2, len(test_drive.STUB)) == test_drive.STUB for at, what in self.calls.items()
                   if at - 2 not in self.mic and what is not self.does["nand_init"])

    def sd_init(self):
        r = super().sd_init()
        self.u.mem_write(self.at["sd_locked"], bytes((self.locked,)))
        return r

    def move(self, store, write, *a):
        if write and self.stops and self.begun and self.us.value > self.begun + self.stops * 1e6:
            self.stops = 0
            self.l.board_time(300_000)
        return super().move(store, write, *a)

    def adc_open(self, *_):
        self.queue, self.full, self.free = [], False, self.us.value  # free: when the next buffer can begin
        self.begun = self.begun or self.free
        self.loud.append(self.volume())

    def volume(self):
        return self.u.mem_read(livetest.symbol("set"), 1)[0]

    def adc_close(self):
        self.queue = []

    def adc_queue(self, at, size):
        """What comes while no buffer is free is lost."""
        begin = max(self.free, self.us.value)
        self.free = begin + size // 4 * 1e6 / memotest.RATE / FAST
        self.queue.append((at, size // 4, begin))
        self.full = False

    def adc_done(self):
        if not self.full and len(self.queue) == 2 and self.us.value >= self.queue[1][2]:
            at, n, begin = self.queue.pop(0)
            k = round((begin - self.begun) / 1e6 * memotest.RATE)
            self.u.mem_write(at, self.noise[k:k + n].tobytes())
            self.full = True
        return self.full


# name: whether the built-in storage can be written, the card, when a write takes long, and what has to be printed
RIGHT = ("Next goes from mark to mark: 0:04 0:11", "its marks: 0:04 0:11; set at", r"no gaps; a pause of (2\.[2-9]\d|3\.0\d) s at 0:0(8\.9|9\.\d)\d; -[345]\d millionths", "volume is as before: 12",
         "noticed no errors: 0 gaps in the sound, 0 stalls, 0 errors", r"stack has room: [1-9]\d{3,} bytes", r"written \d+ times: mostly in \d\d? ms,", "Memo 8 begins", "ok    the player deletes it", "it is gone, and all others are as they were: [36] files",
         "the volume is as before: 12")
RUNS = {"on a card": (0, "card", 0, RIGHT),
        "in the player": (1, "none", 0, RIGHT),
        "WAV on a card": (0, "card", 0, RIGHT),
        "WAV in the player": (1, "none", 0, RIGHT),
        "small": (0, "card", 0, (*RIGHT, "48 kbit/s")),
        "filter on a card": (0, "card", 0, RIGHT),
        "filter in the player": (1, "none", 0, RIGHT),
        "a hole": (0, "card", 6, (r"BAD   part 1: .* ms late, from 0:0", r"at most 3\d\d\n", r"BAD   nothing is missing: .* 1\d\d ms are missing", "volume is as before: 12", "ok    it is gone")),
        "two of that number": (1, "card", 0, ("Memo 8 begins", "Memo 8 is on both of the player's drives, so nothing was deleted", "ok    the volume is as before: 12")),
        "both on the card": (0, "card", 0, ("Memo 8 begins", "Memo 8 is twice on one of the player's drives, so nothing was deleted", "ok    the volume is as before: 12")),
        "one turns up later": (1, "card", 0, ("Memo 8 begins", "ok    nothing is missing", "list has 2 recordings called Memo 8, so nothing was deleted", "ok    the volume is as before: 12")),
        "a full card": (0, "full", 0, ("volume is as before: 12", "The player does not record.")),
        "the cable is out": (0, "card", 0, ("BAD   it is at Home and silent, .* The volume was 12,", "The connection to the player broke off")),
        "nothing to record on": (0, "none", 0, ("No storage can be written, so the player cannot record: it finds no card, and its built-in storage is read only. Nothing",)),
        "a locked card": (0, "locked", 0, ("No storage can be written, so the player cannot record: its card is locked, and its built-in storage is read only. Nothing",)),
        "another system": (0, "card", 0, ("The player runs another system",))}
HOW = {"WAV": 2, "small": 1, "filter": 8}  # the first word of a run: REC_BEST, REC_SMALL and REC_FILTER in os/src/settings.h. The others have what every new player has, REC_GOOD
SILENT = "nothing to record on", "a locked card", "another system"
TWO = {"two of that number": (0, False), "both on the card": (1, False), "one turns up later": (0, True)}  # whether OLDER lies on the card, and is there only after the computer has looked


def of_settings(name):
    """Where it is in struct settings, before which there are only bytes"""
    at, text = 0, re.search(r"struct settings \{(.*?)\n\};", (player.ROOT / "os/src/settings.h").read_text(), re.S)[1]
    for a, n in re.findall(r"(?:uint8_t |, )(\w+)(?:\[(\d+)\])?(?=[,;])", re.sub(r"/\*.*?\*/", "", text, flags=re.S)):
        if a == name:
            return at
        at += int(n or 1)


def recorded(storage, wrong=None):
    """What is in its folder for recordings: contents and time"""
    v = fat.Volume(storage)
    if wrong is not None:
        wrong.extend(map(str, v.check()))
    return {e.path: (v.read(e), e.time) for e in v.tree() if e.path.startswith("/REC/")}


def wav(sound):
    return b"RIFF" + struct.pack("<I", len(sound) + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, memotest.RATE, 48000, 2, 16) + b"data" + struct.pack("<I", len(sound)) + sound


def of_year(year):
    return ((year - 1980) << 9 | 12 << 5 | 24) << 16 | 20 << 11


def with_others(at):
    """A storage on which there are recordings already"""
    v = fat.Volume(fat.opened(at))
    v.add("/REC")
    for path, year in OTHERS.items():
        v.add(path, b"0:00:00 MARK 1\n" if path.endswith("MRK") else wav(bytes(48000)), time=of_year(year))
    v.settle()


def files_in(at):
    return {p.name: p.read_bytes() for p in at.glob("REC/*")}


def one(job):
    """What was printed, and what is wrong"""
    name, library, own, cards = job
    writes, card, stops, texts = RUNS[name]
    chip = Player(library, bytearray(own), bytearray(cards["full" if card == "full" else "card"]) if card != "none" else None, writes, stops, card == "locked")
    out, wrong, folders, older = io.StringIO(), [], [], {}
    right = texts[:len(RIGHT)] == RIGHT
    computer = test_drive.ready(chip)
    memotest.time, memotest.PLAN = computer, PLAN
    livetest.results.clear()  # of the run before, in the same process
    before = [recorded(x) for x in (chip.own, chip.card or own)]
    with tempfile.TemporaryDirectory() as d:
        def turns_up():
            """On the storage itself: whoever deletes the wrong one really does it"""
            storage = (chip.own, chip.card)[TWO[name][0]]
            v = fat.Volume(storage)
            v.add(OLDER, wav(b"of somebody else" * 3000), time=of_year(2026))
            v.settle()
            older[OLDER] = recorded(storage)[OLDER]

        def mounted(disk):
            """There is no system here that could do it: the files are taken out."""
            if name in TWO and not TWO[name][1] and not older:
                turns_up()
            at = Path(d, f"{len(chip.loud)}-{disk}")
            chip.loud.append(chip.volume())
            (at / "REC").mkdir(parents=True)
            for path, (data, when) in recorded((chip.own, chip.card)[disk == "sdb"], wrong).items():
                Path(at, path[1:]).write_bytes(data)
                os.utime(Path(at, path[1:]), (when, when))
            folders.append((at, files_in(at)))
            if name in TWO and TWO[name][1] and not older and disk == "sdb":  # the last one of the drives
                turns_up()
            return f"/dev/{disk}", at
        drivetest.mounted, memotest.KEEP = mounted, Path(d, "kept/memotest.WAV")
        memotest.KEEP.parent.mkdir()
        memotest.KEEP.with_suffix(".MRK").write_text("0:00:01 MARK 1\n")  # from an earlier test
        if name == "another system":
            memotest.built = lambda: bytes(0xA000)
        with contextlib.redirect_stdout(out):
            livetest.start()
            u, _ = livetest.found(600)
            livetest.settled(u)
            keys = u.state()["keys"]
            u.close()
            chip.u.mem_write(livetest.symbol("set") + of_settings("record"), bytes([HOW.get(name.split()[0], 0)]))
            if name == "the cable is out":
                chip.later(12000, lambda: (chip.cable(False), setattr(computer, "computer", False)))  # it records just then
                chip.later(40000, lambda: (chip.cable(True), setattr(computer, "computer", True)))
            try:
                bad = memotest.main([])
            except Problem as e:
                bad = 1
                print(e)
            u, _ = livetest.found(600)
            s, loud = u.state(), memotest.loudness(u)
        wrong += [f"the computer has changed {at.name}" for at, then in folders if files_in(at) != then]
    been, text = {a for a, _ in player.trail(u, s["keys"])}, out.getvalue()
    if right or stops:  # twice at the microphone, then on each drive
        wrong += [f"volumes {chip.loud}"] if chip.loud[:2] != [0, 0] or not set(chip.loud[2:]) <= {0, 12} else []
    wrong += [f"at the end the volume is {loud}"] if loud != 12 and name != "the cable is out" else []
    wrong += [f"it was on the screens {been}"] if been - {0, 4, 9, 11, 12, 100} else []  # Home, recording, a question, More, a program, Now playing
    wrong += [f"{s['keys'] - keys} buttons were pressed"] if (s["keys"] == keys) != (name in SILENT) else []
    if name != "the cable is out":
        now, new = [recorded(x) for x in (chip.own, chip.card or own)], ["/REC/MEMO0008.MRK", "/REC/MEMO0008.MP3"] if name in TWO else []
        if name in TWO:  # its name, all that is in it, and its time
            wrong += ["the older one of that number has been touched"] if not older or now[TWO[name][0]].pop(OLDER, None) != older[OLDER] else []
        wrong += [f"{path} is gone" for path in new if not now[1].pop(path, None)]
        wrong += ["the recordings are not those that were there before"] if now != before or {len(x) for x in now} != {len(OTHERS)} else []
    wrong += [f"it is on screen {s['screen']}"] if s["screen"] and name != "the cable is out" else []
    wrong += [f"not said: {t}" for t in texts if not re.search(t, text)]
    wrong += [f"returned {bad}"] if bool(bad) == right else []
    return name, text, wrong + [str(x) for x in (chip.end, chip.complaint(), "" if chip.replaced() else "the model of the storages is gone") if x]


def main(a):
    verbose, failed = "-v" in a, 0
    with tempfile.TemporaryDirectory() as d:
        library, root = Path(d) / "chip.so", test_live.ROOT
        subprocess.run(["cc", "-O2", "-shared", "-fPIC", "-Wall", "-Wextra", "-o", library, "-I", root / "os/host", root / "os/host/usbhw.c", root / "os/host/usbboard.c"], check=True)
        for name, mb, sector in ("card", 36, 512), ("own", 72, 1024):
            drive_test.image(f"{d}/{name}", mb, sector, True)
            with_others(f"{d}/{name}")
        own, cards = Path(d, "own").read_bytes(), {"card": Path(d, "card").read_bytes()}
        v = fat.Volume(fat.Sparse(f"{d}/card"))
        v.settle()
        v.add("/fill.bin", b"", size=(v.free - 2) * v.size)
        v.settle()
        cards["full"] = Path(d, "card").read_bytes()
        with multiprocessing.Pool(int(os.environ.get("JOBS", 4))) as pool:
            for name, text, wrong in pool.imap(one, [(n, str(library), own, cards) for n in [n for n in a if not n.startswith("-")] or RUNS], 1):
                print(("FAIL  " if wrong else "ok    ") + name, *wrong, sep="\n      ", flush=True)
                if verbose or wrong:
                    print("".join(f"      | {x}\n" for x in text.splitlines()), end="")
                failed += bool(wrong)
    print(failed, "failed")
    return failed != 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
