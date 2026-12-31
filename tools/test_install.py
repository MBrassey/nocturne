#!/usr/bin/env python3
"""Runs install.sh and the 'nocturne' command the way a new computer would, without internet and without a player.

  test_install.py DIST      DIST is the folder made by tools/pack.sh

Everything happens in a temporary home folder; sudo and the download addresses are replaced."""
import ast
import contextlib
import fcntl
import http.server
import io
import json
import os
import shlex
import shutil
import signal
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import flash
import image
import nocturne
import parts
import screen
import usb

SCRIPT = (TOOLS.parent / "install.sh").read_text()
SHELLS = [["sh"], ["dash"], ["bash", "--posix"], ["busybox", "sh"], ["zsh", "--emulate", "sh"], ["ksh"], ["yash"]]
failed = 0


def check(what, ok, more=""):
    global failed
    failed += not ok
    print("PASS" if ok else "FAIL", what, "" if ok else more)


def program(folder, name, text):
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / name
    f.write_text("#!/bin/sh\n" + text + "\n")
    f.chmod(0o755)


def says(f, *a):
    """(what it printed, the problem it ended with)"""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            f(*a)
            return out.getvalue(), None
        except (usb.Problem, parts.Missing) as e:
            return out.getvalue(), str(e)


def uses(tool):
    """Every module that it imports, wherever it does so"""
    for n in ast.walk(ast.parse(tool.read_text())):
        yield from [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module] if isinstance(n, ast.ImportFrom) else []


@contextlib.contextmanager
def changed(where, **values):
    old = {k: getattr(where, k) for k in values}
    for k, v in values.items():
        setattr(where, k, v)
    try:
        yield
    finally:
        for k, v in old.items():
            setattr(where, k, v)


def scripts(dist, tmp):
    home, fakes = tmp / "it's my home", tmp / "fakes"
    home.mkdir()
    program(fakes, "sudo", "exit ${SUDO_CODE:-0}")
    env = {"HOME": str(home), "PATH": f"{fakes}:{os.environ['PATH']}", "NOCTURNE_BASE": dist.as_uri(), "TMPDIR": str(tmp / "t")}
    (tmp / "t").mkdir()

    def sh(shell=("sh",), script=SCRIPT, **more):
        r = subprocess.run(list(shell), input=script, env={**env, **more}, capture_output=True, text=True, cwd=tmp)
        return r.returncode, r.stdout + r.stderr

    def command(*a, **more):
        r = subprocess.run([home / ".local/bin/nocturne", *a], env={**env, **more}, capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    version = (TOOLS.parent / "VERSION").read_text().strip()
    base = home / ".local/share/nocturne"
    for shell in SHELLS:
        if shutil.which(shell[0]):
            shutil.rmtree(home / ".local", ignore_errors=True)
            code, text = sh(shell)
            usage = command()[1]
            check(f"install.sh with {shell[0]}", not code and "install" in text and usage.startswith("Nocturne for") and
                  (base / "current/VERSION").read_text().strip() == version and not list((tmp / "t").iterdir()), text)
            check("  nobody is led to the developers' way to start it", "nocturne install" in usage and " start" not in usage + text, usage + text)
    there = base / "current"
    missing = {f"{m}.py" for f in there.glob("tools/*.py") for m in uses(f) if (TOOLS / f"{m}.py").exists() and not (there / f"tools/{m}.py").exists()}
    missing |= {f for _, f, *_ in (*image.ADD, *nocturne.IMAGE) if not (there / f).exists()}
    check("the package has every tool and every part of the system that its tools use", not missing, missing)
    program(tmp / "slow", "curl", "echo > '%s'; exec sleep 5" % (tmp / "started"))
    bad = []
    for shell in filter(lambda x: shutil.which(x[0]), SHELLS):
        (tmp / "started").unlink(missing_ok=True)
        r = subprocess.Popen([*shell, "-c", SCRIPT], env={**env, "PATH": f"{tmp / 'slow'}:{env['PATH']}"}, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        while not (tmp / "started").exists():
            time.sleep(.05)
        os.killpg(r.pid, signal.SIGINT)
        if not r.wait() or list((tmp / "t").iterdir()):
            bad.append(shell[0])
    check("Ctrl-C while downloading leaves nothing behind", not bad, bad)
    os.replace(base / "versions" / version, base / "versions/0.0.1")
    (base / "current").unlink()
    (base / "current").symlink_to(base / "versions/0.0.1")
    code, text = sh()
    check("over an older version", not code and os.readlink(base / "current").endswith("/" + version), text)
    code, text = sh(SUDO_CODE="1")
    rule = Path("/etc/udev/rules.d/70-mp3-recovery.rules")
    asks = sys.platform.startswith("linux") and not (rule.exists() and rule.read_bytes() == (TOOLS / rule.name).read_bytes())
    check("no password given" if asks else "no password needed here", not code and ("Done." in text) != asks, text)
    check("run with sudo", sh(SUDO_USER="me")[0] == 1 and all(command(x, SUDO_USER="me")[0] == 1 for x in ("install", "check")))

    with open(base / "lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        for name in ("restore", "check"):
            code, text = command(name)
            check(f"two at once ({name})", code == 1 and "another window" in text, text)

    there = base / "current"
    r = subprocess.run([sys.executable, "-c", "import flash, mend, nocturne, book, video"], cwd=there / "tools", env=env, capture_output=True, text=True)
    check("the package has every module that the tools use", not r.returncode, r.stderr)
    need = [path for _, path, _ in image.ADD] + [path for _, path in nocturne.IMAGE] + [
        f"tools/{nocturne.RULE}", "os/boot/stub.bin", "os/boot/panel.bin", "os/boot/page.bin", "os/boot/mend.bin", "os/art/startup.pic", str(screen.ART.relative_to(screen.ROOT))]
    need = [path for path in need if not (there / path).is_file()]
    check("  and every file", not need, need)
    whole(there.resolve(), base, dist, version)

    shutil.rmtree(home / ".local")
    bad = []
    for cut in [*range(0, len(SCRIPT) - 5, 97), len(SCRIPT) - 3]:
        sh(script=SCRIPT[:cut])
        if (home / ".local").exists():
            bad.append(cut)
    check("install.sh cut off anywhere does nothing", not bad, bad)

    package = dist / f"nocturne-{version}.tar.gz"  # others may lie beside it
    for what, change in (("cut off", lambda b: b[:-1000]), ("altered", lambda b: b[:999] + bytes([b[999] ^ 1]) + b[1000:]), ("missing", None)):
        other = tmp / what
        other.mkdir()
        shutil.copy(dist / "SHA256SUMS", other)
        if change:
            (other / package.name).write_bytes(change(package.read_bytes()))
        code, text = sh(NOCTURNE_BASE=other.as_uri())
        check(f"download {what}", code == 1 and "again" in text and not (home / ".local").exists(), text)
    few = tmp / "few"
    few.mkdir()
    for name in ("sh", "sed", "awk", "mktemp", "rm"):
        (few / name).symlink_to(shutil.which(name))
    code, text = sh([shutil.which("sh")], PATH=str(few))
    check("without python3 and curl", code == 1 and "python3 curl" in text, text)


def whole(there, base, dist, version):
    """Nothing gets onto a player from a package that is not as it was packed. there: the folder with this version. No player is ever looked for here"""
    files = {f: f.read_bytes() for f in there.rglob("*") if f.is_file() and "__pycache__" not in f.parts}
    listed = {line.split(maxsplit=1)[1] for line in (there / "files.sum").read_text().splitlines()} - {"-"}
    check(f"the package has a list with the sums of all of its {len(listed)} files, and they are right", nocturne.damaged(there) == [] and
          listed == {str(f.relative_to(there)) for f in files} - {"files.sum"}, (nocturne.damaged(there), len(files)))
    kinds = {"is missing": None, "is empty": lambda b: b"", "is cut off": lambda b: b[:len(b) * 9 // 10],
             "has one wrong bit": lambda b: b[:len(b) // 2] + bytes([b[len(b) // 2] ^ 4]) + b[len(b) // 2 + 1:],
             "has only zeros in it": lambda b: bytes(len(b)), "has more than it should": lambda b: b + b"\n"}
    asked = []
    bad, tried = [], 0

    def goes_on(*a):
        """Whether this command would go to a player now, and what it says if not"""
        asked.clear()
        r = says(nocturne.check if a[0] == "check" else nocturne.permanent, list(a))[1]
        return bool(asked), r
    with changed(nocturne, ROOT=there, HOME=base, allow=lambda: None, setup=lambda: None), changed(
            flash, run=lambda *_: asked.append(1), check=lambda *_: asked.append(1)):
        fine = [goes_on(c, "--offline") for c in ("install", "restore", "check")] == [(True, None)] * 3
        for f, contents in files.items():
            for what, change in kinds.items():
                if change and change(contents) == contents:
                    continue
                f.write_bytes(change(contents)) if change else f.unlink()
                tried += 1
                went, said = goes_on(("install", "restore", "check")[tried % 3], "--offline")
                if went or "damaged or missing" not in str(said) or f.name not in said or "install.sh" not in said:
                    bad.append((f.name, what, went, said))
            f.write_bytes(contents)
        check(f"any of them {', '.join(kinds)}: nothing is done to a player, and it says which one ({tried} cases)", fine and not bad, (fine, bad[:3]))
        some = [f for f in files if f.name in ("mend.bin", "flash.py", "a02os.bin", "mp3.bin")]
        for f in some:
            f.unlink()
        text = goes_on("install", "--offline")[1]
        check("  if there are many, the first ones", text and "and 1 more" in text, text)
        package, ran = dist / f"nocturne-{version}.tar.gz", []
        answers = {"SHA256SUMS": (dist / "SHA256SUMS").read_bytes(), package.name: package.read_bytes(),
                   "latest": json.dumps({"tag_name": f"v{version}", "assets": [{"name": n, "browser_download_url": n} for n in ("SHA256SUMS", package.name)]}).encode()}
        with changed(parts, download=lambda url, _: answers[url.rpartition("/")[2]]), changed(nocturne.sys, argv=["nocturne", "install"]), \
                changed(nocturne.os, execv=lambda _, a: ran.append(a) or sys.exit(0)):
            try:
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    nocturne.main()
            except SystemExit as e:
                out.write(str(e.code or ""))
            check("  with the internet the installer gets them by itself, and goes on with the new ones", nocturne.damaged(there) == [] and ran and
                  ran[0][1:] == [str(there / "tools/nocturne.py"), "install", "--offline"] and not asked, (nocturne.damaged(there), ran, out.getvalue()))
            ran.clear()
            says(nocturne.main)
            check("  the next time there is nothing to get", not ran and asked, (ran, asked))
        def cut_off(self, folder, usual=tarfile.TarFile.extractall, **more):
            usual(self, folder, **more)
            f = next(Path(folder).rglob("mp3.bin"))
            f.write_bytes(f.read_bytes()[:100])
        with changed(tarfile.TarFile, extractall=cut_off):
            text = says(nocturne.unpack, package.read_bytes(), version)[1]
        check("  if a file of it is not whole after unpacking, the old one stays", "could not be unpacked" in str(text) and nocturne.damaged(there) == [], text)
        steps, move = [], os.replace
        with changed(parts, settle=lambda path: steps.append(Path(path))), changed(nocturne.os, replace=lambda a, b: steps.append(Path(b)) or move(a, b)):
            says(nocturne.unpack, package.read_bytes(), version)
            new, *before = steps[:steps.index(there)]
            missing = {f.relative_to(there) for f in files} - {p.relative_to(new) for p in before if new in p.parents}
            check("  all of it is on the disk before it gets its name", not missing and nocturne.damaged(there) == [], missing)
        with changed(nocturne, ROOT=TOOLS.parent):
            sums = TOOLS.parent / "os/files.sum"
            built = sums.exists()  # not where tools/pack.sh has built the package in a folder of its own
            text = [goes_on("install")]
            with changed(nocturne, damaged=lambda: ["parts/mp3.bin"]):
                text.append(goes_on("install"))
            if built:
                check("in the folder of the sources a build that is complete is installed", text[0] == (True, None) and len(sums.read_text().splitlines()) > 50, text[0])
            check("in the folder of the sources a build that is not complete is not installed, either",
                  all(went is False and "make -C os all" in why for went, why in text[built:]), text)


class Cut(http.server.BaseHTTPRequestHandler):
    """Promises more than it sends."""
    def do_GET(self):
        self.send_response(200)
        if self.path == "/chunks":
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"100\r\nabc")
        else:
            self.send_header("Content-Length", "1000")
            self.end_headers()
            self.wfile.write(b"abc")

    def log_message(self, *_):
        pass


def fails_with(error, f, *a):
    try:
        f(*a)
    except error as e:
        return e


def pieces(tmp):
    server = http.server.HTTPServer(("127.0.0.1", 0), Cut)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for path in ("/length", "/chunks"):
        e = fails_with(OSError, parts.download, f"http://127.0.0.1:{server.server_port}{path}", 5000)
        check(f"a download that ends early {path}", e and "cut off" in str(e), e)
    server.shutdown()

    def no_certificates(*_, **__):
        raise urllib.error.URLError(ssl.SSLCertVerificationError("no certificates"))
    program(tmp / "curl", "curl", "echo from curl")
    path = os.environ["PATH"]
    with changed(parts.urllib.request, urlopen=no_certificates):
        os.environ["PATH"] = f"{tmp / 'curl'}:{path}"
        check("Python without certificates", parts.download("https://example.invalid", 100) == b"from curl\n")
        os.environ["PATH"] = str(tmp / "nothing")
        check("  and without curl", fails_with(OSError, parts.download, "https://example.invalid", 100))
        os.environ["PATH"] = path

    for what, answer in (("a login page", b"<html>"), ("a list", b"[]"), ("no files", b'{"tag_name": "v99.0", "assets": []}'),
                         ("an odd version", b'{"tag_name": "new"}')):
        with changed(parts, download=lambda *_, answer=answer: answer):
            check(f"looking for a new version brings {what}", fails_with(nocturne.NoAnswer, nocturne.update))

    # programs and the 64 MB download
    folder = tmp / "my #1 parts?"
    with changed(parts, compiler=lambda: None, openers=lambda: [], fetch=None):
        text = says(parts.prepare, folder)[1]
        check("without compiler and .rar program: said before the download", text and "again" in text, text)
        for tool, _, names in usb.INSTALL:
            with changed(usb.shutil, which=lambda n, tool=tool: n == tool), changed(usb.sys, platform="linux"):
                text = usb.how_to_install(*names)
            check(f"  on a computer with {tool}", " ".join(names.values()) in text, text)
    def no_unpacking(*_):
        raise parts.Missing("no")
    data, asked = b"the update", []
    with changed(parts, PACKAGE_SHA=parts.sha(data), needed=lambda _: [], fetch=lambda *_: asked.append(1) or data,
                 unpack=no_unpacking):
        says(parts.prepare, folder)
        says(parts.prepare, folder)
        check("the download is kept until it was used", len(asked) == 1, asked)
        (folder / "update.rar").write_bytes(b"half")
        says(parts.prepare, folder)
        check("  but not a damaged one", len(asked) == 2, asked)
    db = folder / "empty"
    db.write_bytes(b"")
    check("odd characters in the folder's name", "unexpected contents" in (says(parts.assemble, db)[1] or ""))

    # looking at the player begins with this computer
    def no_usb():
        raise usb.Problem("no libusb")
    with changed(nocturne, HOME=tmp / "new home", allow=lambda: None, Usb=no_usb), changed(parts, compiler=lambda: None, openers=lambda: []):
        with changed(usb.shutil, which=lambda n: n == "apt-get"), changed(usb.sys, platform="linux"):
            text = says(nocturne.check, ["check"])[1]
        check("check: what is missing on this computer is said first", text and "libusb-1.0-0 gcc libc6-dev libarchive-tools" in text, text)
    full = lambda _: shutil._ntuple_diskusage(10**12, 10**12 - 10**8, 10**8)
    with changed(nocturne, HOME=tmp / "new home", allow=lambda: None, Usb=lambda: None), changed(shutil, disk_usage=full):
        text = says(nocturne.check, ["check"])[1]
        check("  and that there is no room for a copy", text and "disk is nearly full" in text and "200 MB" in text, text)

    # access to the player
    root, log = tmp / "it's; false" / "x", tmp / "log"
    (root / "tools").mkdir(parents=True)
    shutil.copy(TOOLS / nocturne.RULE, root / "tools")
    program(tmp / "admin", "sudo", f"printf '%s' \"$3\" > '{log}'")
    rules = tmp / "rules.d"
    rules.mkdir()
    with changed(nocturne, ROOT=root, RULES=rules), changed(nocturne.sys, platform="linux"), changed(nocturne.os, geteuid=lambda: 1000), \
            changed(nocturne.os, environ={"PATH": f"{tmp / 'admin'}:{path}"}):
        check("access is set up", says(nocturne.allow)[1] is None and str(root / "tools" / nocturne.RULE) in shlex.split(log.read_text()))
        log.unlink()
        (rules / nocturne.RULE).write_text("an older rule")
        check("an older rule is renewed", says(nocturne.allow)[1] is None and log.exists())
        log.unlink()
        shutil.copy(TOOLS / nocturne.RULE, rules)
        check("the same rule is left alone", says(nocturne.allow)[1] is None and not log.exists())
    rule = (TOOLS / nocturne.RULE).read_text()
    check("the rule covers every way a player shows up", all(f"{p:04x}" in rule.split("idProduct", 1)[1] for p in usb.PRODUCTS.values()))

    # a package that would write elsewhere
    evil = tmp / "evil.tar.gz"
    with tarfile.open(evil, "w:gz") as t:
        t.addfile(tarfile.TarInfo("../outside"))
    with changed(nocturne, HOME=tmp / "h"):
        check("a package with odd paths", "unexpected contents" in (says(nocturne.unpack, evil.read_bytes(), "9")[1] or ""))


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t).resolve()
        scripts(Path(sys.argv[1]).resolve(), tmp)
        pieces(tmp)
    print(f"{failed} failed")
    sys.exit(failed > 0)


if __name__ == "__main__":
    main()
