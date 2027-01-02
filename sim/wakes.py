"""The alarms as the player keeps them: their file, as os/src/alarms.h lays it out, and what the registers of the clock have of the next one (alarm.h).
For every suite in which one rings."""
import datetime
import struct
import subprocess

MOST, NEVER = 24, 0xffffffff
FIRST_LIGHT, NOCTURNE, ORBIT, BELLS, RISING, BEEPS = range(6)
MON, TUE, WED, THU, FRI, SAT, SUN = (1 << i for i in range(7))
EVERY, WEEKDAYS = 127, 31


def moment(text):
    """as alarms.h counts: minutes since a Monday in 1995"""
    t = datetime.datetime.fromisoformat(text)
    y, m = t.year % 100 + 100, t.month
    if m < 3:
        y, m = y - 1, m + 12
    return (y * 1461 // 4 + (979 * m + 54) // 32 + t.day - 312 * 7 * 16) * 1440 + t.hour * 60 + t.minute


def wake(at, days=0, on=1, vol=24, rise=0, rest=8, tune=FIRST_LIGHT, song=0, each=0, lost=0, later=0, day=0, secs=0):
    h, m = at.split(":")
    return struct.pack("<3H10B", int(h) * 60 + int(m), day, secs, days, on, vol, rise, rest, tune, song, each, lost, later)


def fnv(b):
    h = 2166136261
    for c in b:
        h = (h ^ c) * 16777619 & 0xffffffff
    return h


def alm(*wakes, songs=(), next=NEVER, nap=0, missed=0, naps=0, open=0):
    """the table, and behind it the songs, each (folder, name)"""
    t = struct.pack("<4s3I3Bx", b"ALM1", next, nap, missed, len(wakes), naps, open) + b"".join(wakes).ljust(MOST * 16, b"\0")
    t += struct.pack("<I", fnv(t))
    return t.ljust(512, b"\0") + b"".join(d.encode().ljust(256, b"\0") + n.encode().ljust(256, b"\0") for d, n in songs)


def told(img):
    """the same back: the alarms as a list of dictionaries, the songs, and what else there is"""
    b = subprocess.run(["mtype", "-i", img, "::/A02OS.ALM"], capture_output=True).stdout
    if len(b) < 408 or b[:4] != b"ALM1" or struct.unpack_from("<I", b, 404)[0] != fnv(b[:404]):
        return None
    names = "at day secs days on vol rise rest tune song each lost later".split()
    what = dict(zip(("next", "nap", "missed", "n", "naps", "open"), struct.unpack_from("<3I3B", b, 4)))
    what["alarms"] = [dict(zip(names, struct.unpack_from("<3H10B", b, 20 + 16 * i))) for i in range(what["n"])]
    what["songs"] = [tuple(b[i + j:i + j + 256].split(b"\0")[0].decode(errors="replace") for j in (0, 256)) for i in range(512, len(b) - 511, 512)]
    return what


def chip(when, again=1, vol=24, set_before=None, nobody=0):
    """The next alarm in the clock's registers, for CLOCK= and clock: after the time that it is: "2026-12-29 07:00" is there as the minute before that,
    with the day and how loud it is. set_before: so many days before that somebody has set the clock, and the file has not heard of it; and so often
    nobody was there"""
    lead, loud = moment(when) - 1, (vol + 1) // 4
    sign = 0 if set_before is None else 3 - set_before | nobody << 2
    return f" {lead % 1440 // 60:02}:{lead % 60:02}:{loud & 3 | sign << 2:02} {3 | (lead // 1440 & 15) << 2 | 64 * again | loud >> 2 << 7}"
