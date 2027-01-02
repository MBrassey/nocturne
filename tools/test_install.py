#!/usr/bin/env python3
"""Runs install.sh and the 'nocturne' command the way a new computer would, without internet and without a player.

  test_install.py DIST      DIST is the folder made by tools/pack.sh

Everything happens in a temporary home folder; sudo and the download addresses are replaced."""
import ast
import contextlib
import fcntl
import hashlib
import http.server
import io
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
import mkupdate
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


@contextlib.contextmanager
def surrounded(values):
    """The environment has nothing but these, also for the programs that are started"""
    old = dict(os.environ)
    try:
        os.environ.clear()
        os.environ.update(values)
        yield
    finally:
        os.environ.clear()
        os.environ.update(old)


# Python runs this before any program that has its folder in PYTHONPATH. Whatever is connected to this computer: there is no USB device then. The user may use the
# player, unless ASKS says that there is no rule for it yet. WINDOWS: what Python lacks there. WSL: as the Linux inside Windows calls itself
STAND_IN = """import ctypes, ctypes.util, os, pathlib, platform, sys
class Nothing:
    def __getattr__(self, name):
        def f(*_): return 0
        setattr(self, name, f)
        return f
dll, find, read = ctypes.CDLL, ctypes.util.find_library, pathlib.Path.read_bytes
ctypes.CDLL = lambda name, *a, **k: Nothing() if "usb" in str(name) else dll(name, *a, **k)
ctypes.util.find_library = lambda name: "libusb" if "usb" in name else find(name)
def without_the_rule(path):
    if path.parent.name == "rules.d": raise FileNotFoundError(path)
    return read(path)
os.geteuid = lambda: 1000 if "ASKS" in os.environ else 0
if "ASKS" in os.environ: pathlib.Path.read_bytes = without_the_rule
if "WINDOWS" in os.environ: sys.modules["fcntl"] = None
if "WSL" in os.environ: platform.release = lambda: "5.15.90.1-microsoft-standard-WSL2"
"""


def computer(tmp, newest):
    """An empty home folder, and the environment for programs: a computer without window and USB, where nobody knows the password. newest: a folder with the newest
    release"""
    home, fakes = tmp / "it's my home", tmp / "fakes"
    for folder in home, tmp / "t", tmp / "stand-in":
        folder.mkdir()
    for asker in "sudo", "pkexec":
        program(fakes, asker, f"echo {asker} \"$*\" >> '{tmp / 'asked'}'; exit 1")
    (tmp / "stand-in/sitecustomize.py").write_text(STAND_IN)
    return home, {"HOME": str(home), "PATH": f"{fakes}:{os.environ['PATH']}", "NOCTURNE_BASE": newest.as_uri(), "TMPDIR": str(tmp / "t"),
                  "PYTHONPATH": str(tmp / "stand-in"), "PYTHONDONTWRITEBYTECODE": "1"}


def ran(env, *command, **how):
    """(exit code, all it said). Nobody can type an answer, and whatever waits for one is a mistake"""
    r = subprocess.run([*map(str, command)], **{"env": env, "stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.STDOUT, "text": True, "timeout": 120, **how})
    return r.returncode, r.stdout


def scripts(dist, tmp):
    home, env = computer(tmp, dist)

    def sh(shell=("sh",), script=SCRIPT, **more):
        return ran({**env, **more}, *shell, input=script, stdin=None, cwd=tmp)

    def command(*a, **more):
        return ran({**env, **more}, home / ".local/bin/nocturne", *a)

    version = (TOOLS.parent / "VERSION").read_text().strip()
    base = home / ".local/share/nocturne"
    for shell in SHELLS:
        if shutil.which(shell[0]):
            shutil.rmtree(home / ".local", ignore_errors=True)
            code, text = sh(shell)
            usage = command()[1]
            check(f"install.sh with {shell[0]}", not code and text.endswith(f"{NEXT}\n") and usage.startswith("Nocturne for") and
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
    for asks, what in ({"ASKS": "1"}, "nobody can type the password"), ({"ASKS": "1", "DISPLAY": ":99"}, "a window that nobody sees"):
        said = [sh(**asks), *(command(c, **asks) for c in ("setup", "check", "install", "restore"))]
        check(f"{what}: each command says what to type, and ends", all(code == 1 and "\n  ~/.local/bin/nocturne setup\n" in text and "Done" not in text for code, text in said), said)
    for who in "SUDO_USER", "PKEXEC_UID":
        check(f"run as the administrator ({who})", sh(**{who: "1"})[0] == 1 and all(command(x, **{who: "1"})[0] == 1 for x in ("install", "check")))
    links = tmp / "no curl"
    links.mkdir()
    for folder in env["PATH"].split(":")[::-1]:
        for f in Path(folder).glob("*"):
            if f.name != "curl" and not (links / f.name).is_symlink():
                (links / f.name).symlink_to(f)
    code, text = sh(PATH=str(links))
    check("without curl", not code and text.endswith(f"{NEXT}\n"), text)

    with open(base / "lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        for name in ("restore", "check"):
            code, text = command(name)
            check(f"two at once ({name})", code == 1 and "another window" in text, text)

    there = base / "current"
    r = subprocess.run([sys.executable, "-c", "import flash, mend, nocturne, book, video"], cwd=there / "tools", env=env, capture_output=True, text=True)
    check("the package has every module that the tools use", not r.returncode, r.stderr)
    need = [path for _, path, _ in image.ADD] + [path for _, path in nocturne.IMAGE] + [
        f"tools/{nocturne.RULE}", "os/boot/stub.bin", "os/boot/panel.bin", "os/boot/page.bin", "os/boot/mend.bin", "os/boot/mend_write.bin", "os/art/startup.pic", str(screen.ART.relative_to(screen.ROOT))]
    need = [path for path in need if not (there / path).is_file()]
    check("  and every file", not need, need)
    for_the_player(there, dist, version)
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
    check("without python3", code == 1 and "python3 tar gzip" in text, text)


NEXT = "type:  ~/.local/bin/nocturne install"  # how the installation of the command ends
NEW = "99.1"  # a release that says how it was called


def release(folder):
    """A release whose command only says what it was asked to do, and ends with 3"""
    d = folder / f"nocturne-{NEW}"
    (d / "tools").mkdir(parents=True)
    (d / "VERSION").write_text(NEW + "\n")
    (d / "tools/nocturne.py").write_text("import os, sys\nprint('told', os.environ['NOCTURNE_HOME'] if 'NOCTURNE_HOME' in os.environ else '', sys.argv[1:])\nsys.exit(3)\n")
    sums = "".join(f"{hashlib.sha256((d / f).read_bytes()).hexdigest()}  {f}\n" for f in ("VERSION", "tools/nocturne.py"))
    (d / "files.sum").write_text(f"{sums}{hashlib.sha256(sums.encode()).hexdigest()}  -\n")
    package = folder / f"{d.name}.tar.gz"
    with tarfile.open(package, "w:gz") as t:
        t.add(d, d.name)
    (folder / "SHA256SUMS").write_text(f"{hashlib.sha256(package.read_bytes()).hexdigest()}  {package.name}\n")
    return folder


def sources(tmp, dist):
    """Somebody has the source code, from git or as a ZIP file, and only wants to use Nocturne"""
    tmp.mkdir()
    new, clone = release(tmp / "release"), tmp / "the clone"
    home, env = computer(tmp, new)
    for name in "os/Makefile", "VERSION", "install.sh", *(f"tools/{f.name}" for f in TOOLS.glob("*.*")):
        (clone / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(TOOLS.parent / name, clone / name)
    tool, typed, there = clone / "tools/nocturne.py", home / ".local/bin/nocturne", home / ".local/share/nocturne"
    offline = {**env, "NOCTURNE_BASE": (tmp / "no internet").as_uri()}

    code, text = ran(offline, "python3", tool, "check")
    check("the source code without the internet: it says so", code == 1 and "Check the internet connection" in text and "Traceback" not in text and not typed.exists(), text)
    for n, a in enumerate((["check"], ["install"], ["restore"], ["add", "my film.mp4", "--card"], ["lists"], ["update"], ["status"], ["setup"])):
        code, text = ran(env, "python3", tool, *a)
        want = [*a, "--offline"] if a == ["install"] else a
        check(f"{a[0]} in the source code: the newest release does it", code == 3 and text.endswith(f"told  {want}\n") and len(text.splitlines()) == (2 if n else 4) and
              ("Getting" in text) == (not n), text)
        code, text = ran(env, typed, *a)
        check("  and the command is there from now on", code == 3 and text == f"told {there} {a}\n", text)
    mine = typed.read_text()
    code, text = ran(offline, "python3", tool, "status")
    check("  later also without the internet", code == 3 and "told" in text and text.count("\n") < 5, text)
    shutil.rmtree(home / ".local")
    code, text = ran({**env, "NOCTURNE_BASE": dist.as_uri()}, "sh", "install.sh", cwd=clone)
    check("install.sh in the source code, which makes the same command", not code and text.endswith(f"{NEXT}\n") and typed.read_text() == mine, text)
    for what in "os/build/", "os/parts/", "os/files.sum":
        begun = clone / what
        begun.mkdir() if what.endswith("/") else begun.write_text("")
        code, text = ran(env, "python3", tool, "install")
        check(f"a build that has {what} stays as it is", code == 1 and "make -C os all" in text and "sh install.sh" in text and "99.1" not in text, text)
        begun.rmdir() if what.endswith("/") else begun.unlink()
    code, text = ran(env, "python3", tool, "start")
    check("  and so does what is only for developers", code == 1 and "make -C os all" in text, text)


def elsewhere(tmp, dist):
    """Computers that cannot do it"""
    tmp.mkdir()
    home, env = computer(tmp, dist)
    tool = TOOLS / "nocturne.py"
    for what, more in ("Windows", {"WINDOWS": "1"}), ("Linux inside Windows", {"WSL": "1"}):
        for a in ["install"], ["check"], ["restore"], ["setup"]:
            code, text = ran({**env, **more}, "python3", tool, *a)
            check(f"{what}, {a[0]}: a computer with Linux is needed once", code == 1 and nocturne.LINUX in text and "Traceback" not in text and not list(home.iterdir()), text)
    program(tmp / "fakes", "uname", "echo MINGW64_NT-10.0-19045")
    code, text = ran(env, "sh", TOOLS.parent / "install.sh")
    check("  install.sh says the same", code == 1 and text.strip() == nocturne.LINUX and not list(home.iterdir()), text)


def for_the_player(there, dist, version):
    """The file with which a player takes over this version by itself (os/src/updateapp.c). there: the folder with this version, as install.sh has made it"""
    files = [dist / f"nocturne-{version}.tar.gz", dist / f"Nocturne-{version}.nocturne"]
    sums = [f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}" for f in files]
    check("the sums of both files of a release", (dist / "SHA256SUMS").read_text().splitlines() == sums, sums)
    name, news, parts_of = mkupdate.parse(files[1].read_bytes())
    other = [path for part, path, _ in image.ADD if parts_of.get(part) != image.pad((there / path).read_bytes())]
    check("the file for the player is this version, with the same parts as the package and what os/news.txt says",
          (name, news, other, set(parts_of) - {part for part, *_ in image.ADD}) == (version, mkupdate.news_of(version), [], {"NOCLOAD BIN"}), (name, news, other, list(parts_of)))
    about, *lines = (TOOLS.parent / "os/news.txt").read_text("utf-8").splitlines()
    wrong = [*mkupdate.faults(lines)]
    check("  that has room on the display", 0 < len(lines) < 4 and mkupdate.number(about) and not wrong, (about, lines, wrong))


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
            flash, run=lambda *_: asked.append(1) or True, check=lambda *_: asked.append(1)):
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
        answers = {"SHA256SUMS": (dist / "SHA256SUMS").read_bytes(), package.name: package.read_bytes()}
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

    for what, answer in ("a login page", b"<html>"), ("nothing", b""), ("no letters", bytes(range(256))), ("an odd version", b"0" * 64 + b"  nocturne-new.tar.gz"):
        with changed(parts, download=lambda *_, answer=answer: answer):
            check(f"looking for a new version brings {what}", fails_with(nocturne.NoAnswer, nocturne.update))

    # programs and the 64 MB download
    folder = tmp / "my #1 parts?"
    with changed(parts, compiler=lambda: None, openers=lambda: [], fetch=None):
        text = says(parts.prepare, folder)[1]
        check("without compiler and .rar program: said before the download", text and "again" in text, text)
        for tool, _, _, names in usb.INSTALL:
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

    prepared(tmp)
    rule = (TOOLS / nocturne.RULE).read_text()
    check("the rule covers every way a player shows up", all(f"{p:04x}" in rule.split("idProduct", 1)[1] for p in usb.PRODUCTS.values()))

    # a package that would write elsewhere
    evil = tmp / "evil.tar.gz"
    with tarfile.open(evil, "w:gz") as t:
        t.addfile(tarfile.TarInfo("../outside"))
    with changed(nocturne, HOME=tmp / "h"):
        check("a package with odd paths", "unexpected contents" in (says(nocturne.unpack, evil.read_bytes(), "9")[1] or ""))


class Screen(io.StringIO):
    """A terminal"""
    def isatty(self):
        return True


def how_far():
    """What takes long says so: in a terminal the number changes in its place, and whatever else reads it gets a few lines"""
    for where, lines in (Screen(), 1), (io.StringIO(), 11):
        flash.progress.shown = None
        with contextlib.redirect_stdout(where):
            for i in range(1001):
                flash.progress("Step 2 of 4: writing", i / 1000)
        text = where.getvalue()
        check(f"how far it is, in {lines} line{'s' * (lines > 1)}", text.count("\n") == lines and text.endswith("writing 100%\n") and ("\r" in text) == (lines == 1), text[-200:])
    said, now = [], [0.]
    with changed(parts.time, monotonic=lambda: now[0]):
        told = parts.every(10, lambda done, size: said.append((done, size)))
        for i in range(1000):
            now[0] += .1
            told(i, 1000)
    check("a download says every ten seconds how much is there", len(said) == 9 and said[0][0] < 110, said)
    data = bytes(range(256)) * 1000
    with changed(parts.urllib.request, urlopen=lambda *_, **__: contextlib.closing(io.BytesIO(data))):
        check("  and all of it comes", parts.download("http://x", len(data), lambda done, size: said.append(done)) == data and said[-1] == len(data) and
              "larger than expected" in str(fails_with(OSError, parts.download, "http://x", len(data) - 1)))


def prepared(tmp):
    """What this computer needs before a player is connected: room, access and programs. All of it takes the password once"""
    def no_usb():
        raise usb.Problem("no libusb")
    full = lambda _: shutil._ntuple_diskusage(10**12, 10**12 - 10**8, 10**8)
    with changed(nocturne, HOME=tmp / "new home", rights=lambda: "", Usb=lambda: None), changed(shutil, disk_usage=full):
        text = says(nocturne.check, ["check"])[1]
        check("there is no room for a copy of the system: that is said first", text and "disk is nearly full" in text and "200 MB" in text, text)

    # a computer with apt-get: sudo and pkexec do what they are told, as soon as somebody gives the password
    root, rules, log, bins = tmp / "it's; false" / "x", tmp / "rules.d", tmp / "log", tmp / "admin"
    (root / "tools").mkdir(parents=True)
    shutil.copy(TOOLS / nocturne.RULE, root / "tools")
    program(bins, "udevadm", "true")
    program(bins, "install", 'for x; do a=$b; b=$x; done; cp "$a" "$b"')
    program(bins, "apt-get", f'echo "$*" >> \'{log}\'; echo "Setting up $*"; case "$*" in *${{APT:-nothing}}*) exit 1; esac')
    program(bins, "sudo", f"""if [ "$1" = -n ]; then shift; [ "$KNOWS" = nobody ] || exit 1; else [ "$KNOWS" = terminal ] || exit 1; fi; echo sudo >> '{log}'; exec "$@" """)
    program(bins, "pkexec", f"""[ "$KNOWS" != late ] || exec sleep 60; [ "$KNOWS" = window ] || exit 126; echo pkexec >> '{log}'; exec "$@" """)
    get, apt = "libusb-1.0-0 gcc libc6-dev libarchive-tools", "-y --no-remove -o DPkg::Lock::Timeout=120 install "

    def attempt(knows, *, terminal=False, window=True, there=(), has=(), command=False, **more):
        """What is said, the problem at the end, what was done, and how long that took. there: rules, and has: programs that the computer has already.
        command: `nocturne setup`, and not the first step of installing. APT: what cannot be installed"""
        shutil.rmtree(rules, ignore_errors=True)
        log.write_text("")
        rules.mkdir()
        for what in there:
            what.write_bytes((TOOLS / nocturne.RULE).read_bytes())
        environ = {"PATH": f"{bins}:/usr/bin:/bin", "HOME": str(tmp), "KNOWS": knows, **({"DISPLAY": ":99"} if window else {}), **more}
        done = lambda: get in log.read_text() and more.get("APT") not in get.split()
        needed = lambda _: [] if more.get("NEED") == "nothing" or done() else ["compiler", "rar"]
        begun = time.time()
        with changed(nocturne, HOME=tmp / "new home", ROOT=root, RULES=rules, ASKING=1, terminal=lambda: terminal, Usb=lambda: None if done() or "NEED" in more else no_usb()), \
                changed(nocturne.sys, platform="linux"), changed(nocturne.os, geteuid=lambda: 1000), surrounded(environ), changed(parts, needed=needed), \
                changed(usb.shutil, which=lambda n: str(bins / n) if (bins / n).exists() or n in has else None), changed(nocturne.time, sleep=lambda _: None):
            out, problem = says(nocturne.setup, command)
        return out, problem, log.read_text().splitlines(), time.time() - begun

    for knows, how in ("window", {}), ("terminal", {"terminal": True, "window": False}), ("nobody", {"window": False}):
        out, problem, log_, _ = attempt(knows, **how)
        check(f"access and programs with the password once ({knows if knows != 'nobody' else 'a computer that asks for none'})", problem is None and out.endswith("This computer is ready.\n") and
              log_ == ["pkexec" if knows == "window" else "sudo", f"{apt}ffmpeg", apt + get] and (rules / nocturne.RULE).read_bytes() == (TOOLS / nocturne.RULE).read_bytes() and
              f"access to the player and these programs: {get} ffmpeg." in out and ("A window asks" in out) == (knows == "window"), (out, problem, log_))
    out, problem, log_, _ = attempt("window", NEED="nothing", has=["ffmpeg"])
    check("  only access", problem is None and log_ == ["pkexec"] and "programs" not in out, (out, problem, log_))
    out, problem, log_, _ = attempt("window", there=[rules / nocturne.RULE], has=["ffmpeg"])
    check("  only programs", problem is None and "access" not in out and log_ == ["pkexec", apt + get], (out, problem, log_))
    out, problem, log_, _ = attempt("window", NEED="nothing", there=[rules / nocturne.RULE])
    check("  nothing: then nobody is asked. Installing does not need ffmpeg", problem is None and log_ == [] and out == "This computer is ready.\n", (out, problem, log_))
    out, problem, log_, _ = attempt("window", NEED="nothing", there=[rules / nocturne.RULE], command=True)
    check("  only ffmpeg, which 'nocturne setup' gets, too", problem is None and log_ == ["pkexec", f"{apt}ffmpeg"] and "these programs: ffmpeg." in out, (out, problem, log_))
    for knows, more in ("no", {"NEED": "nothing", "there": [rules / nocturne.RULE]}), ("window", {"APT": "ffmpeg"}):
        out, problem, log_, _ = attempt(knows, command=True, **more)
        check(f"  only ffmpeg is missing in the end ({'nobody gave the password' if knows == 'no' else 'the computer does not get it'}): the player can be installed", problem is None and
              "This computer is ready.\nOnly ffmpeg is not there" in out, (out, problem, log_))
    rules.mkdir(exist_ok=True)
    with changed(nocturne, ROOT=root, RULES=rules), changed(nocturne.os, geteuid=lambda: 1000):
        (rules / nocturne.RULE).write_text("an older rule")
        older = nocturne.rights()
        shutil.copy(TOOLS / nocturne.RULE, rules)
        check("an older rule is renewed, and the same one left alone", str(root / "tools" / nocturne.RULE) in shlex.split(older) and not nocturne.rights(), older)
    out, problem, log_, _ = attempt("window", APT="gcc")
    check("the programs could not be installed: it says what to type", problem and f"sudo apt-get install {get}" in problem and log_[2:] == [apt + get, "update", apt + get] and
          "Setting up" in problem, (out, problem, log_))
    for knows, how, what in (("no", {}, "the window was closed"), ("late", {}, "nobody came to the window"), ("no", {"window": False}, "neither a window nor a terminal"),
                             ("no", {"window": False, "terminal": True}, "a wrong password in the terminal")):
        out, problem, log_, took = attempt(knows, **how)
        check(f"{what}: it ends, and says what to type", problem and f"\n  {usb.NOCTURNE} setup\n" in problem and log_ == [] and took < 20, (out, problem, log_, took))
    with changed(usb.shutil, which=lambda _: None), changed(usb.sys, platform="linux"):
        check("a computer that installs programs in a way nobody knows here", usb.installer("libusb", "rar") == ("", "") and "bsdtar or unrar" in usb.how_to_install("rar"))


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t).resolve()
        dist = Path(sys.argv[1]).resolve()
        scripts(dist, tmp)
        sources(tmp / "sources", dist)
        elsewhere(tmp / "elsewhere", dist)
        how_far()
        pieces(tmp)
    print(f"{failed} failed")
    sys.exit(failed > 0)


if __name__ == "__main__":
    main()
