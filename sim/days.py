"""The step counter's file, /A02OS.STP, as os/src/steps.h has it: two places for each day of a year, and two for what was chosen."""
import datetime
import random
import struct

SIZE = 32768
WISHES = 31  # the place of the latter, where no day is
PIECE = .64  # seconds: the unit of time


def summed(record):
    h = 2166136261
    for c in record:
        h = (h ^ c) * 16777619 & 0xffffffff
    return record + struct.pack("<I", h)


def place(d, copy): return ((d.month << 8 | d.day) >> 3 & 0x1e0) + d.day + 512 * copy


def day(d, steps, secs=None, walk=(0, 0)):
    """walk: steps and seconds of the walk that goes on"""
    return summed(struct.pack("<7I", d.year % 100 << 16 | d.month << 8 | d.day, steps << 8, int((steps / 1.8 if secs is None else secs) / PIECE), walk[0] << 8, int(walk[1] / PIECE), 0, 0))


def wish(news, goal=8000, height=170, weight=70, bits=0, began=0, held=0, steps=0, secs=0):
    return summed(struct.pack("<2I4B4I", news, goal << 8, height, weight, bits, 0x53, began, held, steps << 8, int(secs / PIECE)))


def made(*records):
    """a file of (place, record)"""
    b = bytearray(SIZE)
    for at, r in records:
        b[at * 32:at * 32 + 32] = r
    return bytes(b)


def year(before, seed=1, least=200, most=21000):
    """the 364 days before that one: how many steps each has, and the same as records"""
    r, out = random.Random(seed), {}
    for i in range(1, 365):
        out[before - datetime.timedelta(i)] = r.randrange(least, most)
    return out, [(place(d, i % 2), day(d, n)) for i, (d, n) in enumerate(out.items())]


def known(b):
    """what a file says: the steps of each day, and the newest wishes"""
    days, news = {}, None
    for i in range(min(len(b), SIZE) // 32):
        r = b[i * 32:i * 32 + 32]
        if summed(r[:28]) != r:
            continue
        if i % 512 == WISHES:
            v = struct.unpack("<2I4B5I", r)
            if v[5] == 0x53 and (not news or v[0] > news["news"]):
                news = dict(zip("news goal height weight bits mark began held steps secs".split(), v))
                news["goal"] >>= 8
        else:
            date, steps = struct.unpack_from("<2I", r)
            if date and i % 512 == (date >> 3 & 0x1e0) + (date & 31):
                d = datetime.date(2000 + (date >> 16), date >> 8 & 255, date & 255)
                days[d] = max(days.get(d, 0), steps >> 8)
    return days, news
