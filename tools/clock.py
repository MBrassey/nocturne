"""The player's clock, set from this computer's: for the installer, so that nobody has to do it by hand."""
import struct
import time

CONTROL, TAKE_OVER, TIME, DATE = 0xC0030000, 0xC0030004, 0xC003000C, 0xC0030010  # os/src/alarm.h describes them
COMMAND, DONE = 0xA596, 0x5A69
ALARM_CAME, RUNS, SOURCES = 1, 1 << 4, 1 << 17 | 1 << 2  # without its sources the clock stands still
PAUSE = 0.003  # seconds. A write right after another one is lost


class Unit:
    """The part of the chip that has power while the player is off. memory: poke(address, value) writes one word, peek(address, length)
    returns bytes."""

    def __init__(self, memory):
        self.memory = memory

    def write(self, at, value):
        self.memory.poke(at, value)
        time.sleep(PAUSE)

    def word(self, at):
        return struct.unpack("<I", self.memory.peek(at, 4))[0]

    def keep(self):
        """What was written counts, and outlives switching off, only after this."""
        self.write(TAKE_OVER, COMMAND)
        for _ in range(100):
            if self.word(TAKE_OVER) == DONE:
                return True
            time.sleep(PAUSE)
        return False


def set_clock(memory):
    """memory: as for Unit. Takes two seconds, touches nothing else in the clock, an alarm included, and returns whether the clock goes
    right afterwards. The date is written as the player's own Clock does it, with a year of two digits; one of four that comes back is
    right as well."""
    unit = Unit(memory)
    write, word, keep = unit.write, unit.word, unit.keep

    def shows(at):
        t, date, clock = time.localtime(at), word(DATE), word(TIME)
        return (date >> 16) % 100 == t.tm_year % 100 and date & 0xFFFF == t.tm_mon << 8 | t.tm_mday \
            and clock == t.tm_hour << 16 | t.tm_min << 8 | t.tm_sec

    start = int(time.time()) + 2  # it begins with a full second, when all is prepared
    t = time.localtime(start)
    if not 2026 <= t.tm_year < 2100:  # this computer's own clock is wrong
        return False
    control = word(CONTROL) & ~(RUNS | ALARM_CAME)
    write(CONTROL, control)
    ok = keep()  # it is set only while it stands
    write(TIME, t.tm_hour << 16 | t.tm_min << 8 | t.tm_sec)
    write(DATE, t.tm_year % 100 << 16 | t.tm_mon << 8 | t.tm_mday)
    ok &= keep()
    time.sleep(max(0, start - time.time()))
    write(CONTROL, control | RUNS | SOURCES)
    ok &= keep()
    time.sleep(1.5 - time.time() % 1)  # the middle of a second: both have the same one, if it goes
    return ok and shows(time.time())
