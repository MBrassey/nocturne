#!/usr/bin/env python3
"""Run the player's new system from RAM and talk to it over USB. Never touches the player's storage.

  player.py recovery        restart the player from normal mode into USB recovery
  player.py info            ask the chip who it is (straight after recovery)
  player.py loader          load the RAM helper (needed once, before everything below)
  player.py peek ADDR [N]   read N 32-bit words
  player.py poke ADDR VAL   write one 32-bit word
  player.py ramtest ADDR N  write/read back N bytes of RAM
  player.py run FILE        load FILE at 0x120000 and start it
  player.py status          live state of the running system
  player.py watch [SECS]    print the state whenever keys, screen or Bluetooth change
  player.py key NAME...     press keys: next prev m down back play power volup voldn
  player.py stock           restart into the original system
  player.py soak on|off     endurance test: play on and on (choose a song first)
  player.py report          health record of this run and of the one before the last restart
"""
import os
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TOOL = Path(__file__).resolve().parent / "actions_flash"
STATE = 0x102000
KEYS = "next prev m down back play power volup voldn".split()
CRASH = [f"crash_{n}" for n in "exception r0 r1 r2 r3 r12 lr pc psr cfsr hfsr addr irqs sp".split()]
FIELDS = ("magic beat cmd ladder gpio1 pmukey screen sel nent last_key keys mount sectors sd_retries sd_errors "
          "underruns timeouts have_vol battery usb ms raw0 raw1 poke_addr poke_val bt_state bt_ndev bt_cur bt_abs "
          "bt0 bt1 bt2 bt3 bt4 bt5 bt6 bt7 playing secs").split() + CRASH


def tool(*args, dev="10d6:10d6", wait=5):
    r = subprocess.run([str(TOOL / "actions_dump"), "--id", dev, "--wait", str(wait), "chip", "2157", "timeout", "3000", *map(str, args)],
                       capture_output=True, text=True, timeout=60)
    if r.returncode:
        sys.exit((r.stdout + r.stderr).strip() or "USB tool failed")
    return r.stdout + r.stderr


def peek(addr, n):
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "m")
        tool("read_mem", hex(addr), n, f)
        return Path(f).read_bytes()


def poke(addr, data):
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "m")
        Path(f).write_bytes(data)
        tool("write_mem", hex(addr), 0, 0, f)


def state():
    s = dict(zip(FIELDS, struct.unpack(f"<{len(FIELDS)}I", peek(STATE, 4 * len(FIELDS)))))
    if s["magic"] != 0x4E4F4354:
        sys.exit("the new system is not running")
    return s


def show(s):
    skip = ("magic", "cmd", "raw0", "raw1", "poke_addr", "poke_val")
    print("  ".join(f"{k}={v:#x}" if k in ("gpio1", "pmukey") or k.startswith("bt") and k[2:].isdigit() else f"{k}={v}"
                    for k, v in s.items() if k not in skip and k not in CRASH), flush=True)
    if s["crash_exception"]:
        print("CRASHED: " + "  ".join(f"{k[6:]}={s[k]:#x}" for k in CRASH), flush=True)


RECORD = 0x137E00  # struct record, os/src/crash.h; it survives a restart, so it can also be read in USB recovery
HOW = ["still running, or ended without notice (watchdog, power loss)", "switched off", "original system chosen",
       "USB recovery chosen", "Back held for 8 s", "crashed"]
PHASE = "starting|menus|reading a file|decoding|waiting for the sound|drawing|buttons|card transfer".split("|")


def report(title, raw):
    v = struct.unpack("<30I", raw[:120])
    if v[0] != 0x4E4F4352:
        print(f"{title}: no record")
        return
    name = lambda t, i: t[i] if i < len(t) else hex(i)
    print(f"{title}: {name(HOW, v[1])}, after {v[4] / 1000:.0f} s")
    if v[17]:
        print("  the power was lost; this is what was last saved on the card")
    print(f"  last doing: {name(PHASE, v[2])}; last watchdog feed from {v[3]:#x} (arm-none-eabi-addr2line -fe os/a02os.elf)")
    print(f"  longest time between feeds {v[5] / 96000:.1f} ms; stack never used {v[11]} bytes; endurance test {'on' if v[15] else 'off'}")
    print(f"  lowest readings: buttons at rest {v[6]}, battery {v[7]}; battery at the end {v[16]}")
    print(f"  button readings too short for a finger: {v[8]}" + (f", lowest {v[9]} with battery {v[10]}" if v[8] else ""))
    print(f"  sound gaps {v[12]}, sound stalls {v[13]}, card errors {v[14]}")
    if v[1] == 5:
        print("  " + "  ".join(f"{n}={x:#x}" for n, x in zip("exception r0 r1 r2 r3 r12 lr pc psr cfsr hfsr addr".split(), v[18:30])))


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        sys.exit(__doc__)
    c, a = a[0], a[1:]
    if c == "recovery":
        print(tool("adfu_reboot", dev="10d6:1101"))
    elif c == "info":
        print(tool("adfu_info", wait=15))
    elif c == "loader":
        print(tool("simple_switch", "0x118000", TOOL / "payload_arm/adfus.bin"))
    elif c == "peek":
        addr, n = int(a[0], 0), int(a[1], 0) if len(a) > 1 else 1
        for i, w in enumerate(struct.unpack(f"<{n}I", peek(addr, 4 * n))):
            print(f"{addr + 4 * i:08x}: {w:08x}")
    elif c == "poke":
        poke(int(a[0], 0), struct.pack("<I", int(a[1], 0)))
    elif c == "ramtest":
        addr, n = int(a[0], 0), int(a[1], 0)
        old, new = peek(addr, n), os.urandom(n)
        poke(addr, new)
        print("ok" if peek(addr, n) == new else "FAILED: not plain RAM")
        poke(addr, old)
    elif c == "run":
        art = Path(__file__).resolve().parent.parent / "os/art"
        extra = []
        for addr, name in (("0x10A000", "boot.art"), ("0x10F600", "wallpaper.art")):
            if (art / name).exists():
                extra += ["write_mem", addr, 0, 0, art / name]
        print(tool(*extra, "write_mem", "0x120000", 0, 0, Path(a[0]).resolve(), "switch", "0x120001"))
    elif c == "status":
        show(state())
    elif c == "watch":
        end, last = time.time() + float(a[0] if a else 30), None
        while time.time() < end:
            s = state()
            key = [s[k] for k in ("screen", "sel", "keys", "ladder", "gpio1", "pmukey", "bt_state", "bt_ndev", "playing", "mount")]
            if key != last:
                show(s)
                last = key
            time.sleep(0.05)
    elif c == "key":
        for k in a:
            poke(STATE + 8, struct.pack("<I", KEYS.index(k) + 1))
            time.sleep(0.3)
        show(state())
    elif c == "stock":
        poke(STATE + 8, struct.pack("<I", 0x5706))
    elif c == "soak" and a in (["on"], ["off"]):
        poke(STATE + 8, struct.pack("<I", 0x50A1 if a == ["on"] else 0x50A0))
    elif c == "report":
        data = peek(RECORD, 0x100)
        for title, at in (("this run", 0), ("run before the restart", 0x80)):
            report(title, data[at:at + 0x80])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
