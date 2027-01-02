"""The settings that the player's clock keeps (os/src/keep.c). Most versions of the system have more of them than the one before,
in other places. So that an update forgets nothing, the installer puts them where the new system looks for them."""

import clock

REGISTERS = [0xC0030030 + 4 * i for i in range(4)]
ORDERS = {  # KEPT_VER: names and bits, from the first one after the check sum on
    5: "theme 3 vol 5 backlight 4 jack_guard 1 order 3 tone 3 scr_off 2 bt_auto 1 chime_off 1 device 48 secs 10 alone 1 song 26 radio 8",
    6: "theme 3 vol 5 backlight 4 jack_guard 1 order 3 tone 3 scr_off 2 idle 2 bt_auto 1 chime_off 1 device 48 secs 10 alone 1 song 26 radio 8",
    7: "theme 3 vol 5 backlight 4 jack_guard 1 order 3 tone 4 scr_off 2 idle 2 bt_auto 1 chime_off 1 bt_mark 14 bands 20 limit 2 speed 4 region 2 "
       "photos 3 clock 2 secs 10 alone 1 song 26 radio 8",
    8: "look 7 vol 5 jack_guard 1 order 3 tone 4 scr_off 2 idle 2 bt_auto 1 chime_off 1 bt_mark 12 bands 20 limit 2 speed 4 region 2 "
       "photos 3 clock 2 language 5 secs 10 alone 1 song 24 radio 8",
    9: "look 7 vol 5 jack_guard 1 order 3 tone 4 scr_off 2 idle 2 bt_auto 1 chime_off 1 charge_dark 1 bt_mark 12 bands 20 limit 2 speed 3 viz 1 region 2 "
       "photos 3 clock 2 language 5 secs 10 alone 1 song 23 radio 8",
}
NEWEST = max(ORDERS)
BEGUN = NEWEST + 1  # KEPT_NEW: the same order, but what is in it began with the defaults, and a file that is there counts more
ORDERS[BEGUN] = ORDERS[NEWEST]
# Up to order 7 there were seven other themes, and the listener's own as number 7. What they become: the default one the default of today, the
# others the colour nearest to them (keep.c has the same list). Since then theme and backlight are one number: theme * LEVELS + backlight (kept.h)
NEAREST = [0, 1, 5, 7, 8, 5, 3, 9]
NTHEMES, LEVELS = 9, 11


def check_bits(version):
    return 9 if version > 7 else 10


def fields(version):
    words = ORDERS[version].split()
    return [(name, int(bits)) for name, bits in zip(words[::2], words[1::2])]


def check(words, version):
    h, bits = 2166136261 ^ version, check_bits(version)
    for i, w in enumerate(words):
        h = (h ^ (w if i else w >> bits)) * 16777619 & 0xFFFFFFFF
    return (h ^ h >> bits ^ h >> 2 * bits ^ h >> 3 * bits) & (1 << bits) - 1


def pack(values, version=NEWEST):
    """{name: value} as the four words"""
    all_, at = 0, check_bits(version)
    for name, bits in fields(version):
        all_ |= (values.get(name, 0) & (1 << bits) - 1) << at
        at += bits
    words = [all_ >> 32 * i & 0xFFFFFFFF for i in range(4)]
    words[0] |= check(words, version)
    return words


def unpack(words):
    """(version, {name: value}), or None if they hold no settings"""
    for version in sorted(ORDERS, reverse=True):
        if words[0] & (1 << check_bits(version)) - 1 == check(words, version):
            all_, at, values = sum(w << 32 * i for i, w in enumerate(words)), check_bits(version), {}
            for name, bits in fields(version):
                values[name] = all_ >> at & (1 << bits) - 1
                at += bits
            return version, values
    return None


def theme(words):
    """The colours of a player, 0 to 8, as kept_theme() of kept.h finds them, but also of orders before that. 0 without settings, or if
    they are the listener's own."""
    version, values = unpack(words) or (NEWEST, {"look": 0})
    look = values.get("look", LEVELS * NEAREST[values.get("theme", 0)])
    return look // LEVELS if look < NTHEMES * LEVELS else 0


def chosen(memory):
    """memory: as for clock.Unit. The colours that this player has, as theme() says"""
    unit = clock.Unit(memory)
    return theme([unit.word(at) for at in REGISTERS])


def short_mark(mark):
    """bt_short() of bt.c: up to version 0.7 the sum had two bits more"""
    return mark & 0xFFF or 1


def device_mark(address):
    """bt_sum() of bt.c: what the player knows its headphones by"""
    h = 2166136261
    for b in address.to_bytes(6, "little"):
        h = (h ^ b) * 16777619 & 0xFFFFFFFF
    return short_mark(h ^ h >> 14 ^ h >> 28)


def renewed(words):
    """What the new system understands, or None if there is nothing to change"""
    found = unpack(words)
    if not found or found[0] >= NEWEST:
        return None
    was, values = dict(fields(found[0])), found[1]
    if "theme" in values:
        values["look"] = NEAREST[values["theme"]] * LEVELS + min(values["backlight"], LEVELS - 1)
    if values.get("device"):
        values["bt_mark"] = device_mark(values["device"])
    elif values.get("bt_mark"):
        values["bt_mark"] = short_mark(values["bt_mark"])
    values["song"] >>= was["song"] - dict(fields(NEWEST))["song"]  # the upper bits of a sum
    values["clock"] = values.get("clock", 0) | 1  # every player began with 24 hours then, and spoke English: am and pm come once (keep.c)
    return pack(values)


def carry_over(memory):
    """memory: as for clock.Unit. Returns whether something was changed."""
    unit = clock.Unit(memory)
    words = renewed([unit.word(at) for at in REGISTERS])
    for at, value in zip(REGISTERS, words or []):
        unit.write(at, value)
    return bool(words) and unit.keep()
