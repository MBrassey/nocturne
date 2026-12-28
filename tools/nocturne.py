#!/usr/bin/env python3
"""Nocturne for AGPTEK A02-family music players.

  nocturne start [--offline]   get the newest version, then start it on the plugged-in player
  nocturne update              only get the newest version
  nocturne status              show versions and whether a player is plugged in
  nocturne setup               allow this user to talk to the player (Linux, once, asks for the password)

Nocturne runs from the player's memory. Nothing is written to the player's own storage: switching
the player off and on brings back its original system.
"""
import ctypes
import ctypes.util
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

REPO = "MBrassey/nocturne"
ROOT = Path(__file__).resolve().parent.parent
VERSION = (ROOT / "VERSION").read_text().strip()
HOME = Path(os.environ.get("NOCTURNE_HOME", Path.home() / ".local/share/nocturne"))
RULE = "70-mp3-recovery.rules"
VENDOR, NORMAL, RECOVERY = 0x10D6, 0x1101, 0x10D6
IMAGE = ((0x10A000, "os/art/boot.art"), (0x10F600, "os/art/wallpaper.art"), (0x120000, "os/a02os.bin"))
ENTRY = 0x120001


class Problem(Exception):
    pass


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
        for guess in (name, "/opt/homebrew/lib/libusb-1.0.dylib", "/usr/local/lib/libusb-1.0.dylib"):
            try:
                if guess:
                    self.l = ctypes.CDLL(guess)
                    break
            except OSError:
                pass
        else:
            raise Problem("libusb is missing. Install it with your package manager (libusb-1.0-0, libusb or libusb1).")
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
        self.h = self.l.libusb_open_device_with_vid_pid(None, VENDOR, product)
        if not self.h:
            return False
        # From libusb's cache: in recovery mode the player does not answer this question itself.
        self.l.libusb_get_device.restype = ctypes.c_void_p
        self.l.libusb_get_device.argtypes = [ctypes.c_void_p]
        self.l.libusb_get_config_descriptor.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.POINTER(ctypes.POINTER(Config))]
        self.l.libusb_free_config_descriptor.argtypes = [ctypes.POINTER(Config)]
        cfg = ctypes.POINTER(Config)()
        self.iface, self.ep_in, self.ep_out = 0, None, None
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
            raise Problem("The player did not answer as expected. Unplug it, plug it in and try again.")
        self.l.libusb_detach_kernel_driver(self.h, self.iface)
        if self.l.libusb_claim_interface(self.h, self.iface):
            raise Problem("Another program is using the player. Close file windows that show it and try again.")
        return True

    def close(self):
        if self.h:
            self.l.libusb_release_interface(self.h, self.iface)
            self.l.libusb_close(self.h)
            self.h = None

    def bulk(self, ep, data, size=0):
        buf = ctypes.create_string_buffer(data, len(data)) if data is not None else ctypes.create_string_buffer(size)
        done = ctypes.c_int()
        r = self.l.libusb_bulk_transfer(self.h, ep, buf, len(buf), ctypes.byref(done), 3000)
        if r:
            raise Problem(f"The connection to the player broke off (USB error {r}).")
        return buf.raw[:done.value]

    def command(self, cdb, out=None, size=0, status=True):
        """One command: header, data either way, then a 13-byte status."""
        n = len(out) if out is not None else size
        self.bulk(self.ep_out, struct.pack("<4sIIBBB16s", b"USBC", 0, n, 0 if out is not None or not size else 0x80, 0, 16, cdb))
        data = b""
        if out:
            self.bulk(self.ep_out, out)
        while len(data) < size:
            part = self.bulk(self.ep_in, None, 512)
            data += part
            if len(part) < 512:
                break
        rest, data = data[size:], data[:size]
        if status:
            st = rest or self.bulk(self.ep_in, None, 512)
            if len(st) != 13 or st[:4] != b"USBS" or st[12]:
                raise Problem("The player refused a command. Unplug it, plug it in and try again.")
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


def plugged():
    """'normal', 'recovery' or None"""
    u = Usb()
    get, free = u.l.libusb_get_device_list, u.l.libusb_free_device_list
    lst = ctypes.POINTER(ctypes.c_void_p)()
    get.argtypes, get.restype = [ctypes.c_void_p, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))], ctypes.c_ssize_t
    free.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_int]
    u.l.libusb_get_device_descriptor.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    n, found = get(None, ctypes.byref(lst)), set()
    for i in range(max(n, 0)):
        d = ctypes.create_string_buffer(18)
        u.l.libusb_get_device_descriptor(lst[i], d)
        if struct.unpack_from("<H", d.raw, 8)[0] == VENDOR:
            found.add(struct.unpack_from("<H", d.raw, 10)[0])
    if n >= 0:
        free(lst, 1)
    return "recovery" if RECOVERY in found else "normal" if NORMAL in found else None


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
            r = subprocess.run(["udisksctl", "unmount", "-b", dev], capture_output=True, text=True)
            if r.returncode:
                raise Problem("The player's drive is in use. Close windows and copies that use it, then try again.")


def start():
    files = [(addr, (ROOT / f).read_bytes()) for addr, f in IMAGE]
    mode, end = plugged(), time.time() + 15
    if not mode:
        print("Waiting for the player...")
    while not mode and time.time() < end:
        time.sleep(0.5)
        mode = plugged()
    if not mode:
        raise Problem("No player found. Plug it in with a USB data cable and switch it on.")
    if sys.platform.startswith("linux") and not Path("/etc/udev/rules.d", RULE).exists():
        setup()
    if mode == "normal":
        print("Preparing the player...")
        eject()
        u = Usb()
        if not u.open(NORMAL):
            raise Problem("The player could not be opened. Eject its drive, then try again.")
        try:
            u.enter_recovery()
        finally:
            u.close()
        if not wait_for("recovery", 15):
            raise Problem("The player did not switch over. Unplug it, plug it in and try again.")
        time.sleep(0.7)
    u = Usb()
    if not u.open(RECOVERY):
        raise Problem("The player could not be opened. Run 'nocturne setup' once, then plug it in again.")
    try:
        if u.chip() != 0x3051:
            raise Problem("This player has a different chip, so Nocturne will not run on it. Nothing was changed.")
        print(f"Starting Nocturne {VERSION}...")
        for addr, data in files:
            u.write(addr, data)
        u.jump(ENTRY)
    finally:
        u.close()
    time.sleep(8)  # a system that failed to start is restarted by the player's watchdog within 7 s
    if plugged() == "normal":
        raise Problem("Nocturne did not keep running; the player went back to its original system.")
    print("Nocturne is running. You can unplug the player now.\n"
          "Switching the player off and on brings back the original system.")


def setup():
    src = ROOT / "tools" / RULE
    if not sys.platform.startswith("linux") or Path("/etc/udev/rules.d", RULE).exists():
        print("Nothing to set up.")
        return
    print("Allowing access to the player (asks for your password once)...")
    cmd = f"install -m 644 -o root -g root '{src}' /etc/udev/rules.d/{RULE} && udevadm control --reload"
    asker = ["pkexec"] if shutil.which("pkexec") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) else ["sudo"]
    if subprocess.run(asker + ["sh", "-c", cmd]).returncode:
        raise Problem("Access was not set up.")


# ---------- updates ----------

def fetch(url, limit=50_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": "nocturne-updater"})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise Problem("The download is larger than expected.")
    return data


def number(v):
    return tuple(int(x) for x in v.lstrip("v").split("."))


def update():
    """Returns the folder of the newest version."""
    rel = json.loads(fetch(f"https://api.github.com/repos/{REPO}/releases/latest", 1_000_000))
    new = rel["tag_name"].lstrip("v")
    if number(new) <= number(VERSION):
        print(f"Nocturne {VERSION} is the newest version.")
        return ROOT
    print(f"Getting Nocturne {new}...")
    urls = {a["name"]: a["browser_download_url"] for a in rel["assets"]}
    name = f"nocturne-{new}.tar.gz"
    data = fetch(urls[name])
    want = {line.split()[1]: line.split()[0] for line in fetch(urls["SHA256SUMS"], 10_000).decode().splitlines()}
    if hashlib.sha256(data).hexdigest() != want.get(name):
        raise Problem("The download is damaged. Try again later.")
    return unpack(data, new)


def unpack(data, new):
    (HOME / "versions").mkdir(parents=True, exist_ok=True)
    dest = HOME / "versions" / new
    with tempfile.TemporaryDirectory(dir=HOME) as tmp:
        f = Path(tmp, "n.tar.gz")
        f.write_bytes(data)
        with tarfile.open(f) as t:
            for m in t.getmembers():
                p = Path(m.name)
                if p.is_absolute() or ".." in p.parts or not (m.isfile() or m.isdir()):
                    raise Problem("The download has unexpected contents.")
            t.extractall(tmp)
        if dest.exists():
            shutil.rmtree(dest)
        os.replace(Path(tmp, f"nocturne-{new}"), dest)
    link = HOME / "current.new"
    link.unlink(missing_ok=True)
    link.symlink_to(dest)
    os.replace(link, HOME / "current")
    print(f"Nocturne {new} is installed.")
    return dest


def main():
    a = sys.argv[1:]
    try:
        if a[:1] == ["start"]:
            if "--offline" not in a and ROOT.parent.name == "versions":
                try:
                    new = update()
                except (OSError, KeyError, ValueError) as e:
                    print(f"No update check this time ({e.__class__.__name__}); using {VERSION}.")
                    new = ROOT
                if new != ROOT:
                    os.execv(sys.executable, [sys.executable, str(new / "tools/nocturne.py"), "start", "--offline"])
            start()
        elif a == ["update"]:
            update()
        elif a == ["status"]:
            print(f"Nocturne {VERSION}\nPlayer: " + {"normal": "plugged in", "recovery": "plugged in, Nocturne running or in recovery mode",
                                                     None: "not found"}[plugged()])
        elif a == ["setup"]:
            setup()
        elif a[:1] == ["--unpack"]:  # used by install.sh and by tests
            unpack(Path(a[1]).read_bytes(), a[2])
        else:
            sys.exit(__doc__)
    except Problem as e:
        sys.exit(f"Problem: {e}")
    except OSError as e:
        sys.exit(f"Problem: could not reach the internet or a file ({e}).")


if __name__ == "__main__":
    main()
