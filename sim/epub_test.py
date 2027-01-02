#!/usr/bin/env python3
"""EPUB in Books: what the player makes of such a book by itself, the first time it is opened (os/src/epubapp.c). Books that are made up here, whole, damaged, cut off,
while reads fail, the storage is full or the power goes (epub.c); then in the whole system, on both storages, beside a song, and what becomes of the files.
What is in the texts tools/test_book.py looks at: it compares them with those of the computer's converter.
epub_test.py [seed [rounds]]      ONLY=alone or whole; SOME="alarm|radio" = only what has this in its name, of those in the whole system; ROUNDS=N damaged books"""
import os, random, re, struct, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import test_book as made
from rows import APP, ENTRY
from wakes import chip

JOBS = min(int(os.environ.get("JOBS", 4)), 8)
seed, rounds = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("SEED", 1)), int(sys.argv[2]) if len(sys.argv) > 2 else int(os.environ.get("ROUNDS", 240))
ONLY, SOME = os.environ.get("ONLY", ""), os.environ.get("SOME", "")
subprocess.run(["make", "-s", "-C", HERE, "epub", "sim"], check=True)
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0"}
MTOOLS = {**os.environ, "MTOOLS_SKIP_CHECK": "1"}
MARK = re.search(rb'#define MADE_MARK "(....)"', (HERE.parent / "os/src/epub.h").read_bytes())[1]  # the texts end with that
failed = 0


def report(name, bad):
    global failed
    failed += bool(bad)
    print(("FAIL " if bad else "ok   ") + name + (f": {bad}" if bad else ""), flush=True)


# ---------- books ----------

def books(r):
    """{name: the bytes of an EPUB}"""
    a, b = made.prose(r, 40), made.prose(r, 300)
    chapters = {f"c{i:02d}.xhtml": f"<h1>Chapter {i}</h1><h2>{made.prose(r, 1)[:30]}</h2>" + "".join(f"<p>{made.prose(r, 5)}</p>" for _ in range(12)) for i in range(1, 31)}
    nav = "".join(f'<li><a href="{n}">Chapter {i}</a></li>' for i, n in enumerate(chapters, 1))
    notes = {"one.xhtml": "<h1>One</h1>" + "".join(f'<p>{made.prose(r, 2)}<a epub:type="noteref" href="notes.xhtml#n{i}" id="r{i}">{i}</a></p>' for i in range(300)),
             "notes.xhtml": "<h1>Notes</h1>" + "".join(f'<aside epub:type="footnote" id="n{i}"><p><a href="one.xhtml#r{i}">{i}</a> {made.prose(r, 1)}</p></aside>' for i in range(300))}
    odd = {"first.xhtml": "<p>The Old Mill<br/>by<br/>Ann Other" + "<br/>a" * 40 + "</p>", "one.xhtml": f"<h1>One</h1><table><tr><td>a</td><td>{a}</td></tr></table><ul><li>x<ol><li>y</li></ol></li></ul><pre>  {b}\n\n  {a}</pre><p>{b * 4}</p><p>&#x1f600;&bogus;&#0;&#xffffffff;<b><i>{a}</b></i>"}
    old = "".join(f'<navPoint id="n{i}"><navLabel><text>{i}. {made.prose(r, 1)[:20]}</text></navLabel><content src="c{i:02d}.xhtml"/></navPoint>' for i in range(1, 31))
    return {"many chapters": made.packed(made.epub(chapters, nav=nav)), "old": made.packed(made.epub(chapters, ncx=old, title="An Old One")), "notes": made.packed(made.epub(notes, order=["one.xhtml", "notes.xhtml"])),
            "odd": made.wide(made.packed(made.epub(odd)), 3, r, b"before it", b"behind it"), "short": made.packed(made.epub({"one.xhtml": f"<h1>One</h1><p>{a}</p>"})), "no pages": made.packed({"mimetype": "application/epub+zip", "a": "b" * 5000}),
            "pictures": made.packed(made.epub({"one.xhtml": '<img src="a.jpg"/>'}))}


def alone(*args, **env):
    r = subprocess.run(["nice", HERE / "epub", *map(str, args)], env={**ENV, **env}, capture_output=True, text=True, errors="replace")
    return r.returncode, (r.stdout + r.stderr[:1500]).strip() or f"it ended with {r.returncode}"  # what the sanitizers say goes elsewhere: limit.h


def test_alone(d, pool):
    files = []
    for name, data in {**books(random.Random(seed)), "locked": made.locked()}.items():
        files.append(d / f"{name}.epub")
        files[-1].write_bytes(data)
    good = files[:5]

    def same_beside(f):
        one, two = d / f"{f.stem}.1", d / f"{f.stem}.2"
        r = alone("make", f, one) or alone("make", f, two, RADIO="1")
        alone("make", f, two, RADIO="1")
        return "" if not r[0] and one.read_bytes() == two.read_bytes() else r[1] or "another text"
    for f, bad in zip(good, pool.map(same_beside, good)):
        report(f"{f.stem}: the same text beside the radio, which leaves less memory", bad)
    for f, (status, out) in zip(good, pool.map(lambda f: alone("power", f, SEED=str(seed)), good)):
        report(f"{f.stem}: {out}" if not status else f"{f.stem}: loss of power, and a moment without an answer", status and out)

    def small(n):  # its files stand at other places in the archive's list each time
        f = d / f"small{n}.epub"
        f.write_bytes(made.packed(made.epub({"p" * n + ".xhtml": "<h1>One</h1><p>It was a small book.</p>", "z.xhtml": "<p>That was all.</p>"})))
        status, out = alone("make", f, d / f"small{n}.txt")
        return f"a name of {n} letters: {out}" if status else ""
    report("small books, however long the names of their files are", "; ".join(filter(None, pool.map(small, range(1, 150)))))
    each = max(rounds // JOBS, 1)
    for status, out in pool.map(lambda i: alone("fuzz", each, seed * 1000000 + i * each, *files), range(JOBS)):
        report(f"damaged books: {out}" if not status else "damaged books", status and out)


# ---------- in the whole system ----------

def do(key, n=1, wait=200): return f"{key},wait:{wait}," * n


SHELF = f"expect:app={APP['bookshelf']},expect:text=Books$,"  # the books to choose from


def way(ms=120):
    """From Home over More to the shelf of books"""
    return do("down", 2, ms) + f"play,wait:{3 * ms},expect:screen=11," + do("next", ENTRY["books"], ms) + f"play,wait:{6 * ms}," + SHELF


START = "wait:3500,"
LIST = START + way()
SONG = START + "play,wait:500,play,wait:500,play,wait:3000,expect:speaker," + do("back", 3, 900) + "wait:1500,expect:screen=0," + way(400)
READS = "until:text=Menu$,"  # the button on the first page of a book, for a moment
ASKED = "play,wait:300," + do("m") + "expect:text=Delete$,play,wait:300,down,wait:200,play,"  # the last entry of the reader's menu, above the first
DELETE = ASKED + "until:text=Books$," + SHELF
NAME, TEXT = "/Books/The Old Mill.epub", "/Books/The Old Mill.A02"


def sim(image, steps, **env):
    """At the end the shelf has the time to find out that a book has no cover: jacket_test.py is for that"""
    r = subprocess.run(["nice", HERE / "sim", image, steps + "wait:2500"], env={**ENV, **{k: str(v) for k, v in env.items()}}, capture_output=True, cwd=HERE)
    out, err = r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    return "" if not r.returncode and "done:" in out else (out[-300:] + err[:700] or f"it ended with {r.returncode}")


def card(d, name, files, mb=60, cluster=1):
    img = d / f"{name}.img"
    with open(img, "wb") as f:
        f.truncate(mb << 20)
    subprocess.run(["mkfs.fat", "-F", "32", "-s", str(cluster), img], check=True, stdout=subprocess.DEVNULL)
    subprocess.run([HERE / "sim", img, "put", *(str(x) for pair in files for x in pair)], check=True, stdout=subprocess.DEVNULL, env=ENV)
    return img


def builtin(d, name, *files):
    """The player's own storage, formatted as its maker does it"""
    img = d / f"{name}.own"
    with open(img, "wb") as f:
        f.truncate(100 << 20)
    subprocess.run(["mkfs.fat", "-S", "1024", "-F", "32", img], check=True, stdout=subprocess.DEVNULL)
    for f, to in files:
        subprocess.run(["mmd", "-D", "s", "-i", img, "::" + to.split("/")[0]], env=MTOOLS, capture_output=True)
        subprocess.run(["mcopy", "-i", img, f, "::" + to], check=True, env=MTOOLS)
    return img


def listed(img):
    """What is on a card: {path: bytes}"""
    out = subprocess.run([HERE / "sim", img, "ls"], capture_output=True, text=True, env=ENV).stdout
    return {x.rsplit(" ", 2)[0]: int(x.rsplit(" ", 2)[1]) for x in out.split("\n") if x.count(" ") >= 2 and x.startswith("/")}


def within(img, path):
    return subprocess.run([HERE / "sim", img, "get", path], capture_output=True, env=ENV).stdout


def text_in(b):
    """The text in what was made of a book (os/src/epub.h). Its end tells how long it is. Behind it may be what the book is called, or the end that the text
    had before its cover came, and then the rows of that. None: that is not whole"""
    length = struct.unpack("<I", b[-4:])[0] if b[-16:-12] == MARK else len(b)
    between = len(b) - 16 - length
    note = b[length:length + between % 320]
    return b[:length] if between >= 0 and (not note or note[:2] == b"# " or note[:4] == MARK and len(note) == 16) else None


def left_over(img, want):
    """The draft is gone, and the text is there, or not"""
    now = listed(img)
    if any(x.upper().endswith(".TMP") for x in now):
        return f"the draft is still there: {now}"
    return "" if bool(TEXT in now and text_in(within(img, TEXT))) == want else f"{'no' if want else 'a'} text: {now}"


def opened(d, f, text):
    img = card(d, "opened", [(f, NAME)])
    bad = sim(img, LIST + "play,wait:300,expect:text=Getting ready$,expect:stare<700," + READS + "back,wait:900," + SHELF + "play,wait:700,expect:text=Menu$,play,wait:300,down,wait:300,expect:text=Chapters$,play,wait:900,expect:text=5 ,")
    if bad or (bad := left_over(img, True)):
        return bad
    got = within(img, TEXT)
    return "" if text_in(got) == text else f"another text: {got[:60]!r} of {len(got)} bytes"


def left_early(d, f, text):
    img = card(d, "early", [(f, NAME)])
    return sim(img, LIST + "play,wait:900,expect:text=Stop$,back,wait:900," + SHELF) or left_over(img, False) or sim(img, LIST + "play,wait:300," + READS) or left_over(img, True)


def beside_song(d, f, text):
    img = card(d, "song", [(f, NAME), (d / "a.mp3", "/Music/a.mp3")])
    bad = sim(img, SONG + "forget,play,wait:600,until:text=The music waits$,expect:hush<9000," + READS + "wait:1500,expect:speaker,forget,next,wait:600,expect:text=\u034fChapter 1$,back,wait:1200," + SHELF + "expect:speaker,")
    return bad or left_over(img, True)


def paused_song(d, f, text):
    """It stays paused, and Home asks whether it is to go on"""
    img = card(d, "paused", [(f, NAME), (d / "a.mp3", "/Music/a.mp3")])
    return sim(img, START + "play,wait:500,play,wait:500,play,wait:3000,play,wait:600," + do("back", 3, 900) + "wait:1500," + way(400) + "forget,play," + READS + "wait:1500,expect:hush<900000,back,wait:900,") or left_over(img, True)


def changed(d, f, text):
    """Another book under the same name: its own text is made"""
    other = d / "other.epub"
    other.write_bytes(made.packed(made.epub({"one.xhtml": f"<h1>Another</h1><p>{made.LONG[3]}</p>"}, title="Another Book")))
    img = card(d, "changed", [(f, NAME)])
    bad = sim(img, LIST + "play," + READS)
    subprocess.run([HERE / "sim", img, "put", other, NAME], check=True, stdout=subprocess.DEVNULL, env=ENV)
    bad = bad or sim(img, LIST + "play," + READS) or left_over(img, True)
    return bad or ("" if b"Another Book" in within(img, TEXT)[:40] else "the old text is still there")


def earlier(d, f, text):
    """A text that an earlier version has made: the number of its format is another one, and its title tells the author, too. It is made anew without a word, and the
    book opens on the page where it was left, although all of it stands a little further on now"""
    img, old = card(d, "earlier", [(f, NAME)]), d / "earlier.A02"

    def put(change):
        b = within(img, TEXT)
        length = struct.unpack("<I", b[-4:])[0]
        now, mark = change(b[:length], b[-16:-12])
        old.write_bytes(now + b[length:-16] + mark + b[-12:-4] + struct.pack("<I", len(now)))
        subprocess.run([HERE / "sim", img, "put", old, TEXT], check=True, stdout=subprocess.DEVNULL, env=ENV)

    def page(steps):
        """(what goes wrong, the words on the page at the end)"""
        r = subprocess.run(["nice", HERE / "sim", img, steps + "texts"], env=ENV, capture_output=True, cwd=HERE)
        out = r.stdout.decode("utf-8", "replace")
        rows = [x for x in out[out.rfind("texts "):].split("\n")[0][6:].split("|") if len(x) > 12]
        return "" if not r.returncode and len(rows) > 2 else out[-300:] + r.stderr.decode("utf-8", "replace")[:500], rows
    if bad := sim(img, LIST + "play," + READS + "back,wait:900,"):
        return bad
    put(lambda s, mark: (s.replace(b"# The Old Mill\n", b"# The Old Mill - Ann Example\n", 1), mark))
    bad, was = page(LIST + "play," + READS + do("next", 30, 250) + "wait:2500,back,wait:900," + SHELF + "play,wait:1500,")
    if bad:
        return bad
    put(lambda s, mark: (s, b"EPB2"))
    bad, now = page(LIST + f"play,wait:300,expect:text=Getting ready$,until:text={was[0].split(',')[0].strip()},wait:900,")  # no page but the first has a button
    return bad or ("" if now == was else f"another page: {was} {now}") or left_over(img, True) or ("" if text_in(within(img, TEXT)) == text else "the old text is still there")


def deleted(d, f, text):
    img = card(d, "deleted", [(f, NAME), (f, "/Books/Z.epub")])
    bad = sim(img, LIST + "play," + READS + DELETE)
    now = listed(img)
    return bad or ("" if NAME not in now and TEXT not in now and "/Books/Z.epub" in now else f"{now}")


def own_storage(d, f, text):
    """Without a card; and if that cannot be written, on the card"""
    own = builtin(d, "own", (f, "Books/The Old Mill.epub"))
    get = lambda path: subprocess.run(["mcopy", "-i", own, "::" + path, "-"], capture_output=True, env=MTOOLS).stdout
    bad = sim("none", LIST + "play,wait:300," + READS + "back,wait:900,play,wait:700,expect:text=Menu$,", BUILTIN=own, BUILTIN_WRITE=0)
    if bad or text_in(get("Books/The Old Mill.A02")) != text or get("A02BOOKS.TMP"):
        return bad or "not the text that was expected"
    own = builtin(d, "shut", (f, "Books/The Old Mill.epub"))
    bad = sim("none", LIST + "play,until:text=No room$,expect:text=Insert an SD card$,back,wait:900," + SHELF, BUILTIN=own)
    if bad:
        return "nothing can be written: " + bad
    img = card(d, "help", [(f, "/x.dat")])
    bad = sim(img, LIST + "play,wait:300," + READS + "back,wait:900,play,wait:700,expect:text=Menu$,", BUILTIN=own) or left_over(img, True)
    if bad or text_in(within(img, TEXT)) != text:
        return bad or "another text on the card"
    own = builtin(d, "protected", (f, "Books/The Old Mill.epub"))  # the book can't be deleted: then its text stays, too, and is read on
    subprocess.run(["mattrib", "-i", own, "+r", "::Books/The Old Mill.epub"], check=True, env=MTOOLS)
    bad = sim("none", LIST + "play," + READS + ASKED + "until:text=Can't delete it$,wait:4000,back,wait:600,forget,next,wait:600,expect:text=\u034fChapter 1$,", BUILTIN=own, BUILTIN_WRITE=0)
    return bad or ("" if text_in(get("Books/The Old Mill.A02")) == text else "a book that is still there has lost its text")


def no_room(d, f, text):
    img = card(d, "full", [(f, NAME)])
    big = d / "big.dat"
    with open(big, "wb") as x:
        x.truncate(max(subprocess_free(img) - 20000, 0))
    subprocess.run([HERE / "sim", img, "put", big, "/big.dat"], check=True, stdout=subprocess.DEVNULL, env=ENV)
    return sim(img, LIST + "play,until:text=No room$,expect:text=Can't save: is it full?$,back,wait:900," + SHELF) or left_over(img, False)


def subprocess_free(img):
    out = subprocess.run(["mdir", "-i", img, "::"], capture_output=True, text=True, env=MTOOLS).stdout
    return int("".join(c for c in out.strip().split("\n")[-1] if c.isdigit()) or 0)


def says_why(d, f, text):
    bad = ""
    for name, data, head, words in (("locked", made.locked(), "Locked", "Only the shop's own app can open it"), ("damaged", f.read_bytes()[:-500], "Can't read it", "Copy it once more"),
                                    ("pictures", books(random.Random(1))["pictures"], "Only pictures", "There is no text in this book")):
        (d / f"{name}.x").write_bytes(data)
        img = card(d, f"why {name}", [(d / f"{name}.x", NAME)])
        bad = bad or sim(img, LIST + f"play,until:text={head}$,expect:text={words}$,back,wait:900," + SHELF) or left_over(img, False)
    (d / "empty.x").touch()  # on a slow card
    img = card(d, "why empty", [(d / "empty.x", NAME)])
    return bad or sim(img, LIST + "play,wait:6000,expect:text=Can't read it$,back,wait:3000,", SECTOR=20000) or left_over(img, False)


def reads_fail(d, f, text):
    """All of them, for a while: it does not try for ever, and once they work again the book opens"""
    img = card(d, "fails", [(f, NAME)])
    return sim(img, LIST + "play,wait:300,err:1,wait:20000,expect:text=Can't read it$,expect:text=Open it once more$,err:0,wait:500,back,wait:900," + SHELF + "play," + READS) or left_over(img, True)


def a_moment(d, f, text):
    """For a moment nothing can be read, wherever in the book that is: nobody calls it damaged, and it opens"""
    r = random.Random(seed)
    for i in range(8):
        img, when = card(d, f"moment{i}", [(d / "long.epub", NAME)]), f"play,wait:{r.randrange(50, 1500)},once:{r.randrange(1, 30)}:{r.choice((3, 4, 6, 9))},"
        if bad := sim(img, LIST + when + READS) or left_over(img, True):
            return f"{when} {bad}"
    return ""


def from_files(d, f, text):
    img = card(d, "files", [(f, "/a.epub")])
    steps = START + do("down", 2, 120) + "play,wait:360," + do("next", ENTRY["files"], 120) + "play,wait:1500,play,wait:900,"
    return sim(img, steps + "expect:text=a.epub$,play," + READS + "back,wait:1500,expect:text=a.epub$,")


def long_book(f):
    """One that takes some seconds"""
    r = random.Random(seed + 1)
    f.write_bytes(made.packed(made.epub({f"c{i:02d}.xhtml": f"<h1>Chapter {i}</h1>" + "".join(f"<p>{made.prose(r, 5)}</p>" for _ in range(150)) for i in range(1, 25)}, title="A Long One")))


ON_AIR = START + "ladder:700," + do("next", 4, 120) + "expect:sel=4,play,wait:9000,expect:air=3,"
FROM_AIR = "back,wait:400,next,wait:200,play,wait:400,expect:screen=11," + do("next", ENTRY["books"], 120) + "play,wait:900," + SHELF


def beside_radio(d, f, text):
    """It plays on, and leaves less memory: the text is the same"""
    img = card(d, "radio", [(f, NAME)])
    bad = sim(img, ON_AIR + FROM_AIR + "gaps:new,play,wait:300,expect:text=Getting ready$," + READS + "expect:air=3,expect:wired,gaps:0,back,wait:900," + SHELF + "expect:air=3,") or left_over(img, True)
    return bad or ("" if text_in(within(img, TEXT)) == text else "another text than in silence")


def beside_silence(d, f, text):
    """The headphones have paused the radio while its own page is not open. So it may go on at any moment, also while the book is made ready, and a song ends it: its code
    has to be in its place all the time"""
    img, run = card(d, "silence", [(f, NAME), (d / "a.mp3", "/Music/a.mp3")]), d / "silencerun.img"
    silent = START + "ladder:700,next,wait:150,play,wait:4500,expect:bt=5,back,wait:300," + do("next", 3, 120) + "play,wait:9000,expect:air=3," + FROM_AIR + "btkey:46,wait:500,expect:air=0,play,"
    plays = "btkey:46,wait:3000,expect:air=3,expect:headphones,"
    for steps in (READS + plays, "wait:400,expect:text=Getting ready$," + plays + READS + "expect:air=3,",
                  READS + "back,wait:900," + SHELF + do("back", 2, 400) + "expect:screen=0," + do("prev", 3, 200) + "expect:sel=0,play,wait:500,play,wait:500,play,wait:3000,expect:screen=100,expect:headphones,"):
        subprocess.run(["cp", img, run], check=True)
        if bad := sim(run, silent + steps, BTPAIRED=1) or left_over(run, True):
            return bad
        if text_in(within(run, TEXT)) != text:
            return "another text than in silence"
    return ""


def beside_recording(d, f, text):
    """That needs all the memory, and nothing may end it"""
    img = card(d, "tape", [(f, NAME)])
    return sim(img, ON_AIR + "m,wait:150,down,wait:150,play,wait:3000,expect:text=0:0," + FROM_AIR + "play,until:text=No room for it$,expect:text=Not while something is recorded$,wait:2000,expect:air=3,back,wait:900," + SHELF +
               "expect:air=3,expect:wired,") or left_over(img, False)


def alarm(d, f, text):
    """It rings, and goes; then the book is there"""
    img = card(d, "alarm", [(d / "long.epub", NAME), (d / "a.mp3", "/Music/a.mp3")])
    ring = "clock:2026-12-29 06:59:59" + chip("2026-12-29 07:00") + ",play,wait:900,expect:text=Getting ready$,wait:2500,expect:rings=1,wait:1000,ladder:560,wait:2600,ladder:837,wait:3000,expect:rings=0,"
    return sim(img, LIST + ring + READS + "back,wait:900," + SHELF) or left_over(img, True)


def pulled(d, f, text):
    """The card is pulled out meanwhile. When it is there again the book can be opened as if nothing had been"""
    img = card(d, "pulled", [(d / "long.epub", NAME)])
    bad = sim(img, LIST + "play,wait:900,expect:text=Getting ready$,cardout,wait:3000,expect:text=Card removed$,cardin,wait:4000,expect:light,")
    return bad or sim(img, LIST + "play," + READS) or left_over(img, True)


def any_keys(d, f, text):
    """What is on the display is always up to date, and at the end the books are there, and texts that are whole"""
    img = d / "keys.img"
    base = card(d, "keysbase", [(f, NAME), (d / "long.epub", "/Books/A.epub"), (f, "/Books/Two/b.epub"), (d / "a.mp3", "/Music/a.mp3")])
    for i in range(4):
        subprocess.run(["cp", base, img], check=True)
        bad = sim(img, (SONG if i % 2 else LIST) + "rand:500,wait:3000,", SEED=seed + i, REDRAW=1, KEYS="1,2,3,4,4,4,6,6,5,7,8,10", CARD=i // 2)
        if bad and not re.search(r"^(POWER OFF|RESTART)$", bad, re.M):  # the keys may switch it off: that is a clean end, too
            return f"SEED={seed + i}: {bad}"
        for path in (x for x in listed(img) if x.endswith(".A02")):
            got = within(img, path)
            if got[-16:-12] == MARK and text_in(got) is None:
                return f"SEED={seed + i}: {path} is not whole"
    return ""


def told(d, f, text):
    """The shelf tells the author, and how long it still takes, as of any other book"""
    img = card(d, "told", [(f, NAME)])
    return sim(img, LIST + "play," + READS + do("next", 4) + "wait:2500,back,wait:3500," + SHELF + "expect:text=Ann Example$,expect:text=* left$,")


def power_cut(d, f, text):
    """The card as it was after a write: nothing else on it suffers, what looks like a text is one, and the book opens"""
    base, run, log = card(d, "cut", [(f, NAME), (f, "/Other/keep.dat")], 40), d / "cutrun.img", d / "cut.log"
    subprocess.run(["cp", base, run], check=True)
    if bad := sim(run, LIST + "play," + READS + "back,wait:900,", WLOG=log):
        return bad
    w, size = log.read_bytes(), f.stat().st_size
    n, r = len(w) // 516, random.Random(seed)
    look = {*range(n - 12, n), *r.sample(range(n), min(n, 40))}
    tries = {*r.sample(sorted(look), 4)}
    with open(base, "r+b") as x:
        for i in range(n):
            x.seek(int.from_bytes(w[i * 516:i * 516 + 4], "little") * 512)
            x.write(w[i * 516 + 4:i * 516 + 516])
            if i not in look:
                continue
            x.flush()
            now = listed(base)
            if now.get(NAME) != size or now.get("/Other/keep.dat") != size:
                return f"after write {i + 1} of {n}: {now}"
            got = within(base, TEXT) if now.get(TEXT) else b""
            if text_in(got) not in (None, b"", text):
                return f"after write {i + 1} of {n}: a text that is not whole looks as if it were"
            if i in tries:
                subprocess.run(["cp", base, run], check=True)
                if (bad := sim(run, LIST + "play," + READS + "back,wait:900,") or left_over(run, True)) or text_in(within(run, TEXT)) != text:
                    return f"after write {i + 1} of {n} the book does not open: {bad}"
    r = subprocess.run(["fsck.fat", "-n", base], capture_output=True, text=True)
    return r.stdout if r.returncode else ""


WHOLE = {"the first time it is made ready, the second time it opens at once": opened, "Back while it is made ready: nothing stays behind": left_early, "beside a song, which waits and goes on": beside_song,
         "beside a paused song, which stays paused": paused_song, "another book under the same name": changed, "a text that an earlier version has made": earlier, "Delete takes the text along": deleted, "the player's own storage, and if that is closed": own_storage,
         "a full card": no_room, "why it can't be read": says_why, "every read fails for a while": reads_fail, "a moment in which nothing can be read": a_moment, "from Files, and back to it": from_files, "loss of power": power_cut,
         "beside the radio, which plays on": beside_radio, "and beside one that is paused, and may go on at any moment": beside_silence, "not beside a recording": beside_recording, "an alarm meanwhile": alarm, "the card is pulled out meanwhile": pulled,
         "any keys": any_keys, "what the shelf tells": told}


def test_whole(d, pool):
    f = d / "mill.epub"  # what several scenes put on their cards is there before the first of them begins: they run at the same time
    f.write_bytes(books(random.Random(seed))["many chapters"])
    long_book(d / "long.epub")
    alone("make", f, d / "mill.txt")
    text = (d / "mill.txt").read_bytes()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"anoisesrc=seed={seed}:d=300:a=0.4:r=44100", "-ac", "2", "-b:a", "128k", d / "a.mp3"], check=True)
    chosen = {name: test for name, test in WHOLE.items() if any(o in name for o in SOME.split("|"))}
    for name, bad in zip(chosen, pool.map(lambda test: test(d, f, text), chosen.values())):
        report(name, bad)


with tempfile.TemporaryDirectory(prefix="epub-") as tmp, ThreadPoolExecutor(JOBS) as pool:
    for name, test in ("alone", test_alone), ("whole", test_whole):
        if ONLY in ("", name):
            test(Path(tmp), pool)
print("all passed" if not failed else f"{failed} failed")
sys.exit(failed > 0)
