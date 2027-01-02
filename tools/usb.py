"""USB access to the player: finding it, its mass-storage-style recovery commands, what Nocturne answers while it runs, and its drives."""
import contextlib
import ctypes
import ctypes.util
import errno
import shlex
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import NamedTuple, Optional

VENDOR = 0x10D6
NORMAL, RUNNING, RECOVERY = "normal", "running", "recovery"  # the original system's drive; Nocturne; USB recovery
PRODUCTS = {NORMAL: 0x1101, RUNNING: 0x1101, RECOVERY: 0x10D6}  # mode_of() tells the first two apart

# The command as it works in every terminal, whether the shell looks for programs in that folder or not. Who builds Nocturne may not have it
NOCTURNE = "~/.local/bin/nocturne"
if not Path(NOCTURNE).expanduser().exists():
    NOCTURNE = f"python3 {shlex.quote(str(Path(__file__).resolve().with_name('nocturne.py')))}"

NO_ACCESS = (f"This computer does not let you use the player. Run '{NOCTURNE} setup', pull the cable out and plug it in again, "
             "then run the same command again.")
# A few songs need the processor at a speed at which USB is off (os/src/speed.c). From here that looks the same as no player.
NOBODY = ("No Nocturne is running on a player at this computer. If a song is playing, stop it, wait ten seconds, "
          "then run the same command again.")


class Problem(Exception):
    pass


class NoReply(Problem):
    pass


class Refused(Problem):
    pass


# The program that installs, what a person types for that, the same without a question, and its names for what Nocturne needs. None of them takes anything away
APT = "apt-get -y --no-remove -o DPkg::Lock::Timeout=120 install {0}"
INSTALL = (
    ("apt-get", "sudo apt-get install", f"export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a; {APT} || {{{{ apt-get update; {APT}; }}}}",
     {"libusb": "libusb-1.0-0", "compiler": "gcc libc6-dev", "rar": "libarchive-tools", "ffmpeg": "ffmpeg"}),
    ("dnf", "sudo dnf install", "dnf -y install {0}", {"libusb": "libusb1", "compiler": "gcc", "rar": "bsdtar", "ffmpeg": "ffmpeg-free"}),
    ("pacman", "sudo pacman -S", "pacman -S --needed --noconfirm {0}", {"libusb": "libusb", "compiler": "gcc", "rar": "libarchive", "ffmpeg": "ffmpeg"}),
    ("zypper", "sudo zypper install", "zypper --non-interactive install {0}", {"libusb": "libusb-1_0-0", "compiler": "gcc", "rar": "bsdtar", "ffmpeg": "ffmpeg"}),
)


def installer(*what):
    """How a computer with Linux gets these: the names of the programs there, and what the administrator has to run. Both are empty if that is not known"""
    for tool, _, run, names in INSTALL:
        if what and sys.platform.startswith("linux") and shutil.which(tool):
            those = " ".join(names[w] for w in what)
            return those, run.format(those)
    return "", ""


def how_to_install(*what):
    """What to type to get "libusb", "compiler", "rar" (a program that opens .rar files) or "ffmpeg"."""
    if sys.platform == "darwin":
        how = [{"libusb": "brew install libusb     (brew comes from https://brew.sh)", "compiler": "xcode-select --install",
                "rar": "brew install libarchive", "ffmpeg": "brew install ffmpeg     (brew comes from https://brew.sh)"}[w] for w in what]
    else:
        how = next((f"{call} {' '.join(names[w] for w in what)}" for tool, call, _, names in INSTALL if shutil.which(tool)), None)
        if not how:
            plain = {"libusb": "libusb 1.0", "compiler": "a C compiler (gcc)", "rar": "bsdtar or unrar", "ffmpeg": "ffmpeg (from https://ffmpeg.org)"}
            return f"Something is missing on this computer. Install {', '.join(plain[w] for w in what)}, then try again."
        how = [how]
    return "Something is missing on this computer. Type this, then try again:\n  " + "\n  ".join(how)


def reason(e):
    """Why something ended, for the person at the computer."""
    if isinstance(e, KeyboardInterrupt):
        return "Stopped."
    if isinstance(e, OSError):
        if e.errno in (errno.ENOSPC, errno.EDQUOT):
            return "This computer's disk is full. Make room on it first."
        return f"A file or program on this computer could not be used ({e})."
    return str(e)


# ---------- USB ----------

u8, ptr = ctypes.c_uint8, ctypes.POINTER


class Endpoint(ctypes.Structure):  # these four follow libusb.h
    _fields_ = [("length", u8), ("type", u8), ("address", u8), ("attributes", u8), ("max_packet", ctypes.c_uint16),
                ("interval", u8), ("refresh", u8), ("synch", u8), ("extra", ctypes.c_void_p), ("extra_length", ctypes.c_int)]


class Alt(ctypes.Structure):
    _fields_ = [("length", u8), ("type", u8), ("number", u8), ("setting", u8), ("endpoints", u8), ("cls", u8), ("sub", u8),
                ("protocol", u8), ("name", u8), ("endpoint", ptr(Endpoint)), ("extra", ctypes.c_void_p), ("extra_length", ctypes.c_int)]


class Interface(ctypes.Structure):
    _fields_ = [("alt", ptr(Alt)), ("alts", ctypes.c_int)]


class Config(ctypes.Structure):
    _fields_ = [("length", u8), ("type", u8), ("total", ctypes.c_uint16), ("interfaces", u8), ("value", u8), ("name", u8),
                ("attributes", u8), ("power", u8), ("interface", ptr(Interface)), ("extra", ctypes.c_void_p), ("extra_length", ctypes.c_int)]


class Usb:
    """The few libusb calls needed, and the player's mass-storage-style command format."""
    drives = False  # True: of a Nocturne that runs, its drives, not only its answers
    held = False  # True: nothing may restart the player now (flash.Job.write_copy())
    MOST = 4096  # bytes that call() takes for an answer

    def __init__(self):
        name = ctypes.util.find_library("usb-1.0")
        for guess in (name, "libusb-1.0.so.0", "/opt/homebrew/lib/libusb-1.0.dylib", "/usr/local/lib/libusb-1.0.dylib"):
            try:
                if guess:
                    self.l = ctypes.CDLL(guess)
                    break
            except OSError:
                pass
        else:
            raise Problem(how_to_install("libusb"))
        self.l.libusb_get_device.restype = ctypes.c_void_p
        for f in ("libusb_get_device", "libusb_get_device_speed", "libusb_reset_device"):  # undeclared, a pointer would lose its upper half
            getattr(self.l, f).argtypes = [ctypes.c_void_p]
        self.l.libusb_open.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        self.l.libusb_get_device_descriptor.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        self.l.libusb_control_transfer.argtypes = [ctypes.c_void_p, u8, u8, ctypes.c_uint16, ctypes.c_uint16, ctypes.c_char_p, ctypes.c_uint16, ctypes.c_uint]
        for f in ("libusb_close", "libusb_claim_interface", "libusb_release_interface", "libusb_detach_kernel_driver",
                  "libusb_attach_kernel_driver"):
            getattr(self.l, f).argtypes = [ctypes.c_void_p] + ([] if f == "libusb_close" else [ctypes.c_int])
        self.l.libusb_bulk_transfer.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_int,
                                                ctypes.POINTER(ctypes.c_int), ctypes.c_uint]
        if self.l.libusb_init(None):
            raise Problem("USB could not be started.")
        self.h = None

    def each(self):
        """Every player at this computer: its mode, its descriptor, and libusb's device, which is valid until the next one."""
        get, free = self.l.libusb_get_device_list, self.l.libusb_free_device_list
        get.argtypes, get.restype = [ctypes.c_void_p, ptr(ptr(ctypes.c_void_p))], ctypes.c_ssize_t
        free.argtypes = [ptr(ctypes.c_void_p), ctypes.c_int]
        lst = ptr(ctypes.c_void_p)()
        n = get(None, ctypes.byref(lst))
        try:
            for i in range(max(n, 0)):
                d = ctypes.create_string_buffer(18)
                self.l.libusb_get_device_descriptor(lst[i], d)
                if mode_of(d.raw):
                    yield mode_of(d.raw), d.raw, lst[i]
        finally:
            if n >= 0:
                free(lst, 1)

    def open(self, mode):
        """False if there is no such player or this user may not use it."""
        try:
            return self.claim(mode)
        except BaseException:
            self.close()
            raise

    def claim(self, mode):
        self.iface, self.h = 0, None
        for m, _, dev in self.each():
            h = ctypes.c_void_p()
            if m == mode and self.l.libusb_open(dev, ctypes.byref(h)) == 0:
                self.h = h.value
                break
        if not self.h:
            return False
        dev = self.l.libusb_get_device(self.h)
        Usb.last = number(self.l, dev)
        if mode == RUNNING and not self.drives:  # there is nothing to claim, also while it shows its drives: the system keeps those
            return True
        # From libusb's cache: in recovery mode the player does not answer this question itself.
        self.l.libusb_get_config_descriptor.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.POINTER(ctypes.POINTER(Config))]
        self.l.libusb_free_config_descriptor.argtypes = [ctypes.POINTER(Config)]
        cfg = ctypes.POINTER(Config)()
        self.ep_in, self.ep_out = None, None
        if self.l.libusb_get_config_descriptor(dev, 0, ctypes.byref(cfg)) == 0:
            for k in range(cfg.contents.interfaces):
                alt = cfg.contents.interface[k].alt[0]
                for e in alt.endpoint[:alt.endpoints]:
                    if e.attributes & 3 == 2:
                        self.iface = alt.number
                        if e.address & 0x80:
                            self.ep_in = e.address
                        else:
                            self.ep_out = e.address
            self.l.libusb_free_config_descriptor(cfg)
        if self.ep_in is None or self.ep_out is None:
            raise Problem("The player did not answer as expected. Unplug it, plug it in and run the same command again.")
        for _ in range(12):
            self.l.libusb_detach_kernel_driver(self.h, self.iface)
            r = self.l.libusb_claim_interface(self.h, self.iface)
            if r != -6:
                break
            time.sleep(0.25)  # the computer's own driver may be taking the player in this very moment, and lets go of it the next time
        if r == -6:
            raise Problem("Another program is using the player. Close file windows and music programs that show it, then run the same command again.")
        if r == -3:  # expected on macOS while its own driver holds the player
            raise Problem("This computer does not let go of the player's drive. Use a computer with Linux if you can.")
        if r:
            raise Problem(f"The connection to the player broke off (USB error {r}).")
        return True

    def close(self):
        if self.h:
            self.l.libusb_release_interface(self.h, self.iface)
            self.l.libusb_close(self.h)
            self.h = None

    timeout = 3000
    last = None  # the number of the player that was opened last

    def control(self, kind, request, value=0, index=0, size=0):
        """A request to the player itself. size: how many bytes to read at most"""
        buf = ctypes.create_string_buffer(max(size, 1))
        r = self.l.libusb_control_transfer(self.h, kind, request, value, index, buf, size, self.timeout)
        if r == -9:
            raise Refused("The player refused a request.")
        if r < 0:
            raise NoReply(f"The connection to the player broke off (USB error {r}).")
        return buf.raw[:r]

    def bulk(self, ep, data, size=0):
        buf = ctypes.create_string_buffer(data, len(data)) if data is not None else ctypes.create_string_buffer(size)
        done = ctypes.c_int()
        r = self.l.libusb_bulk_transfer(self.h, ep, buf, len(buf), ctypes.byref(done), self.timeout)
        if r or data is not None and done.value != len(data):
            raise NoReply(f"The connection to the player broke off (USB error {r}).")
        return buf.raw[:done.value]

    def command(self, cdb, out=None, size=0, status=True):
        """One command: header, data either way, then a 13-byte status."""
        n = len(out) if out is not None else size
        self.bulk(self.ep_out, struct.pack("<4sIIBBB16s", b"USBC", 0, n, 0 if out is not None or not size else 0x80, 0, 16, cdb))
        data = b""
        if out:
            self.bulk(self.ep_out, out)
        while len(data) < size:
            ask = (size - len(data) + 13 + 511) // 512 * 512
            part = self.bulk(self.ep_in, None, ask)
            data += part
            if len(part) < ask:
                break
        rest, data = data[size:], data[:size]
        if status:
            st = rest or self.bulk(self.ep_in, None, 512)
            if len(st) != 13 or st[:4] != b"USBS" or st[12]:
                raise Problem("The player refused a command.")
        return data

    def enter_recovery(self):
        if self.command(struct.pack("<B6xB8x", 0xCC, 11), size=11) != b"ACTIONSUSBD":
            raise Problem("This does not look like a supported player.")
        self.command(struct.pack("<BB5xB8x", 0xCB, 0x21, 2), size=2)

    def chip(self):
        d = self.command(struct.pack("<B6xB8x", 0xCC, 18), size=18)
        return d[7] << 8 | d[8] if d[:7] == b"\0CADFUD" else 0

    def write(self, addr, data):
        for i in range(0, len(data), 512):
            part = data[i:i + 512]
            self.command(struct.pack("<BIII3x", 0xCD, 0x13, len(part), addr + i), out=part)

    def ask(self, cmd, count, addr, **data):
        """The other commands of the maker's loader"""
        got = self.command(struct.pack("<BIII3x", 0xCD, cmd, count, addr), **data)
        if len(got) != data.get("size", 0):
            raise Problem("The player's answer was cut short.")
        return got

    def call(self, addr):
        """Runs a program there. Returns what it has to say."""
        self.ask(0x21, 0, addr)
        n = struct.unpack("<I", self.ask(0x22, 4, 0, size=4))[0]
        if not 0 < n <= self.MOST:
            raise Problem("The player's answer makes no sense.")
        return self.ask(0x23, n, 0, size=n)

    def reset(self):
        """USB starts afresh, as if the cable had been out for a moment."""
        self.l.libusb_reset_device(self.h)

    def jump(self, addr):
        """Starts a program. It may switch USB off before the answer has come."""
        try:
            self.command(struct.pack("<BIII3x", 0xCD, 0x20, 0, addr))
        except NoReply:
            pass


class Running(Usb):
    """Nocturne while it runs. It can be looked into, its buttons can be pressed, and it can be sent to USB recovery, whatever it is
    doing (os/src/usbdev.h). open(RUNNING) comes first."""
    KEYS = "next prev m down back play power volup voldn fwd rwd hold long".split()  # KEY_* in os/src/keys.h, from 1 on
    STATE, BEAT, WISH = 0x102000, 1, 19  # struct tele in os/src/shell/shell.h; how often it was renewed; what has become of recover()
    SAID_NO, ASKED = 1, 8  # USB_* in os/src/usbdev.h, in the second byte of the wish
    EVENTS, EVENTS_MARK, ROWS = 0x12F000, 0x4E4F4345, 48  # struct room in os/src/usbdisk.c
    NOT_NOW = {2: "An alarm rings on the player. Switch it off there, then run the same command again.",
               3: "Something is being recorded on the player. End that there, then run the same command again.",
               4: "The player is busy just now. Wait until it is done, then run the same command again."}

    def peek(self, addr, size):
        out = b""
        while len(out) < size:
            at = addr + len(out)
            out += self.control(0xC0, 0x52, at & 0xFFFF, at >> 16, min(512, size - len(out)))
        return out

    def words(self, addr, n):
        return struct.unpack(f"<{n}I", self.peek(addr, 4 * n))

    def key(self, name):
        for last in [False] * 100 + [True]:
            try:
                return self.control(0x40, 0x4B, self.KEYS.index(name) + 1)
            except Refused:  # the one before has not been seen yet
                if last:
                    raise
                time.sleep(0.01)

    def recover(self, at_once=False):
        """Returns a function that tells whether somebody at the player has said no since."""
        self.control(0x40, 0x47, 0x4F4E, 0x5452 | at_once)
        asked = self.words(self.STATE, 2)[self.BEAT]

        def refused():
            w = self.words(self.STATE, self.WISH + 1)
            return w[self.BEAT] != asked and w[self.WISH] >> 8 & 255 == self.SAID_NO
        return refused

    def troubles(self):
        """Since it shows its drives: how often its DMA had to be freed of an answer that nobody wanted any more, and how often it told the computer
        to say something once more, as it came just when a program had given up on a request, and may have been something old"""
        mark, _, freed, refused = self.words(self.EVENTS, 4)
        return (freed, refused) if mark == self.EVENTS_MARK else (0, 0)

    def happened(self):
        """The last events at its drives, a line for each, or nothing. For whoever looks for a mistake: note() in os/src/usbdisk.c"""
        mark, there = self.words(self.EVENTS, 2)  # it notes that, too, so the last line has the registers of now
        if mark != self.EVENTS_MARK:
            return []
        w = self.words(self.EVENTS + 16, 16 * min(there, self.ROWS))
        first = max(self.words(self.EVENTS + 4, 1)[0] - self.ROWS, 0)  # those before it may have been replaced meanwhile
        rows = [w[16 * (i % self.ROWS):][:16] for i in range(first, there)]
        what = {"0": "to the computer from {0:#x}", "1": "from the computer to {0:#x}", "2": "to the computer: over, of {0}", "3": "from the computer: over, of {0}",
                "a": "request {0:08x}", "b": "off and on again after {0} ms", "u": "set up for packets of {0}", "x": "all is stopped", "s": "status {0:#x}", "c": "{0} bytes came:",
                "f": "the DMA is freed, time {0}", "n": "the computer is to begin again, time {0}"}
        names = ("DMA_DONE to from FIFO0 FIFO1 FIFO2 WHAT1 CX EP_IN EP_OUT control WHAT0 WHAT2".split(),
                 "control WHAT0 WHAT2 CTL ADDR TEST LINE EP_FIFO EP_FIFO2 FIFO_EP FIFO_HOW LPM DMA_ON".split())
        out = []
        for r in rows:
            kind = chr(r[1] & 127)
            more = struct.pack("<13I", *r[3:])[:r[2]].hex(" ", -4) if kind == "c" else " ".join(f"{n}={x:x}" for n, x in zip(names[kind == "u"], r[3:]))
            out.append(f"{((r[0] - rows[-1][0] + 2**31) % 2**32 - 2**31) / 96:10.0f} us  {what.get(kind, '?').format(r[2]):34} {more}")
        return out

    def show_drives(self, on):
        """Asks the player to show its drives, or to go back. Returns a function that says why it does not, or None."""
        self.control(0x40, 0x44, int(on))
        asked = self.words(self.STATE, 2)[self.BEAT]

        def why_not():
            w = self.words(self.STATE, self.WISH + 1)
            return self.NOT_NOW.get(w[self.WISH] >> 8 & 255) if w[self.BEAT] != asked else None
        return why_not


def mode_of(descriptor):
    """What a device is by its descriptor: one of the three modes, or None if it is no player"""
    kind, (vendor, product, version) = descriptor[4], struct.unpack_from("<3H", descriptor, 8)
    if vendor != VENDOR or product not in PRODUCTS.values():
        return None
    # While Nocturne shows its drives (os/src/usbdisk.c) it has the class of the original system, but its own version: that one says 1.00.
    return RECOVERY if product == PRODUCTS[RECOVERY] else RUNNING if kind == 0xFF or version >= 0x900 else NORMAL


def number(l, dev):
    """Bus and address. A player that was away for a moment comes back with another one."""
    l.libusb_get_bus_number.argtypes = l.libusb_get_device_address.argtypes = [ctypes.c_void_p]
    return l.libusb_get_bus_number(dev), l.libusb_get_device_address(dev)


def version():
    """Of the Nocturne that runs on the player. Everybody may ask for it."""
    return next((f"{d[13] >> 4}.{d[13] & 15}.{d[12]}" for mode, d, _ in Usb().each() if mode == RUNNING), "")


def told(m):
    """What the boot loader has told the system that it started: struct booted in os/src/update.h, with versions as text. None if it was
    started otherwise. m: something with words(), as Running has it"""
    at, other, *versions, asked, looked = m.words(0x137D80, 6)
    installed, given_up = (f"{v >> 16}.{v >> 8 & 255}.{v & 255}" if v else "" for v in versions)
    return (at, installed, given_up, asked, looked) if other == at ^ 0xFFFFFFFF else None


def connected():
    """{its number: its mode} for every player"""
    u = Usb()
    return {number(u.l, dev): mode for mode, _, dev in u.each()}


def found():
    return sorted(connected().values(), key=(RECOVERY, RUNNING, NORMAL).index)


def plugged():
    """The mode of the player, or None"""
    return (found() or [None])[0]


def wait_for(secs, *modes):
    end = time.time() + secs
    while time.time() < end:
        if plugged() in modes:
            return True
        time.sleep(0.3)
    return False


def eject():
    """Unmount the player's drives so nothing half-written is lost (Linux)."""
    if not sys.platform.startswith("linux"):
        return
    for line in Path("/proc/mounts").read_text().splitlines():
        dev = line.split()[0]
        if not dev.startswith("/dev/sd"):
            continue
        node = Path("/sys/class/block", dev[5:]).resolve()
        if any((p / "idVendor").exists() and (p / "idVendor").read_text().strip() == "10d6" for p in node.parents):
            if not shutil.which("udisksctl"):
                raise Problem("Eject the player's drive in the file window first, but leave the cable connected. Then run the same command again.")
            r = subprocess.run(["udisksctl", "unmount", "--no-user-interaction", "-b", dev], stdin=subprocess.DEVNULL, capture_output=True, text=True)
            if r.returncode:
                raise Problem("The player's drive is in use. Close windows and copies that use it, then run the same command again.")


# ---------- the drives of a Nocturne that runs: "Copy files" (os/src/usbapp.c), without a hand at the player ----------

class Drive(NamedTuple):
    """One of its storages, while it shows them to this computer"""
    name: str  # "storage": the built-in one, or "card"
    device: Optional[str]  # "/dev/sdb". The rest is only known with Linux, too
    size: Optional[int]  # in bytes
    block: Optional[int]  # the least that can be written, in bytes
    writable: Optional[bool]


def shows():
    """0: there is no Nocturne, 1: one runs, 2: it shows its drives"""
    return max((1 if d[4] else 2 for mode, d, _ in Usb().each() if mode == RUNNING), default=0)


def system_drives():
    """The drives as this system has them, or None as long as it is still looking at them. Without Linux it is not known what there is."""
    if not sys.platform.startswith("linux"):
        return [Drive(name, None, None, None, None) for name in ("storage", "card")]
    for d in Path("/sys/bus/usb/devices").glob("*-*"):
        try:
            if (d / "idVendor").read_text().strip() != f"{VENDOR:04x}" or int((d / "bcdDevice").read_text(), 16) < 0x900:
                continue  # not those of the original system
            found = {}
            for b in d.glob("*/host*/target*/*/block/*"):
                look = lambda name: int((b / name).read_text())
                found[int(b.parent.parent.name.rsplit(":", 1)[1])] = look("size") * 512, look("queue/logical_block_size"), not look("ro"), f"/dev/{b.name}"
            if len(found) == 2:
                return [Drive(name, *(found[n][i] for i in (3, 0, 1, 2))) for n, name in enumerate(("storage", "card")) if found[n][0]]
        except (OSError, ValueError, KeyError):  # it has just gone
            pass
    return None


def show(on, secs=40):
    """Returns when the player shows its drives, or no longer does."""
    u, seen, end = Running(), time.time(), time.time() + secs
    why_not, asked, tries, shut = None, 0, 0, 0
    try:
        while True:
            there, now = shows(), time.time()
            if there == 1 + on:
                return
            seen = now if there else seen
            if now - seen > (15 if tries else 3):  # it may have to start first
                if not on:
                    return
                raise Problem(NOBODY)
            if now > end or tries > 4:
                raise Problem("The player does not show its drives. Look at its display, then run the same command again." if on else
                              "The player did not go back to its menus. Unplug it: everything is saved.")
            try:
                if u.h and now - asked < 5:
                    no = on and why_not()
                    if no:
                        raise Problem(no)
                elif u.h or u.open(RUNNING):  # once more also after a start, or if it was too busy to notice
                    why_not, asked, tries = u.show_drives(on), now, tries + 1
                elif there:
                    shut += 1
                    if shut > 20:
                        raise Problem(NO_ACCESS)
            except Refused:
                raise Problem(f"The Nocturne on the player is too old for this. Update it with '{NOCTURNE} install'.") from None
            except NoReply:  # it is on its way
                u.close()
            time.sleep(0.2)
    finally:
        u.close()


@contextlib.contextmanager
def drives():
    """The player shows its storages to this computer as long as the block lasts, and is where it was afterwards. Gives a list of Drive.
    What the block mounts it also unmounts: what is still mounted then is unmounted here, and if it is in use the player stays as it is.
    Between two uses of a drive no more than 25 seconds may go by without anything being mounted: then the player goes back by itself."""
    show(True)
    try:
        end = time.time() + 20
        while system_drives() is None:
            if time.time() > end:
                raise Problem("This computer does not find the player's drives. Unplug the player, plug it in and run the same command again.")
            time.sleep(0.2)
        yield system_drives() or []
    finally:
        if shows() == 2:
            eject()
            show(False)
