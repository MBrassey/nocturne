#!/usr/bin/env python3
"""The covers of EPUBs that the player makes by itself, while the shelf of Books rests on one (os/src/bookcover.c): every kind of JPEG and PNG, wherever a book says which
picture it is, beside a text or before there is one; beside a song, with a card that is full, locked, pulled out, or without power after any sector; and damaged books.
jacket_test.py [seed [damaged books]]      SOME="song|power" = only what has this in its name; ROUNDS=N damaged books"""
import io, os, random, re, struct, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageStat

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import cover
import pictures
import test_book as made
from rows import APP, ENTRY
from wakes import EVERY, alm, wake

JOBS = min(int(os.environ.get("JOBS", 4)), 8)
seed = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("SEED", 1))
damaged_n = int(sys.argv[2]) if len(sys.argv) > 2 else int(os.environ.get("ROUNDS", 60))
SOME = os.environ.get("SOME", "")
subprocess.run(["make", "-s", "-C", HERE, "epub", "sim"], check=True)
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0"}
MTOOLS = {**os.environ, "MTOOLS_SKIP_CHECK": "1"}
ROW = cover.ACROSS // 4 * 10  # bytes of a row of blocks
END = struct.Struct("<4s3I")  # struct made_from


def do(key, n=1, wait=200): return f"{key},wait:{wait}," * n


def way(ms=120, to="books", shelf="bookshelf"):
    """From Home over More to the shelf of books, or to another one"""
    return do("down", 2, ms) + f"play,wait:{3 * ms},expect:screen=11," + do("next", ENTRY[to], ms) + f"play,wait:{6 * ms},expect:app={APP[shelf]},"


START = "wait:3500,"
LIST = START + way()
SONG = START + "play,wait:500,play,wait:500,play,wait:3000,expect:speaker," + do("back", 3, 900) + "wait:1500,expect:screen=0," + way(400)
REST = "wait:9000,"  # one is found, unpacked and made meanwhile


def sim(image, steps, **env):
    r = subprocess.run(["nice", HERE / "sim", image, steps + "wait:60"], env={**ENV, **{k: str(v) for k, v in env.items()}}, capture_output=True, cwd=HERE)
    out, err = r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    return "" if not r.returncode and "done:" in out else (out[-300:] + err[:900] or f"it ended with {r.returncode}")


def put(img, *files):
    subprocess.run([HERE / "sim", img, "put", *(str(x) for pair in files for x in pair)], check=True, stdout=subprocess.DEVNULL, env=ENV)


def card(d, name, files, mb=60, cluster=1):
    img = d / f"{name}.img"
    with open(img, "wb") as f:
        f.truncate(mb << 20)
    subprocess.run(["mkfs.fat", "-F", "32", "-s", str(cluster), img], check=True, stdout=subprocess.DEVNULL)
    put(img, *files)
    return img


def listed(img):
    """What is on a card: {path: bytes}"""
    out = subprocess.run([HERE / "sim", img, "ls"], capture_output=True, text=True, env=ENV).stdout
    return {x.rsplit(" ", 2)[0]: int(x.rsplit(" ", 2)[1]) for x in out.split("\n") if x.count(" ") >= 2 and x.startswith("/")}


def within(img, path):
    return subprocess.run([HERE / "sim", img, "get", path], capture_output=True, env=ENV).stdout


# ---------- books, and what becomes of them ----------

def drawn(r, w, h):
    """A picture with areas, edges and thin lines"""
    far = [tuple(r.randrange(256) for _ in range(3)) for _ in range(2)]
    p = Image.linear_gradient("L").resize((w, h))
    p = Image.composite(*(Image.new("RGB", (w, h), c) for c in far), p)
    pen, color = ImageDraw.Draw(p), lambda: tuple(r.randrange(256) for _ in range(3))
    for _ in range(6):
        x, y = r.randrange(w), r.randrange(h)
        (pen.ellipse if r.random() < .5 else pen.rectangle)((x - w // 5, y - h // 9, x + w // 5, y + h // 9), fill=color())
    for i in range(5):
        pen.line((0, r.randrange(h), w, r.randrange(h)), fill=color(), width=max(w // 90, 1))
    return p


def jpeg(picture, **how):
    b = io.BytesIO()
    picture.save(b, "JPEG", **{"quality": 88, **how})
    return b.getvalue()


def packed(files, plain=False):
    """The archive; plain: its pictures are not packed once more"""
    import zipfile
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data, zipfile.ZIP_STORED if name == "mimetype" or (plain and name.endswith(("jpg", "png"))) else zipfile.ZIP_DEFLATED)
    return b.getvalue()


ITEM = '<item id="{}" href="{}" media-type="image/jpeg"{}/>'


def book(pictures, items, pages=None, plain=False, **k):
    """An EPUB with these files and entries in its list of them"""
    files = made.epub(pages or {"one.xhtml": f"<h1>Chapter 1</h1><p>{made.LONG[0]}</p>"}, more={f"OEBPS/{n}": data for n, data in pictures.items()}, **k)
    files["OEBPS/content.opf"] = files["OEBPS/content.opf"].replace("</manifest>", items + "</manifest>")
    return packed(files, plain)


def simple(data, **k):
    name = "c.jpg" if data[:1] == b"\xff" else "c.png"
    return book({name: data}, ITEM.format("c", name, ' properties="cover-image"').replace("jpeg", "jpeg" if name == "c.jpg" else "png"), **k)


def finished(b):
    """Its end is the last that is written. Without that it counts for nobody, and is made once more"""
    return b[-16:-12] == cover.MARK


def parts(b):
    """What lies beside a book: (its text, its cover)"""
    if len(b) < 16:
        raise ValueError(f"{len(b)} bytes")
    mark, _, _, length = END.unpack(b[-16:])
    if mark != cover.MARK or length > len(b) - 16:
        raise ValueError(f"its end is {b[-16:]}")
    n = (len(b) - 16 - length) // ROW * ROW
    return b[:length], b[len(b) - 16 - n:len(b) - 16]


def head(b):
    """What the book is called, before its cover"""
    text, blocks = parts(b)
    return b[len(text):len(b) - 16 - len(blocks)]


def painted(blocks):
    """The picture that is in these blocks"""
    p = Image.new("RGB", (cover.ACROSS, len(blocks) // ROW * 4))
    at = p.load()
    for i in range(len(blocks) // 10):
        a, b = struct.unpack_from("<HH", blocks, i * 10)
        mix, one, other = int.from_bytes(blocks[i * 10 + 4:i * 10 + 10], "little"), cover.shown(a), cover.shown(b)
        for k in range(16):
            m = cover.MIX[mix >> 3 * k & 7]
            at[i % 32 * 4 + k % 4, i // 32 * 4 + k // 4] = tuple(round(x + (y - x) * m) for x, y in zip(one, other))
    return p


def off(blocks, picture):
    """How far that is from the picture, of 255: the mean of all colors. What would be 85.5 rows high may be squeezed into 85, as the computer does it, or it keeps
    its proportions and loses half a row, as on the player: the one that is nearer counts"""
    picture, got = picture.convert("RGB"), painted(blocks)
    high = round(picture.height * cover.ACROSS / picture.width)
    size = cover.ACROSS, min(high, cover.MOST) // 4 * 4
    if got.size != size:
        return 999
    wants = (picture.resize((cover.ACROSS, high), Image.LANCZOS).crop((0, 0, *size)),
             picture.resize(size, Image.LANCZOS, box=(0, 0, picture.width, min(size[1] * picture.width / cover.ACROSS, picture.height))))
    return min(sum(ImageStat.Stat(ImageChops.difference(got, want)).mean) / 3 for want in wants)


def shelf(d, name, books):
    """A card with these books in the order of their names, and the steps that rest on each of them"""
    files = []
    for i, data in enumerate(books):
        files.append((d / f"{name}{i}.epub", f"/Books/{i:02d}.epub"))
        files[-1][0].write_bytes(data)
    img = card(d, name, files)
    for f, _ in files:
        f.unlink()
    return img, LIST + REST + ("down," + REST) * (len(books) - 1)


def kinds(d):
    """Every kind of JPEG, packed once more or not: as good as what the computer makes of it"""
    r = random.Random(seed)
    usual = drawn(r, 600, 900)
    said = {"usual": (usual, {}), "no less color": (usual, {"subsampling": 0}), "half of it": (usual, {"subsampling": 1}), "in several scans": (usual, {"progressive": True}),
            "in several scans, no less color": (usual, {"progressive": True, "subsampling": 0}), "gray": (usual.convert("L"), {}), "gray in several scans": (usual.convert("L"), {"progressive": True}),
            "with its own tables": (usual, {"optimize": True, "quality": 97}), "it begins again now and then": (usual, {"restart_marker_rows": 2}), "very small": (drawn(r, 90, 131), {}),
            "very large": (drawn(r, 1600, 2560), {"progressive": True}), "wide": (drawn(r, 900, 601), {}), "a long strip": (drawn(r, 300, 1700), {}), "odd sizes": (drawn(r, 613, 877), {"subsampling": 2})}
    books = [simple(jpeg(p, **how), plain=i % 2) for i, (p, how) in enumerate(said.values())]
    img, steps = shelf(d, "kinds", books)
    bad = sim(img, steps, REDRAW=1)
    for i, (name, (p, how)) in enumerate(said.items()):
        if bad:
            return bad
        text, blocks = parts(within(img, f"/Books/{i:02d}.A02"))
        mine, best = off(blocks, p), off(cover.blocks(cover.pixels(jpeg(p, **how))), p)
        if text or mine > best * 1.5 + 1:
            bad = f"{name}: {mine:.1f} of 255 off, and the computer's {best:.1f}; {len(blocks) // ROW} rows"
    return bad


def pngs(d):
    """Every kind of PNG, packed once more or not. One whose rows are too long for the memory keeps its solid"""
    r = random.Random(seed + 3)
    usual, narrow = drawn(r, 600, 900), drawn(r, 90, 131)
    said = {"usual": (usual, {}), "1600x2400, as they come with most books": (drawn(r, 1600, 2400), {"level": 9}), "partly clear": (usual, {"kind": 6}), "one color is clear": (usual, {"clear": True}),
            "16 bits": (usual, {"bits": 16}), "16 bits, partly clear": (usual, {"kind": 6, "bits": 16}), "gray": (usual, {"kind": 0}), "gray, partly clear": (usual, {"kind": 4}), "gray, 16 bits": (usual, {"kind": 0, "bits": 16}),
            "4 grays": (usual, {"kind": 0, "bits": 2}), "black and white": (usual, {"kind": 0, "bits": 1}), "a table": (usual, {"kind": 3}), "a table, some of it clear": (usual, {"kind": 3, "clear": True}),
            "a table of 16": (usual, {"kind": 3, "bits": 4}), "in passes": (usual, {"laced": 1}), "in passes, a table of 4": (usual, {"kind": 3, "bits": 2, "laced": 1}), "not packed": (usual, {"level": 0}), "pieces of 13 bytes": (narrow, {"idat": 13}),
            "very small": (narrow, {}), "wide": (drawn(r, 900, 601), {}), "a long strip": (drawn(r, 300, 1700), {}), "odd sizes": (drawn(r, 613, 877), {"kind": 6}), "1600x2560, partly clear": (drawn(r, 1600, 2560), {"kind": 6}),
            "the widest": (drawn(r, 2193, 2900), {}), "too wide": (drawn(r, 2194, 2900), {})}
    drawings = [pictures.png(p, on=(255, 255, 255), **how) for p, how in said.values()]
    img, _ = shelf(d, "pngs", [simple(data, plain=i % 2) for i, (data, _) in enumerate(drawings)])
    if bad := sim(img, LIST + "down,".join(f"wait:{4000 + len(data) // 80}," for data, _ in drawings), REDRAW=1):  # a draft is written, 4 ms for each sector
        return bad
    for i, (name, (_, see)) in enumerate(zip(said, drawings)):
        text, blocks = parts(within(img, f"/Books/{i:02d}.A02"))
        p = Image.fromarray(see.clip(0, 255).round().astype(np.uint8))
        mine, best = off(blocks, p) if blocks else 0, off(cover.blocks(cover.pixels(pictures.png(p)[0])), p)
        if text or mine > best * 1.5 + (1 if "passes" not in name else 5) or bool(blocks) == (name == "too wide"):
            bad += f"{name}: {mine:.1f} of 255 off, and the computer's {best:.1f}; {len(blocks) // ROW} rows. "
    return bad


def ways(d):
    """However a book says which picture is on its cover. A name in the archive may be written in another way than in the book's own list"""
    red, blue = (jpeg(Image.new("RGB", (300, 450), c)) for c in ("red", "blue"))
    b = io.BytesIO()
    Image.new("RGB", (300, 450), "red").save(b, "PNG")
    both, start, one = ITEM.format("x", "r.jpg", "") + ITEM.format("y", "pics/b%20ig.jpg", ""), ["a.xhtml", "one.xhtml"], f"<h1>Chapter 1</h1><p>{made.LONG[0]}</p>"
    pictures, first = {"r.jpg": red, "pics/b ig.jpg": blue, "r.png": b.getvalue(), "s.png": b.getvalue()[:300]}, '<img alt="" src="pics/b%20ig.jpg"/>'
    guide = '<guide><reference type="cover" title="C" href="a.xhtml"/></guide>'
    png = '<item id="{}" href="r.png" media-type="image/png"{}/>'
    of = lambda items=both, pages=None, **k: book(pictures, items, pages, **k)
    no_box = made.epub({"one.xhtml": one}, more={"OEBPS/r.jpg": red})
    del no_box["META-INF/container.xml"]
    no_box["OEBPS/content.opf"] = no_box["OEBPS/content.opf"].replace("</manifest>", both.replace('"x"', '"x" properties="cover-image"') + "</manifest>")
    late = made.epub({"one.xhtml": one}, more={"OEBPS/r.jpg": red})  # what is its cover stands behind the list of files
    late["OEBPS/content.opf"] = re.sub("(<metadata.*?</metadata>)(.*)(</package>)", r'<metadata/>\2<metadata><meta content="x" name="cover"/></metadata>\3', late["OEBPS/content.opf"]).replace("</manifest>", both + "</manifest>")
    said = {
        "EPUB 3": (of(both.replace('"x"', '"x" properties="cover-image"')), "red"),
        "EPUB 2": (of(meta='<meta name="cover" content="y"/>'), "blue"),
        "EPUB 2, the file instead of its number": (of(meta='<meta name="cover" content="OEBPS/r.jpg"/>'), "red"),
        "said behind the list of files": (packed(late), "red"),
        "a page for it": (of(pages={"one.xhtml": one, "a.xhtml": f"<div>{first}</div>"}, order=start, guide=guide), "blue"),
        "the picture instead of a page": (of(guide='<guide><reference href="r.jpg" type="cover"/></guide>'), "red"),
        "the first page is a drawing with it": (of(pages={"one.xhtml": one, "a.xhtml": '<svg xmlns:xlink="x"><image width="9" xlink:href="r.jpg"/></svg>'}, order=start), "red"),
        "only its name says it": (of(both.replace('"y"', '"my-Cover"')), "blue"),
        "no paper tells where the book's own is": (packed(no_box), "red"),
        "a page for it with much text": (of(pages={"one.xhtml": one, "a.xhtml": f"<div>{first}{made.LONG[1]}</div>"}, order=start[::-1], guide=guide), None),
        "a picture on a page with text": (of(pages={"one.xhtml": f"{first}<p>{made.LONG[0]}</p>"}), None),
        "nothing says it": (of(), None),
        "a drawing": (of('<item id="cover" href="r.jpg" media-type="image/svg+xml" properties="cover-image"/>'), None),
        "it is a PNG": (of(both + png.format("z", ' properties="cover-image"'), {"one.xhtml": one, "a.xhtml": first}, order=start), "red"),
        "a page for it, with a PNG": (of(png.format("z", ""), {"one.xhtml": one, "a.xhtml": '<img src="r.png"/>'}, order=start), "red"),
        "a damaged PNG, and another picture on the first page": (of(both + png.replace("r.png", "s.png").format("z", ' properties="cover-image"'), {"one.xhtml": one, "a.xhtml": first}, order=start), None),
        "a damaged one": (book({"c.jpg": red[:300]}, ITEM.format("cover", "c.jpg", "")), None),
        "one that is not there": (of(ITEM.format("cover", "c.jpg", "")), None),
        "no archive": (b"It was late, and it rained." * 99, None),
        "nothing at all": (b"", None),
    }
    img, steps = shelf(d, "ways", [data for data, _ in said.values()])
    if bad := sim(img, steps, REDRAW=1):
        return bad
    before = listed(img)
    for i, (name, (data, want)) in enumerate(said.items()):
        beside = within(img, f"/Books/{i:02d}.A02")
        text, blocks = parts(beside)
        if head(beside) != (b"" if name in ("no archive", "nothing at all", "said behind the list of files") else b"# The Old Mill\n#### Ann Example\n"):
            return f"{name}: it is called {head(beside)}"
        mean = ImageStat.Stat(painted(blocks)).mean if blocks else []
        good = not blocks if not want else len(blocks) == 40 * ROW and max(abs(a - b) for a, b in zip(mean, (255, 0, 0) if want == "red" else (0, 0, 255))) < 9
        if text or not good:
            return f"{name}: {len(blocks) // ROW} rows of {[round(x) for x in mean]}"
    log = d / "ways.log"
    log.touch()
    return sim(img, steps.replace(REST, "wait:1500,"), WLOG=log) or ("" if listed(img) == before and not log.stat().st_size else f"it was looked for once more: {log.stat().st_size // 516} sectors")


def called(d):
    """What a book is called, and who has written it, stands on the shelf before anybody has opened it, whatever its file is called"""
    picture, steps, again, files = jpeg(drawn(random.Random(seed), 300, 450)), "", "", []
    said = {"pg2701-images-3": ("Moby &amp; Dick", "Melville, Herman, 1819-1891", "Moby & Dick", "Herman Melville"), "q": ("Война и мир", "Лев Толстой", "Война и мир", "Лев Толстой"),
            "r": ("紅樓夢", "曹雪芹", "紅樓夢", "曹雪芹"), "s": ("Dusk;", "Ann One</dc:creator><dc:creator>Ben Two", "Dusk", "Ann One, Ben Two"), "t": ("x" * 300, "Ann " + "One " * 60, "x", "")}
    for i, (name, (title, author, one, other)) in enumerate(said.items()):
        f = d / f"called{i}.epub"
        f.write_bytes(simple(picture, title=title, author=author, plain=i % 2))
        files.append((f, f"/Books/{name}.epub"))
        shown = f"expect:text={one},expect:text={other.partition(',')[0]},down,"  # a comma ends a step
        steps += f"wait:400,expect:notext={one}$,forget,{REST}{shown}" if one != "x" else REST + "down,"
        again += f"wait:900,{shown}" if one != "x" else ""
    img = card(d, "called", files)
    if bad := sim(img, LIST + steps, REDRAW=1):
        return bad
    for name, (_, _, one, other) in said.items():
        is_called, want = head(within(img, f"/Books/{name}.A02")), f"# {one}\n#### {other}\n".encode()
        if is_called != want and not (one == "x" and len(is_called) <= 300 and is_called.startswith(b"# " + b"x" * 190)):
            return f"{name}: {is_called}"
    return sim(img, LIST + again)


def once(d):
    """A book that does not say what it is called has the name of its file, and there, as in some titles, stands the author, too. He is told once: below the title.
    So it is as soon as the book is on the shelf, when its cover is there, and when its text is there"""
    picture, files, steps, opens = jpeg(drawn(random.Random(seed), 300, 450)), [], "", ""
    books = {"Edda Fallow - Mill": ("", "Fallow, Edda", "Mill", "Edda Fallow"), "Hill - Nora Hale": ("", "", "Hill", "Nora Hale"), "Road - Edda Fallow": ("", "Edda Fallow", "Road", "Edda Fallow"),
             "y": ("Edda Fallow - Well", "Edda Fallow", "Well", "Edda Fallow"), "z": ("Tree - Ann One", "Ann One", "Tree", "Ann One")}
    for i, (name, (title, author, one, other)) in enumerate(books.items()):
        f = d / f"once{i}.epub"
        f.write_bytes(simple(picture, title=title, author=author))
        files.append((f, f"/Books/{name}.epub"))
        shown = f"expect:text={one}$,expect:text={other}$,"
        steps += f"wait:900,{'' if title else shown}forget,{REST}{shown}forget,down,"
        opens += f"wait:900,{shown}play,{READS}forget,back,wait:1500,{shown}forget,down,"
    img = card(d, "once", files)
    if bad := sim(img, LIST + steps, REDRAW=1) or sim(img, LIST + opens, REDRAW=1):
        return bad
    for name, (_, author, one, other) in books.items():
        is_called, want = within(img, f"/Books/{name}.A02"), f"# {one}\n#### {other}\n" if author else f"# {name}\n"
        if not is_called.startswith(want.encode()):
            return f"{name}: {is_called[:60]}"


def archives(d):
    """Archives of all kinds, packed or not: the cover is found in each of them"""
    r = random.Random(seed)
    ps = [drawn(r, 300, 450) for _ in range(8)]
    img, steps = shelf(d, "archives", [made.wide(simple(jpeg(p), plain=i % 2), i // 2, r, bytes(r.choice((0, 77))), bytes(r.randrange(3000))) for i, p in enumerate(ps)])
    bad = sim(img, steps)
    for i, p in enumerate(ps if not bad else ()):
        bad = bad or ("" if off(parts(within(img, f"/Books/{i:02d}.A02"))[1], p) < 12 else f"kind {i // 2}, {'packed' if i % 2 == 0 else 'not packed'}: another cover, or none")
    return bad


def one_book(d, name, r=None, png=False, **how):
    """(the file, its picture): one with a few chapters"""
    r = r or random.Random(seed + 7)
    p, f = drawn(r, 600, 900), d / f"{name}.epub"
    pages = {f"c{i}.xhtml": f"<h1>Chapter {i}</h1>" + "".join(f"<p>{made.prose(r, 5)}</p>" for _ in range(9)) for i in range(1, 9)}
    f.write_bytes(simple(pictures.png(p, **how)[0] if png else jpeg(p, **how), pages=pages))
    return f, p


BOOK, BESIDE = "/Books/A.epub", "/Books/A.A02"
READS = "until:text=Menu$,"


def whole(img, p, text=None):
    """Everything is there, and no draft"""
    now = listed(img)
    if any(x.upper().endswith(".TMP") for x in now):
        return f"a draft is still there: {now}"
    if BESIDE not in now:
        return f"there is no cover: {now}"
    got, blocks = parts(within(img, BESIDE))
    if text is not None and got != text:
        return f"another text of {len(got)} bytes, not {len(text)}"
    return "" if (off(blocks, p) < 12 if p else not blocks) else f"the cover has {len(blocks) // ROW} rows and is {off(blocks, p) if p else 0:.1f} off"


def text_of(d, f):
    out = f.with_suffix(".txt")
    subprocess.run([HERE / "epub", "make", f, out], env=ENV, check=True, stdout=subprocess.DEVNULL)
    return out.read_bytes()


def both_orders(d):
    """First the cover, and then the text; or first the text. The cover dawns by itself, and looks then as it always will; and the book opens at once"""
    f, p = one_book(d, "orders")
    text, one, two = text_of(d, f), card(d, "first", [(f, BOOK)]), card(d, "then", [(f, BOOK)])
    at_once = f"back,wait:900,expect:app={APP['bookshelf']},play,wait:700,expect:text=Menu$,"
    look = lambda n: f"wait:3000,shot:{d}/orders{n}.ppm,"
    bad = sim(one, LIST + REST + look(0) + "back,wait:900,play,wait:1500," + look(1) + "play,wait:300,expect:text=Getting ready$," + READS + at_once, REDRAW=1) or whole(one, p, text)
    bad = bad or sim(two, LIST + "play,wait:300,expect:text=Getting ready$," + READS + at_once + "back,wait:900," + REST + look(2) + at_once.partition("wait:900,")[2], REDRAW=1) or whole(two, p, text)
    a, b, c = ((d / f"orders{n}.ppm").read_bytes() if not bad else b"" for n in range(3))
    return bad or ("" if a == b else "it does not look as it will later") or ("" if len({a, c}) == 2 else "how long it takes is not told")


def others(d):
    """A folder is a pile with the cover of the book on top of it; and a book that takes the place of another one does not keep its cover, nor its text"""
    (f, p), (g, q) = one_book(d, "others"), one_book(d, "others2", random.Random(seed + 9))
    img, pile = card(d, "others", [(f, "/Books/Saga/A.epub"), (g, "/Books/Tales/B.epub")]), "/Books/{}.A02"
    if bad := sim(img, LIST + REST + "down," + REST, REDRAW=1):
        return bad
    for name, picture in ("Saga/A", p), ("Tales/B", q):
        if off(parts(within(img, pile.format(name)))[1], picture) > 12:
            return f"{name}: a pile without its cover"
    run = card(d, "another", [(f, BOOK)])
    for first in REST, "play," + READS + "back,wait:900," + REST:
        if bad := sim(run, LIST + first) or whole(run, p):
            return bad
        for path, data, picture in (BOOK, g, q), (BOOK, f, p):
            subprocess.run(["mdel", "-i", run, "::" + path], check=True, env=MTOOLS)
            put(run, (data, path))
            if bad := sim(run, LIST + REST) or whole(run, picture, b""):
                return f"another book in its place: {bad}"
    return ""


def beside_song(d):
    """While something plays nothing is made; once it is over, it is"""
    f, p = one_book(d, "song")
    img = card(d, "song", [(f, BOOK), (d / "a.mp3", "/Music/a.mp3")])
    if bad := sim(img, SONG + "gaps:new," + REST + "expect:speaker,gaps:0,"):
        return bad
    if any(x.endswith((".A02", ".TMP")) for x in listed(img)):
        return "something was made beside a song"
    short = d / "short.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", d / "a.mp3", "-t", "12", "-c", "copy", short], check=True)
    # nor between two of them, if some can't be played
    (d / "bad.mp3").write_bytes(bytes(70000))
    few = card(d, "few", [(f, BOOK), (short, "/Music/a.mp3"), *((d / "bad.mp3", f"/Music/b{i}.mp3") for i in range(9)), (d / "a.mp3", "/Music/c.mp3")])
    if bad := sim(few, SONG + "wait:12000,expect:speaker,expect:playing=1,"):
        return bad
    if any(x.endswith((".A02", ".TMP")) for x in listed(few)):
        return "something was made between two songs"
    # one that is there already ends, and the next one begins while the cover is being made
    ends = card(d, "ends", [(f, BOOK), (short, "/Music/a.mp3")])
    return sim(ends, SONG + "wait:12000," + REST) or whole(ends, p, b"")


def beside_silence(d):
    """The headphones are pulled out, and the radio is silent. But it may go on at any moment, and its code lies where the covers are made: so none is before it has ended"""
    f, p = one_book(d, "silence")
    img = card(d, "silence", [(f, BOOK)])
    radio = START + "ladder:700," + do("next", 4, 120) + "expect:sel=4,play,wait:9000,expect:air=3,back,wait:400,next,wait:200,play,wait:400,expect:screen=11," + do("next", ENTRY["books"], 120)
    radio += f"play,wait:700,expect:app={APP['bookshelf']},ladder:837,wait:500,expect:air=0," + REST
    if bad := sim(img, radio):
        return bad
    if any(x.endswith((".A02", ".TMP")) for x in listed(img)):
        return "something was made where the radio has its code"
    ended = do("back", 2, 400) + "expect:screen=0," + do("next", 1, 200) + "play,wait:500,expect:screen=10,back,wait:500,expect:screen=0," + do("prev", 1, 200) + "play,wait:400,expect:screen=11,"  # More still has Books
    return sim(img, radio + ended + f"play,wait:700,expect:app={APP['bookshelf']}," + REST) or whole(img, p, b"")


def song_again(d):
    """A song is over, and a button of the headphones begins another one while a cover is being made: no gap, and the cover comes after it"""
    f, p = one_book(d, "again")
    short, r = d / "again.mp3", random.Random(seed)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", d / "a.mp3", "-t", "14", "-c", "copy", short], check=True)
    img, run = card(d, "again", [(f, BOOK), (short, "/Music/a.mp3")]), d / "againrun.img"
    begins = START + "next,play,wait:4500,expect:bt=5,back,wait:900,prev,wait:300," + SONG.removeprefix(START).replace("speaker", "headphones")
    for ms, slow in (r.randrange(20, 900), 300), (r.randrange(300, 1700), 4000):
        subprocess.run(["cp", "--sparse=always", img, run], check=True)
        again = f"until:playing=0,wait:{ms},gaps:new,btkey:44,wait:3000,expect:playing=1,gaps:0,back,wait:900,expect:app={APP['bookshelf']},wait:4000,gaps:0,until:playing=0,"
        if bad := sim(run, begins + again + REST, BTPAIRED=1, REDRAW=1, SECTOR=slow) or whole(run, p, b""):
            return f"after {ms} ms, {slow} us a sector: {bad}"
    return ""


def quick(d):
    """Any button at any moment of the work: no draft stays, and what is there is whole"""
    f, p = one_book(d, "quick")
    g, _ = one_book(d, "quick2", random.Random(seed + 8), progressive=True)
    h, q = one_book(d, "quick3", random.Random(seed + 9), png=True)
    images, run = [card(d, f"quick{i}", files) for i, files in enumerate(([(f, BOOK), (g, "/Books/B.epub")], [(h, BOOK), (f, "/Books/B.epub")]))], d / "quickrun.img"
    r = random.Random(seed)
    for i in range(18):
        img = images[i % 2]
        subprocess.run(["cp", "--sparse=always", img, run], check=True)
        ms, key = r.randrange(20, 2500), r.choice(["down", "m", "back", "play", "next", "prev"])
        out = {"back": "", "play": "until:text=Menu$,back,wait:900,"}.get(key, "")
        bad = sim(run, LIST + f"wait:{ms},{key},wait:300,{out}" + ("back,wait:900," if key != "back" else ""), REDRAW=1)
        now = listed(run)
        if bad or any(x.upper().endswith(".TMP") for x in now):
            return f"{key} after {ms} ms: {bad or now}"
        for path in (x for x in now if x.endswith(".A02")):
            parts(within(run, path))
        if i > 15 and (bad := sim(run, LIST + REST + "down," + REST) or whole(run, (p, q)[i % 2])):
            return f"after {key} after {ms} ms: {bad}"
    return ""


def anything(d):
    """Buttons, headphones, the battery, a cable and a computer at it, in any order, and it ends at any moment, perhaps while a book is being opened: nothing is taken
    for whole that is not, and in the end all covers are there"""
    r, files, pictures = random.Random(seed + 20), [(d / "a.mp3", "/Music/a.mp3")], {}
    for i in range(4):
        f, p = one_book(d, f"any{i}", r, **({}, {"progressive": True}, {"png": True}, {"png": True, "kind": 3})[i])
        files.append((f, f"/Books/{i}.epub"))
        pictures[f"/Books/{i}.A02"] = p
    img, run = card(d, "any", files), d / "anyrun.img"
    for i in range((damaged_n + 7) // 8):
        subprocess.run(["cp", "--sparse=always", img, run], check=True)
        keys = r.choice(("3,4", "3,4,3,4,1,2,6", "1,2,3,4,5,6"))
        bad = sim(run, LIST + "rand:400,wait:3000,", REDRAW=1, EVENTS=1, KEYS=keys, SEED=seed * 100 + i)
        if bad and not re.search(r"^(POWER OFF|REBOOT STOCK|RESTART)$", bad, re.M):
            return f"round {i}, buttons {keys}: {bad}"
        now = listed(run)
        for path, b in ((x, within(run, x)) for x in pictures if x in now):
            if finished(b) and parts(b)[1] and off(parts(b)[1], pictures[path]) > 12:
                return f"round {i}, buttons {keys}: {path} seems to be whole, but is {off(parts(b)[1], pictures[path]):.1f} off"
        subprocess.run(["mdel", "-i", run, "::/A02OS.CFG"], env=MTOOLS, capture_output=True)  # whatever was set: Home is as it was
        if bad := sim(run, LIST + do("m", 5, 300) + "wait:9000,down," * 5):
            return f"after round {i}, buttons {keys}: {bad}"
        then = listed(run)
        if any(x.upper().endswith(".TMP") for x in then):
            return f"after round {i}, buttons {keys}: {then}"
        for path, p in pictures.items():
            if path.replace(".A02", ".epub") in then and (path not in then or off(parts(within(run, path))[1], p) > 12):
                return f"after round {i}, buttons {keys}: no {path}, or another cover: {then}; before that {now}"
    return ""


def no_end(d):
    """What lies beside the book is not whole, as if the power had gone while it was written. Whoever finds it takes it as nothing: the shelf makes the cover anew, and
    who opens the book gets its text"""
    f, p = one_book(d, "end")
    text, img, run, r = text_of(d, f), card(d, "end", [(f, BOOK)]), d / "endrun.img", random.Random(seed)
    if bad := sim(img, LIST + "play," + READS + "back,wait:900," + REST) or whole(img, p, text):
        return bad
    good, some = within(img, BESIDE), d / "some.a02"
    for name, b in {"nothing": b"", "a few bytes": good[-15:], "only the text": good[:len(text)], "cut anywhere": good[:r.randrange(len(text), len(good) - 16)], "nothing but zeros": bytes(len(good)),
                    "the end of another book": good[:-12] + struct.pack("<I", 1234) + good[-8:]}.items():
        some.write_bytes(b)
        for steps, want in (LIST + REST, b""), (LIST + "play," + READS + "back,wait:900," + REST, text):
            subprocess.run(["cp", "--sparse=always", img, run], check=True)
            subprocess.run(["mdel", "-i", run, "::" + BESIDE], check=True, env=MTOOLS)
            put(run, (some, BESIDE))
            if bad := sim(run, steps) or whole(run, p, want):
                return f"{name}, {'then it is opened' if want else 'and the shelf rests on it'}: {bad}"
    return ""


def between(d):
    """Something else comes at any moment of the work: no draft stays, and the cover comes as if nothing had been"""
    kinds = [one_book(d, f"between{i}", png=i) for i in (False, True)]  # a PNG is made where the sound of an alarm goes out from
    images, run, alarm, r = [card(d, f"between{i}", [(f, BOOK)]) for i, (f, _) in enumerate(kinds)], d / "betweenrun.img", d / "between.alm", random.Random(seed)
    alarm.write_bytes(alm(wake("7:00", EVERY)))
    answered = "ladder:560,wait:1300,ladder:837,wait:3800,expect:rings=0,"
    for name, steps, how in (("an alarm", "clock:2026-12-29 06:59:59,until:rings=1,wait:1700," + answered, {"CLOCK": "2026-12-28 09:00:00"}),
                             ("the power menu", "power,wait:900,back,wait:300,", {}), ("locked buttons, and no light", "power,wait:300,down,wait:120,play,wait:500,until:dark,wait:5000,playflag:1300,wait:1500,", {}),
                             ("a button of the headphones", "btkey:44,wait:900,", {}), ("switched off", "power,wait:300,play,wait:9000", {})):
        off = name == "switched off"
        for i in range(6):
            subprocess.run(["cp", "--sparse=always", images[i % 2], run], check=True)
            put(run, (alarm, "/A02OS.ALM"))
            ms, p = r.randrange(20, 1700), kinds[i % 2][1]
            bad = sim(run, LIST + f"wait:{ms}," + steps + (f"{REST}expect:app={APP['bookshelf']}," if not off else ""), REDRAW=1, **how)
            bad = "" if off and "POWER OFF" in bad else bad
            drafts = [x for x in listed(run) if x.upper().endswith(".TMP")]
            if bad := bad or (f"{drafts}" if drafts else "") or (sim(run, LIST + REST) if off else "") or whole(run, p, b""):
                return f"{name} after {ms} ms, {('JPEG', 'PNG')[i % 2]}: {bad}"
    return ""


def pulled(d):
    """The card is pulled out at any moment; when it is there again the cover is made as if nothing had been"""
    f, p = one_book(d, "pulled", progressive=True)
    img, run, r = card(d, "pulled", [(f, BOOK)]), d / "pulledrun.img", random.Random(seed)
    for i in range(8):
        subprocess.run(["cp", "--sparse=always", img, run], check=True)
        ms = r.randrange(20, 3000)
        if bad := sim(run, LIST + f"wait:{ms},cardout,wait:2500,cardin,wait:4000,expect:light," + way() * 0) or sim(run, LIST + REST) or whole(run, p, b""):
            return f"after {ms} ms: {bad}"
    return ""


def no_room(d):
    """Nothing is lost of the text that is there, and nothing stays of the work"""
    f, p = one_book(d, "full")
    text, img = text_of(d, f), card(d, "full", [(f, BOOK)])
    if bad := sim(img, LIST + "play," + READS):
        return bad
    out = subprocess.run(["mdir", "-i", img, "::"], capture_output=True, text=True, env=MTOOLS).stdout
    free, r = int("".join(c for c in out.strip().split("\n")[-1] if c.isdigit())), random.Random(seed)
    for left in 0, 5000, r.randrange(20000, 90000), 2 * f.stat().st_size:
        run, big = d / "fullrun.img", d / "big.dat"
        subprocess.run(["cp", "--sparse=always", img, run], check=True)
        with open(big, "wb") as x:
            x.truncate(max(free - left, 0))
        put(run, (big, "/big.dat"))
        if bad := sim(run, LIST + REST + "play,wait:700,expect:text=Menu$,"):
            return f"{left} bytes are free: {bad}"
        now = listed(run)
        if any(x.upper().endswith(".TMP") for x in now) or parts(within(run, BESIDE))[0] != text:
            return f"{left} bytes are free: {now}"
    return whole(run, p, text)


def other_place(d):
    """A book of the player's own, that nobody can write there: its cover goes onto the card. And a locked card stays as it is"""
    f, p = one_book(d, "other")
    img, own = card(d, "other", [(f, "/x.dat")]), d / "other.own"
    for write in None, 0:
        with open(own, "wb") as x:
            x.truncate(100 << 20)
        subprocess.run(["mkfs.fat", "-S", "1024", "-F", "32", own], check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["mmd", "-i", own, "::Books"], check=True, env=MTOOLS)
        subprocess.run(["mcopy", "-i", own, f, "::Books/A.epub"], check=True, env=MTOOLS)
        if bad := sim(img if write is None else "none", LIST + REST, BUILTIN=own, **({} if write is None else {"BUILTIN_WRITE": write})):
            return bad
        if write is None and (bad := whole(img, p, b"")):
            return f"on the card: {bad}"
    got = subprocess.run(["mcopy", "-i", own, "::Books/A.A02", "-"], capture_output=True, env=MTOOLS).stdout
    if off(parts(got)[1], p) > 12:
        return "another cover in the player itself"
    shut = card(d, "locked", [(f, BOOK)])
    before = listed(shut)
    return sim(shut, "readonly:1," + LIST + REST) or ("" if listed(shut) == before else "a locked card has changed")


def only_one(d):
    """A single book without a picture, or a single film, and a button is held: nothing goes by, and its sign and its name stay"""
    f = d / "alone.txt"
    f.write_text("Once upon a time\n" * 400)
    for name, *to in ("/Books/A.txt", "books", "bookshelf"), ("/Videos/A.avi", "videos", "shelf"):
        img = card(d, to[1], [(f, name)])
        for env in {}, {"REDRAW": 1}:
            if bad := sim(img, START + way(120, *to) + "ladder:400,wait:1200,expect:text=A$,ladder:837,wait:400,expect:text=A$,", **env):
                return f"{name}: {bad}"
    return ""


def no_code(d):
    """What makes covers can't be loaded, or nothing can be read for a while: the shelf goes on, and no draft stays"""
    (f, p), (png, _) = one_book(d, "code"), one_book(d, "codepng", png=True)
    img, run = card(d, "code", [(f, BOOK), (png, "/Books/B.epub")]), d / "coderun.img"
    for part, there in ("BCOVR", ()), ("BCOV0", ("B",)), ("BCOV1", ("A",)):  # what both need, what makes it from a JPEG, and from a PNG
        subprocess.run(["cp", "--sparse=always", img, run], check=True)
        if bad := sim(run, LIST + (REST + "down,") * 2 + REST + f"expect:app={APP['bookshelf']},", NOPART=part):  # the second time, too
            return f"{part} can't be read: {bad}"
        if sorted(x for x in listed(run) if x.endswith((".A02", ".TMP"))) != [f"/Books/{x}.A02" for x in there]:
            return f"{part} can't be read, and {listed(run)} is there"
    for ms in 700, 900, 1200, 1600:
        subprocess.run(["cp", "--sparse=always", img, run], check=True)
        here = f"unless:app={APP['bookshelf']},"  # as the card does not answer for so long, the shelf may be left
        if bad := sim(run, LIST + f"wait:{ms},err:1,wait:3000,err:0,wait:500,{here}play,{here}wait:1500,forget,down,wait:900,expect:text=B$,forget,down,wait:900,expect:text=A$,"):
            return f"nothing can be read after {ms} ms: {bad}"
    return sim(img, LIST + REST) or whole(img, p, b"")


def heard(d):
    """Nothing could be read for a while, or cannot just now: the button after that does what it always does. If that was long the shelf may be left"""
    shelf, files, r, run = f"app={APP['bookshelf']}", [one_book(d, f"heard{x}", random.Random(seed + i))[0] for i, x in enumerate("ABC")], random.Random(seed), d / "heardrun.img"
    img, leads = card(d, "heard", [(f, f"/Books/{x}.epub") for f, x in zip(files, "ABC")]), {"down": "text=B$", "next": "text=B$", "m": "text=C$", "prev": "text=C$", "play": f"app={APP['books']}"}
    for trouble in [f"err:1,wait:{r.randrange(1500, 4000)},err:0,wait:{r.randrange(900)}," for _ in range(12)] + [f"once:{r.choice((1, 1, 2, 3))}:{n}," for n in (1, 2, 4, 7, 11)]:
        ms, button = r.choice((700, 900, 1200, 1600, 6000)), r.choice([x for x in leads if x != "play" or "err" in trouble])  # a book that can't be read does not open
        subprocess.run(["cp", "--sparse=always", img, run], check=True)
        if bad := sim(run, LIST + f"wait:{ms},{trouble}unless:{shelf},play,unless:{shelf},wait:1500,forget,{button},wait:{9000 if button == 'play' else 4000},expect:{leads[button]},"):
            return f"{button} after {ms} ms and {trouble} {bad}"
    return ""


def power_cut(d):
    """The card as it was after a write: the book opens, its text is whole or is made anew, and the cover comes"""
    f, p = one_book(d, "cut")
    text, r, run, log = text_of(d, f), random.Random(seed), d / "cutrun.img", d / "cut.log"
    for with_text in 0, 1:
        base = card(d, f"cut{with_text}", [(f, BOOK), (f, "/Other/keep.dat")], 40)
        if with_text and (bad := sim(base, LIST + "play," + READS)):
            return bad
        subprocess.run(["cp", base, run], check=True)
        if bad := sim(run, LIST + REST, WLOG=log) or whole(run, p, text * with_text):
            return bad
        w, size = log.read_bytes(), f.stat().st_size
        n = len(w) // 516
        look = {*range(max(n - 45, 0), n), *r.sample(range(n), min(n, 15))}
        tries = {*r.sample(sorted(look), 5)}
        with open(base, "r+b") as x:
            for i in range(n):
                x.seek(int.from_bytes(w[i * 516:i * 516 + 4], "little") * 512)
                x.write(w[i * 516 + 4:i * 516 + 516])
                if i not in look:
                    continue
                x.flush()
                now = listed(base)
                if now.get(BOOK) != size or now.get("/Other/keep.dat") != size:
                    return f"after write {i + 1} of {n}: {now}"
                got = within(base, BESIDE) if now.get(BESIDE) else b""
                if got[-16:-12] == cover.MARK and (parts(got)[0] != text * with_text or (parts(got)[1] and off(parts(got)[1], p) > 12)):
                    return f"after write {i + 1} of {n}: what is not whole looks as if it were"
                if i in tries:
                    subprocess.run(["cp", base, run], check=True)
                    if bad := sim(run, LIST + "play," + READS + "back,wait:900," + REST) or whole(run, p, text):
                        return f"after write {i + 1} of {n}: {bad}"
        r_ = subprocess.run(["fsck.fat", "-n", base], capture_output=True, text=True)
        if r_.returncode:
            return r_.stdout
    return ""


def damaged(d):
    """Whatever is in a file: the shelf goes on, and no draft stays"""
    r = random.Random(seed)
    good = [simple(jpeg(drawn(r, 300, 450), progressive=i % 2 > 0), plain=i // 2 % 2) for i in range(4)]
    good += [simple(pictures.png(drawn(r, 200, 300), **how)[0], plain=i % 2) for i, how in enumerate(({}, {"kind": 3}, {"kind": 6, "laced": 1}, {"kind": 0, "bits": 4}))]
    bad = []
    for _ in range(damaged_n):
        b = bytearray(r.choice(good))
        for _ in range(r.choice((1, 3, 30))):
            at = r.randrange(len(b)) if r.random() < .5 else max(len(b) - r.randrange(1, 900), 0)
            b[at] = r.choice((0, 255, b[at] ^ 1 << r.randrange(8), r.randrange(256)))
        bad.append(bytes(b[:r.randrange(len(b))] if r.random() < .15 else b))
    for k in range(0, len(bad), 15):
        img, steps = shelf(d, f"damaged{k}", bad[k:k + 15])
        said = sim(img, steps.replace(REST, "wait:4000,"), REDRAW=1)
        now = listed(img)
        if said or any(x.upper().endswith(".TMP") for x in now):
            (Path(tempfile.gettempdir()) / "damaged.epub").write_bytes(bad[k])
            return f"of {k} and the next: {said or now}"
        img.unlink()
    return ""


ALL = {"every kind of JPEG, as good as the computer makes it": kinds, "every kind of PNG": pngs, "wherever the book says which one it is, and none is looked for once more": ways, "archives of all kinds": archives, "before the text, or after it": both_orders, "what it is called, before it was ever opened": called, "its author once, also if the name of its file tells him": once,
       "a pile of books, and another book in the place of one": others, "not beside a song, but after it": beside_song, "nor beside a radio that is paused": beside_silence, "a song begins again while it is made": song_again, "any button while it is made": quick, "anything at any time": anything, "what lies beside it is not whole": no_end, "an alarm meanwhile, the power menu, no light, or it is switched off": between, "the card is pulled out meanwhile": pulled, "a full card": no_room,
       "a book that lies where nothing can be written": other_place, "a single one, and a button is held": only_one, "its code can't be loaded, or nothing can be read": no_code, "a button after nothing could be read": heard, "loss of power": power_cut, "damaged books": damaged}

failed = 0
with tempfile.TemporaryDirectory(prefix="jacket-", dir=os.environ.get("TMPDIR")) as tmp, ThreadPoolExecutor(JOBS) as pool:
    d = Path(tmp)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"anoisesrc=seed={seed}:d=120:a=0.4:r=44100", "-ac", "2", "-b:a", "128k", d / "a.mp3"], check=True)

    def tried(test):
        try:
            return test(d)
        except ValueError as e:
            return f"what lies beside a book is not whole: {e}"
    chosen = {name: test for name, test in ALL.items() if any(o in name for o in SOME.split("|"))}
    for name, bad in zip(chosen, pool.map(tried, chosen.values())):
        failed += bool(bad)
        print(("FAIL " if bad else "ok   ") + name + (f": {bad}" if bad else ""), flush=True)
print("all passed" if not failed else f"{failed} failed")
sys.exit(failed > 0)
