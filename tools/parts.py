"""The maker's own files that permanent installation needs, prepared on this computer.

They belong to the maker, so they are not part of Nocturne: the official update is downloaded from the maker's
site, unpacked and decoded here, and every result is compared with a known SHA-256 before it is used.
Decoding uses Rockbox's firmware tool (GPL), which is downloaded as source and compiled here.
Layout of the firmware database and of the driver settings: A02-OS project (MIT), tools/flash."""
import hashlib
import http.client
import os
import shutil
import sqlite3
import ssl
import struct
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from usb import how_to_install

PACKAGE = "https://www.hommiehk.com/mbt-image/Download/AGPTEK_A02XT_A02PLT(20250709).rar"
SOURCES = (PACKAGE, "https://web.archive.org/web/2025id_/" + PACKAGE)
PACKAGE_SHA = "0cdc0e56b75f88b463e78a5430a066c044e614855e4b2eb564e099304af61272"
MEMBER = "AGPTEK-A02XT_A02PLT(20250709)"
MEMBER_SHA = "a25aa61fcbcc48294c37b7350fa3cb2a39a398c98caec21f6f6cc545e9ffdbb0"
DATABASE_SHA = "23aae3535a1846a14f788f68252f3c67d5ae565550d1ddf636e56d99b35c00c9"
ROCKBOX = "https://raw.githubusercontent.com/Rockbox/rockbox/01195fb32263ae82feac92ba58f836f60d620e59/utils/atj2137/atjboottool/"
ROCKBOX_SHA = {
    "fwu.c": "d1b2289c1df69fab7d29f16282f975955b82cfe34bc089230acb5653773183e1",
    "fwu.h": "71b97c94876801f277578c29f0ab111f6e6221deb834124d588a6092de4c98a7",
    "misc.c": "5bf7447456f4af7053deb8072eb0da5659c56fa11c1745eb0f51a23d6e760d00",
    "misc.h": "28e664d4b16a3c492ad43fb51a882e69601206c03b2d307d6c8ea347d5094489",
    "atj_tables.c": "f29a31197162ab34bc1d6b40bf58f96b51d45fa260cfda086cf92cdda01717a0",
    "atj_tables.h": "f6a89935d982234c268587665032a0559119aebe75138a5daa2f82d05802f0d5",
    "afi.c": "21e937ac1ef3cff6dd44a5d3bf78b5814313ceec82d3b774605e3a80dcd2ab45",
    "afi.h": "4f9b23b8663ec803d3b6cfee316cb4d13a5338c2e2d5505fc1c562f895ad4794",
}
DECODER = r"""#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include "misc.h"
#include "fwu.h"
int main(int argc, char **argv)
{
    FILE *f = argc == 3 ? fopen(argv[1], "rb") : NULL;
    if (!f || fseek(f, 0, SEEK_END)) return 2;
    size_t n = ftell(f);
    uint8_t *b = malloc(n);
    rewind(f);
    if (!b || fread(b, 1, n, f) != n || fwu_decrypt(b, &n, FWU_AUTO)) return 3;
    f = fopen(argv[2], "wb");
    return !f || fwrite(b, 1, n, f) != n || fclose(f) ? 4 : 0;
}
"""
# finished parts for the A02 with Bluetooth (firmware of 2025-07-09)
PARTS = {
    "loader.bin": "3ae0cabb7f3bffc98a36a2cbc57e9afdc532feeeb1a9a97e534254c3e3828aca",
    "scan.bin": "b86aca3451321e90767db8432b051d2df6890a563037452e386fa5495ddb9ed3",
    "read.bin": "f9296484a94efc234a84bd686e3d839539540ad8d3a96ad9510ffc8e6705a6d7",
    "write.bin": "414994e0298edc3798a7826a164dc12cad5bf3a753921da2040a8242996e415d",
    "chip.bin": "2ff50d84c250d1e9b6c44e02b938eb0c8d105b4cece67e7805411a48afb9615d",
    "original.lfi": "122754c9f9d4a9dbabfd256249ad93d1ebde0b7102a3ab63bceef2a9be773408",
}
CHIP = bytes.fromhex("8984643ca50c0000")
BOOT_RECORD_SECTORS = 0xAD


class Missing(Exception):
    pass


def sha(b):
    return hashlib.sha256(b).hexdigest()


def settle(path):
    """This file or folder stays as it is even if the computer breaks down the moment after."""
    f = os.open(path, os.O_RDONLY)
    try:
        os.fsync(f)
    except OSError:  # not every kind of disk can do that
        pass
    finally:
        os.close(f)


def save(path, data):
    """The file is either complete or not there at all, and stays there even if the computer breaks down the moment after."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:  # a full disk, for instance: half a file would only take more of it
        tmp.unlink(missing_ok=True)
        raise
    settle(path.parent)


def load(folder):
    """The checked parts in `folder`, or None."""
    try:
        got = {n: (Path(folder) / n).read_bytes() for n in PARTS}
    except OSError:
        return None
    return got if all(sha(got[n]) == h for n, h in PARTS.items()) else None


def received(r, limit, told):
    """All that comes, or a little more than the limit. What is still missing at the end is an error"""
    data, size = bytearray(), getattr(r, "length", None)
    while len(data) <= limit:
        piece = r.read(1 << 16)
        if not piece:
            if size and len(data) < size:
                raise OSError("the download was cut off")
            break
        data += piece
        told(len(data), size)
    return bytes(data)


def download(url, limit, told=lambda done, size: None):
    """The contents of `url`; every failure is an OSError. told: hears how much has come, and of how much if that is known"""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "nocturne-updater"}), timeout=60) as r:
            data = received(r, limit, told)
    except http.client.HTTPException as e:
        raise OSError("the download was cut off") from e
    except OSError as e:  # Python on a Mac may come without certificates; curl has its own
        if not isinstance(getattr(e, "reason", None), ssl.SSLError) or not shutil.which("curl"):
            raise
        data = run(["curl", "-fsSL", "--proto", "=https", "--connect-timeout", "60", "--max-filesize", str(limit), url], None)
        if data is None:
            raise
    if len(data) > limit:
        raise OSError("the download is larger than expected")
    return data


def every(seconds, say):
    """A function that passes on what it is told, but not more often: so nobody thinks that something stands still, and nobody reads a thousand lines"""
    last = time.monotonic()

    def told(*what):
        nonlocal last
        if time.monotonic() - last > seconds:
            last = time.monotonic()
            say(*what)
    return told


def fetch(urls, want, limit, told=lambda done, size: None):
    why = ""
    for url in urls:
        try:
            data = download(url, limit, told)
        except (OSError, ValueError) as e:
            why = f"{e}"
            continue
        if sha(data) == want:
            return data
        why = "it is not the expected file"
    raise Missing(f"{urls[0].rsplit('/', 1)[1]} could not be downloaded ({why}). Check the internet connection, then run the same command again.")


def run(cmd, cwd):
    """What the program printed, or None if it failed."""
    try:
        r = subprocess.run(cmd, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True)
    except OSError:
        return None
    return r.stdout if r.returncode == 0 else None


def compiler():
    return next((c for c in ("cc", "gcc", "clang") if shutil.which(c)), None)


def openers():
    """Programs on this computer that may open .rar files."""
    names = [n for n in ("bsdtar", "unrar", "7z") if shutil.which(n)]
    return names + ["tar"] * (b"bsdtar" in (run(["tar", "--version"], None) or b""))  # on macOS


def needed(folder):
    """Names for usb.how_to_install() of what is missing to prepare the parts."""
    if load(folder):
        return []
    return ["compiler"] * (not compiler()) + ["rar"] * (not openers())


def unpack(archive, tmp):
    args = {"unrar": ["p", "-inul"], "7z": ["e", "-so"]}
    for name in openers():
        out = run([name, *args.get(name, ["-xOf"]), str(archive), MEMBER], tmp)
        if out and sha(out) == MEMBER_SHA:
            return out
    raise Missing(how_to_install("rar"))


def decode(member, tmp):
    for name, want in ROCKBOX_SHA.items():
        (tmp / name).write_bytes(fetch([ROCKBOX + name], want, 1_000_000))
    (tmp / "decode.c").write_text(DECODER)
    (tmp / "update.fw").write_bytes(member)
    if run([compiler() or "cc", "-O2", "-std=gnu99", "-w", "-o", "decode", "decode.c", *(n for n in ROCKBOX_SHA if n.endswith(".c"))], tmp) is None:
        raise Missing("The C compiler does not work. " + how_to_install("compiler"))
    if run([str(tmp / "decode"), "update.fw", "database"], tmp) is None or sha((tmp / "database").read_bytes()) != DATABASE_SHA:
        raise Missing("The official update could not be decoded.")
    return tmp / "database"


def words(b, kind):
    return sum(struct.unpack(f"<{len(b) // struct.calcsize(kind)}{kind}", b))


def assemble(path):
    """The parts, from the official firmware database."""
    con = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)

    def value(table):
        row = con.execute(f"select * from {table}").fetchone()
        return row and row[0]

    def files(kind):
        return [(n, bytes(b)) for n, b in con.execute("select FileName, File from FileTable where Keyword=? order by rowid", (kind,))]

    try:
        head, body = bytearray(0x2000), bytearray()  # the firmware as the maker's tool lays it out
        for i, (name, data) in enumerate(files("FWIM")):
            data += bytes(-len(data) % 512)
            base, _, ext = name.upper().rpartition(".")
            struct.pack_into("<11s5xII4xI", head, 0x200 + i * 32, (base.ljust(8) + ext.ljust(3)).encode("ascii"),
                             (0x2000 + len(body)) // 512, len(data), words(data, "I") & 0xFFFFFFFF)
            body += data
        struct.pack_into("<I12s", head, 0, 0x0FF0AA55, (value("SDK_VER") + value("VER")).encode("ascii"))
        struct.pack_into("<I", head, 0x10, words(head[0x200:], "I") & 0xFFFFFFFF)
        head[0x4F] = value("INF_UDISK_SN_SP") or 0
        for at, table in ((0x50, "INF_USERDEFINED_ID_48"), (0x80, "SDK_DESCRIPTION")):
            text = (value(table) or "").encode("ascii")
            head[at:at + len(text)] = text
        struct.pack_into("<H", head, 0x1FE, words(head[:0x1FE], "H") & 0xFFFF)
        firmware = bytes(head + body)

        config, index = dict(files("CFGF"))[value("CFGF")], str(value("INF_PARSE_CONFIG_INDEX")).zfill(5)
        pins = bytearray(b"\xff" * 64)
        for i in range(int(index[:2])):
            pins[i] = config[struct.unpack_from("<I", config, 16 + (int(index[2:]) + i) * 8)[0]]
        driver = bytearray(dict(files("FWSC"))["fwscf651.bin"])
        struct.pack_into("<HI", driver, 6, BOOT_RECORD_SECTORS, len(firmware) // 512)
        driver[2] = 0  # never erase the whole chip
        driver[128:192] = pins
        for at, table in ((253, "INF_PROG_SPEEDUP"), (254, "INF_FWSC_IC_CHECK"), (255, "INF_AUTOREBOOT")):
            if value(table) is not None:
                driver[at] = value(table)
        reader = bytearray(driver)  # erase and program return at once
        reader[0x3FA0:0x3FA4] = bytes.fromhex("01207047")
        reader[0x4B44:0x4B48] = bytes.fromhex("00207047")
        chips = files("NAND_ID")[0][1]
        chip = next(chips[i:i + 128] for i in range(512, len(chips) - 127, 128)
                    if all(a in (0xFF, b) for a, b in zip(chips[i:i + 8], CHIP)))
        return {"loader.bin": files("ADFUS")[0][1], "scan.bin": files("HWSC")[0][1], "read.bin": bytes(reader), "write.bin": bytes(driver),
                "chip.bin": chip, "original.lfi": firmware}
    except (sqlite3.Error, KeyError, IndexError, StopIteration, TypeError, ValueError, struct.error) as e:
        raise Missing(f"The official update has unexpected contents ({e.__class__.__name__}).")
    finally:
        con.close()


def prepare(folder, say=print, package=None):
    """The checked parts; downloaded and built in `folder` the first time."""
    got = load(folder)
    if got:
        return got
    if needed(folder):
        raise Missing(how_to_install(*needed(folder)))
    archive = Path(folder).resolve() / "update.rar"  # kept until the parts are done
    if package:
        data = Path(package).read_bytes()
        if sha(data) != PACKAGE_SHA:
            raise Missing("That is not the official update for this player.")
        save(archive, data)
    elif not archive.exists() or sha(archive.read_bytes()) != PACKAGE_SHA:
        say("Getting the maker's official update (64 MB, only the first time). This can take several minutes...")
        save(archive, fetch(SOURCES, PACKAGE_SHA, 100_000_000, every(10, lambda done, size: say(f"  {done // 1_000_000} of 64 MB"))))
    say("Preparing it...")
    with tempfile.TemporaryDirectory(dir=archive.parent) as t:  # /tmp may be small, or not allow programs
        tmp = Path(t)
        got = assemble(decode(unpack(archive, tmp), tmp))
    if any(sha(got[n]) != h for n, h in PARTS.items()):
        raise Missing("The parts made from the official update are not as expected.")
    for n, b in got.items():
        save(Path(folder) / n, b)
    archive.unlink()
    return got
