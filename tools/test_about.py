#!/usr/bin/env python3
"""How long the page This player (os/src/aboutapp.c) and the pictures that turn beside the rows of System (os/src/orbit.c) take to draw: the player's own code
in an emulator. The page is drawn beside a song, which must not notice it. Needs the unicorn package and arm-none-eabi-nm."""
import struct
import sys

from test_motion import ROOT, SYMBOLS, System, own_names

KEY_DOWN, STUB = 4, 0x13E000
BODY, RING, WORDS, ALL = (42, 44), (14, 100), (111, 33), (0, 160)  # drawn 20 times a second; as often, but only while something moves there; twice a second; seldom
bad = 0


def says(what, took, most, stack, room=1300):
    global bad
    good = took < most * 96000 and stack < room
    bad += not good
    print("PASS" if good else "FAIL", f"{what}: {took / 96000:.1f} ms at 96 MHz (at most {most}), stack: {stack} bytes")


def paints(s, scene, box):
    s.run("gfx_paint", scene, *box)  # letters are read once
    return s.run("gfx_paint", scene, *box)[1:]


def page():
    s = System(True, "aboutapp", "app_about")
    own = own_names("aboutapp")
    for name in ("app_say", "wdt_feed", "lcd_blit"):
        s.put_instead(name, lambda: 0)
    s.write(SYMBOLS["T"], struct.pack("<I", SYMBOLS["themes"]))
    s.write(SYMBOLS["battery_now"], bytes([8]))
    s.run(s.app["open"])
    for step in range(60):
        s.cycles += 96000 * 50
        if step == 30:
            s.run(s.app["key"], KEY_DOWN)
        took, stack = s.run(s.app["tick"])[1:]
    says("This player: what it works out for a picture", took, 1, stack)
    s.write(own["seen"], struct.pack("<5I", 819, 300, 700, 1024, 1024))
    s.write(own["hint"], struct.pack("<I", 16))  # as in the first two seconds
    for what, box, most in ("the body", BODY, 9), ("the ring as well", RING, 18), ("the words", WORDS, 4), ("all of it", ALL, 24):
        took, stack = paints(s, s.app["scene"], box)
        says(f"This player: {what}", took, most, stack)


def rows():
    """row_art(which, y, size, spin), called by a few instructions, as a scene is given nothing"""
    s = System(True, "aboutapp", "app_about")
    s.put_instead("lcd_blit", lambda: 0)
    s.write(SYMBOLS["T"], struct.pack("<I", SYMBOLS["themes"]))
    s.write(SYMBOLS["disk_ahead"], (ROOT / "os/parts/figure.bin").read_bytes())
    for which, name in enumerate(("the globe", "the player", "other systems")):
        scene = STUB + 32 * which | 1  # movs r0..r3; lsls r3, #7: turned by 54 degrees; ldr r12; bx r12
        s.write(scene - 1, struct.pack("<8HI", 0x2000 | which, 0x2100 | 110, 0x2200 | 28, 0x2300 | 77, 0x01DB, 0xF8DF, 0xC004, 0x4760, SYMBOLS["row_art"] | 1))
        took, stack = paints(s, scene, (90, 40))
        says(f"a row of System: {name}", took, 5, stack)


if __name__ == "__main__":
    page()
    rows()
    sys.exit(bad > 0)
