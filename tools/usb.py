"""USB access to the player: finding it, and its mass-storage-style recovery commands."""
import ctypes
import ctypes.util
import errno
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

VENDOR, NORMAL, RECOVERY = 0x10D6, 0x1101, 0x10D6


class Problem(Exception):
    pass


class NoReply(Problem):
    pass


INSTALL = (  # the program that installs, how it is called, and its names for what Nocturne needs
    ("apt-get", "sudo apt-get install", {"libusb": "libusb-1.0-0", "compiler": "gcc libc6-dev", "rar": "libarchive-tools"}),
    ("dnf", "sudo dnf install", {"libusb": "libusb1", "compiler": "gcc", "rar": "bsdtar"}),
    ("pacman", "sudo pacman -S", {"libusb": "libusb", "compiler": "gcc", "rar": "libarchive"}),
    ("zypper", "sudo zypper install", {"libusb": "libusb-1_0-0", "compiler": "gcc", "rar": "bsdtar"}),
)


def how_to_install(*what):
    """What to type to get "libusb", "compiler" or "rar" (a program that opens .rar files)."""
    if sys.platform == "darwin":
        how = [{"libusb": "brew install libusb     (brew comes from https://brew.sh)", "compiler": "xcode-select --install",
                "rar": "brew install libarchive"}[w] for w in what]
    else:
        how = next((f"{call} {' '.join(names[w] for w in what)}" for tool, call, names in INSTALL if shutil.which(tool)), None)
        if not how:
            plain = {"libusb": "libusb 1.0", "compiler": "a C compiler (gcc)", "rar": "bsdtar or unrar"}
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
        self.l.libusb_open_device_with_vid_pid.restype = ctypes.c_void_p
        self.l.libusb_open_device_with_vid_pid.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16]
        for f in ("libusb_close", "libusb_claim_interface", "libusb_release_interface", "libusb_detach_kernel_driver",
                  "libusb_attach_kernel_driver"):
            getattr(self.l, f).argtypes = [ctypes.c_void_p] + ([] if f == "libusb_close" else [ctypes.c_int])
        self.l.libusb_bulk_transfer.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_int,
                                                ctypes.POINTER(ctypes.c_int), ctypes.c_uint]
        if self.l.libusb_init(None):
            raise Problem("USB could not be started.")
        self.h = None

    def open(self, product):
        """False if there is no such player or this user may not use it."""
        try:
            return self.claim(product)
        except BaseException:
            self.close()
            raise

    def claim(self, product):
        self.iface = 0
        self.h = self.l.libusb_open_device_with_vid_pid(None, VENDOR, product)
        if not self.h:
            return False
        # From libusb's cache: in recovery mode the player does not answer this question itself.
        self.l.libusb_get_device.restype = ctypes.c_void_p
        self.l.libusb_get_device.argtypes = [ctypes.c_void_p]
        self.l.libusb_get_config_descriptor.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.POINTER(ctypes.POINTER(Config))]
        self.l.libusb_free_config_descriptor.argtypes = [ctypes.POINTER(Config)]
        cfg = ctypes.POINTER(Config)()
        self.ep_in, self.ep_out = None, None
        if self.l.libusb_get_config_descriptor(self.l.libusb_get_device(self.h), 0, ctypes.byref(cfg)) == 0:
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
        self.l.libusb_detach_kernel_driver(self.h, self.iface)
        r = self.l.libusb_claim_interface(self.h, self.iface)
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

    def jump(self, addr):
        self.command(struct.pack("<BIII3x", 0xCD, 0x20, 0, addr))


def found():
    """'recovery' or 'normal' for every player that is connected"""
    u = Usb()
    get, free = u.l.libusb_get_device_list, u.l.libusb_free_device_list
    lst = ctypes.POINTER(ctypes.c_void_p)()
    get.argtypes, get.restype = [ctypes.c_void_p, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))], ctypes.c_ssize_t
    free.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_int]
    u.l.libusb_get_device_descriptor.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    n, seen = get(None, ctypes.byref(lst)), []
    for i in range(max(n, 0)):
        d = ctypes.create_string_buffer(18)
        u.l.libusb_get_device_descriptor(lst[i], d)
        if struct.unpack_from("<H", d.raw, 8)[0] == VENDOR:
            seen.append({RECOVERY: "recovery", NORMAL: "normal"}.get(struct.unpack_from("<H", d.raw, 10)[0]))
    if n >= 0:
        free(lst, 1)
    return sorted(filter(None, seen), reverse=True)


def plugged():
    """'normal', 'recovery' or None"""
    return (found() or [None])[0]


def wait_for(what, secs):
    end = time.time() + secs
    while time.time() < end:
        if plugged() == what:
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
            r = subprocess.run(["udisksctl", "unmount", "-b", dev], capture_output=True, text=True)
            if r.returncode:
                raise Problem("The player's drive is in use. Close windows and copies that use it, then run the same command again.")
