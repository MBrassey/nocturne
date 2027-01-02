#!/usr/bin/env python3
"""Test of tools/book.py with books of every kind that are made here, then with traps and with thousands of damaged files.
Usage: tools/test_book.py [how many damaged files]. SHOW=1 prints what became of the books."""
import base64
import io
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book
from usb import Problem

ALL = tempfile.TemporaryDirectory(prefix="books-", ignore_cleanup_errors=True)  # it goes at the end, also if another test takes only a book from here
DIR = Path(ALL.name)
OUT = DIR / "out"
READER = Path(__file__).resolve().parent.parent / "sim/pages"  # the player's own program, if it was built: make -C sim pages
PLAYER = READER.with_name("epub")  # and the one that makes the text of an EPUB when nobody has done it on the computer (os/src/epubapp.c): make -C sim epub
MADE_MARK = re.search(rb'#define MADE_MARK "(....)"', (READER.parents[1] / "os/src/epub.h").read_bytes())[1]  # the end of what is made, and of a cover alone
SHOW = os.environ.get("SHOW")
failed = 0


def check(what, ok, more=""):
    global failed
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {what}" + (f"\n{more}" if not ok and more else ""), flush=True)


def made(name, data, code=None):
    """What becomes of a file: (name of the text, the text), or (None, what the reader is told)"""
    p = DIR / name
    p.write_bytes(data)
    try:
        to = book.convert(p, OUT, code=code)
        s = to.read_text("utf-8")
        to.unlink()
        return to.name, s
    except Problem as e:
        return None, str(e)
    finally:
        p.unlink()


def players(data, name="book.epub"):
    """What the player itself makes of an EPUB with this name: the text, or why there is none"""
    p, to = DIR / "book.epub", DIR / "players.txt"
    p.write_bytes(data)
    r = subprocess.run([PLAYER, "make", p, to], capture_output=True, text=True, env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0", "NAME": name})
    return to.read_text("utf-8") if not r.returncode else (r.stdout + r.stderr)[-300:].strip()


def found(s):
    """Does the player find the chapters that are meant?"""
    f, want, at = DIR / "found.txt", [], 0
    f.write_bytes(s.encode())
    for x in s.encode().split(b"\n"):
        m = re.match(b"##? ", x)
        want += [(at + m.end(), m.end() - 1)] if m else []
        at += len(x) + 1
    out = subprocess.run([READER, "show", "0", f], capture_output=True, text=True).stdout
    return [tuple(map(int, x.split()[1:])) for x in out.split("\n") if x.startswith("chapter ")] == want


def differs(what, got, want):
    a, b = got.split("\n"), (want.strip("\n") + "\n").split("\n")
    i = next((i for i in range(min(len(a), len(b))) if a[i] != b[i]), min(len(a), len(b)))
    check(f"the same on the player: {what}", a == b, f"     line {i + 1}\n     is     {(a[i:i + 1] or [None])[0]!r}\n     not    {(b[i:i + 1] or [None])[0]!r}")


def same(what, name, data, want, called=None, code=None, other=None):  # other: what the player makes of it, if that is not the same on purpose
    got = made(name, data, code)
    if SHOW:
        print(f"----- {what}: {got[0]}\n{got[1]}")
    want = want.strip("\n") + "\n"
    if got[1] != want or called and got[0] != called:
        a, b = got[1].split("\n"), want.split("\n")
        i = next((i for i in range(min(len(a), len(b))) if a[i] != b[i]), min(len(a), len(b)))
        check(what, False, f"     called {got[0]!r}, line {i + 1}\n     is     {(a[i:i + 1] or [None])[0]!r}\n     not    {(b[i:i + 1] or [None])[0]!r}")
    else:
        check(what, not READER.exists() or found(want), "     the player finds other chapters in it")
    if name == "x.epub" and PLAYER.exists():
        differs(what, players(data), other if other is not None else want)


def refused(what, name, data, says):
    got = made(name, data)
    check(what, got[0] is None and says in got[1], f"     {got}")


def packed(files):
    f = io.BytesIO()
    with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data if isinstance(data, bytes) else data.encode())
    return f.getvalue()


# ---------- something to read ----------

def prose(r, n, words="the river ran past an old mill where nobody had lived for years and light fell through its broken windows upon grass".split()):
    """n sentences"""
    out = []
    for _ in range(n):
        s = [r.choice(words) for _ in range(r.randint(6, 18))]
        out.append(" ".join(s).capitalize() + ".")
    return " ".join(out)


R = random.Random(1)
LONG = [prose(R, 40) for _ in range(12)]


# ---------- EPUB ----------

CONTAINER = '<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0"><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>'


def page(body, head=""):
    return f'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><head><title>x</title>{head}</head><body>{body}</body></html>'


def epub(pages, title="The Old Mill", author="Ann Example", nav=None, ncx=None, order=None, more=None, meta="", guide=""):
    """pages: {name: body}"""
    order = order or list(pages)
    items = "".join(f'<item id="p{i}" href="{n}" media-type="application/xhtml+xml"/>' for i, n in enumerate(sorted(pages)))
    where = {n: f"p{i}" for i, n in enumerate(sorted(pages))}
    files = {"mimetype": "application/epub+zip", "META-INF/container.xml": CONTAINER}
    if nav:
        items += '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        files["OEBPS/nav.xhtml"] = page(f'<nav epub:type="toc"><h2>Contents</h2><ol>{nav}</ol></nav><nav epub:type="page-list"><ol><li><a href="one.xhtml#p9">9</a></li></ol></nav>')
    if ncx:
        items += '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
        files["OEBPS/toc.ncx"] = f'<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><docTitle><text>{title}</text></docTitle><navMap>{ncx}</navMap></ncx>'
    refs = "".join(f'<itemref idref="{where[n.rstrip("!")]}"{" linear=" + chr(34) + "no" + chr(34) if n.endswith("!") else ""}/>' for n in order)
    files["OEBPS/content.opf"] = (f'<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{title}</dc:title>'
                                  f'<dc:creator>{author}</dc:creator>{meta}</metadata><manifest>{items}</manifest><spine toc="ncx">{refs}</spine>{guide}</package>')
    for n, body in pages.items():
        files["OEBPS/" + book.unquote(n)] = page(body)
    files.update(more or {})
    return files


def test_epub():
    a, b, c = LONG[0], LONG[1], LONG[2]
    files = epub({"one.xhtml": f'<section epub:type="chapter" id="c1"><h1>Chapter 1</h1><h2>The River</h2><p>{a}</p><p>Second&nbsp;one &amp; more &#8212; with <i>all</i> its<br/>lines.</p><hr/><p>After the line.</p></section>',
                  "two.xhtml": f"<h1>Chapter 2<br/>The Mill</h1><p>{b}</p><p>&#160;</p><p> </p><p>So it ended.</p>",
                  "a%20last.xhtml": f"<h1>Epilogue</h1><p>{c}</p>"},
                 order=["one.xhtml", "two.xhtml", "a%20last.xhtml"],
                 nav='<li><a href="one.xhtml#c1">Chapter 1: The River</a></li><li><a href="two.xhtml">Chapter 2 – The Mill</a></li><li><a href="a%20last.xhtml">Epilogue</a></li>')
    same("EPUB 3: pages in the order of the spine, chapters with their names", "x.epub", packed(files), f"""# The Old Mill
#### Ann Example
# Chapter 1
### The River
{a}
Second\xa0one & more — with all its\u2028lines.
* * *
After the line.
# Chapter 2
### The Mill
{b}

So it ended.
# Epilogue
{c}""", "The Old Mill - Ann Example.txt")

    files = epub({"title.html": "<h1>The Old Mill</h1><h2>by</h2><h2>Ann Example</h2><p>Published nowhere</p>",
                  "toc.html": '<h2>Contents</h2><p><a href="t1.html">I</a></p><p><a href="t2.html">II</a></p><p><a href="t3.html">III</a></p>',
                  "t1.html": f"<p class='h'>I</p><p>{a}</p>", "t2.html": f"<p class='h'>II</p><p>{b}</p>", "t3.html": f"<div><p>{c}</p></div>"},
                 order=["title.html", "toc.html", "t1.html", "t2.html", "t3.html"], author="Example, Ann",
                 ncx='<navPoint id="a"><navLabel><text>I</text></navLabel><content src="t1.html"/></navPoint><navPoint id="b"><navLabel><text>II</text></navLabel><content src="t2.html"/></navPoint>'
                     '<navPoint id="c"><navLabel><text>The Last Day</text></navLabel><content src="t3.html"/></navPoint>')
    same("EPUB 2: chapters from its list of contents, where the pages do not tell", "x.epub", packed(files), f"""# The Old Mill
#### Ann Example
Published nowhere
# I
{a}
# II
{b}
# The Last Day
{c}""", "The Old Mill - Ann Example.txt")

    notes = ('<section epub:type="footnotes"><h2>Notes</h2><aside epub:type="footnote" id="n1"><p><a href="one.xhtml#r1">1.</a> The first note.</p></aside>'
             '<aside epub:type="footnote" id="n2"><p>2. The second, <i>with more</i>.</p><p>And a second paragraph. <a href="one.xhtml#r2" epub:type="backlink">↩</a></p></aside></section>')
    files = epub({"one.xhtml": f'<h1>One</h1><p>{a}</p><p>Somebody said so<a epub:type="noteref" href="notes.xhtml#n1" id="r1"><sup>1</sup></a>, and somebody<sup><a href="notes.xhtml#n2" id="r2">2</a></sup> did not.</p><p>Later, 10<sup>3</sup> m² and H<sub>2</sub>O.</p>',
                  "two.xhtml": f"<h1>Two</h1><p>{b}</p>", "notes.xhtml": notes}, order=["one.xhtml", "two.xhtml", "notes.xhtml"])
    same("footnotes stand behind the paragraph they belong to", "x.epub", packed(files), f"""# The Old Mill
#### Ann Example
# One
{a}
Somebody said so[1], and somebody[2] did not.
[1] The first note.
[2] The second, with more. And a second paragraph.
Later, 10³ m² and H₂O.
# Two
{b}""")

    files = epub({"one.xhtml": f'''<h1>One</h1><p id="a1">{a}</p><p>As told below.<a href="#f1" id="b1">[1]</a> And again.<a href="#f2" id="b2">[2]</a></p><p>{b}</p><hr/>
<p id="f1"><a href="#b1">[1]</a> A note at the end of its chapter.</p><p id="f2"><a href="#b2">[2]</a> Another one.</p>''',
                  "two.xhtml": f'<h1>Two</h1><p>{c}</p><p>Look at <a href="one.xhtml#a1">chapter 1</a>, or page <a href="one.xhtml#a1">7</a>.</p>'})
    same("footnotes that nothing calls so, and links that are none", "x.epub", packed(files), f"""# The Old Mill
#### Ann Example
# One
{a}
As told below.[1] And again.[2]
[1] A note at the end of its chapter.
[2] Another one.
{b}
# Two
{c}
Look at chapter 1, or page 7.""")

    odd = (f'<style>p {{ color: red }}</style><script>document.write("<p>no")</script><h1><img src="l.png" alt="T"/>he Begin&shy;ning</h1><p><img alt="O" src="o.png"/>nce upon a time<span epub:type="pagebreak" id="p9" title="9">9</span> there was'
           f' a <ruby>漢<rp>(</rp><rt>kan</rt><rp>)</rp></ruby>.</p><p hidden="hidden">no</p><p style="display: none">no</p><span class="pagenum">[12]</span><ul><li>One<ul><li>Deeper</li></ul></li><li><p>Two</p></li></ul>'
           f'<ol start="3" type="a"><li>Third<li>Fourth</ol><table><tr><th>Day</th><td>Rain</td></tr><tr><td>Monday</td><td>Much</td></tr></table><p>{a}<p>{b}<svg><title>no</title><text>no</text></svg><blockquote>Said he:<br>“Well,<br>then.”</blockquote># no heading'
           '<p>ﬁne ﬂour e\u0301te\u0301</p><img src="p.jpg" alt="A picture of a mill"/>')
    all_of_it = (f"""# The Old Mill
#### Ann Example
# The Begin\xadning
Once upon a time there was a 漢(kan).
• One
– Deeper
• Two
c. Third
d. Fourth
Day | Rain
Monday | Much
{a}
{b}
Said he:\u2028“Well,\u2028then.”
#\u00a0no heading
fine flour été""")
    same("letters as pictures, lists, tables, soft hyphens, ligatures; nothing hidden", "x.epub", packed(epub({"one.xhtml": odd})), all_of_it,
         other=all_of_it.replace("été", "e\u0301te\u0301"))  # Books puts them together when it shows them

    files = epub({"one.html": f"<p>Erstes Kapitel</p><p>{a}</p><p>Zweites Kapitel</p><p>Am Fluss</p><p>{b}</p>", "two.html": f"<p>Drittes Kapitel</p><p>Buch 3 ging unter.</p><p>{c}</p>"})
    same("chapters that only their words tell", "x.epub", packed(files), f"""# The Old Mill
#### Ann Example
# Erstes Kapitel
{a}
# Zweites Kapitel
### Am Fluss
{b}
# Drittes Kapitel
Buch 3 ging unter.
{c}""")

    for before in "", "Hello.":  # a paragraph with a part of its name, and then a heading with all of it: that goes, and no heading is left in the book
        files = epub({"one.html": f"<p>{before}</p><p>Chapter One</p><h1>Chapter One of a Life</h1><p>It was dark.</p><p>{a}</p>"}, title="Chapter One of a Life")
        same(f"its name stands there twice{', below something else' * bool(before)}", "x.epub", packed(files), f"""# Chapter One of a Life
#### Ann Example
{before}
Chapter One
It was dark.
{a}""".replace("\n\n", "\n"))

    ends = "Poe, Edgar Allan</dc:creator> and"  # its author ends twice, and there is something between. The player looks for none in a list of contents
    for where, how, all_, one in ("", {"author": ends}, "Edgar Allan Poe", "Edgar Allan Poe"), (", in the list of contents", {
            "nav": f'<li><a href="one.html">One</a></li><li><dc:creator>{ends}</dc:creator></li>'}, "Ann Example, Edgar Allan Poe", "Ann Example"):
        same(f"its author ends twice{where}", "x.epub", packed(epub({"one.html": f"<h1>One</h1><p>{a}</p>"}, **how)), f"# The Old Mill\n#### {all_}\n# One\n{a}", other=f"# The Old Mill\n#### {one}\n# One\n{a}")

    play = "".join(f"<h2>{who}</h2><p>{prose(R, 1)}</p>" for _ in range(5) for who in ("BALLADYNA", "ALINA"))
    files = epub({"one.html": "<p>Who is in it</p>" * 12 + f"<h1>Act 1</h1>{play}", "two.html": f"<h1>Act 2</h1>{play}"}, title="Balladyna")
    name, s = made("x.epub", packed(files))
    check("who speaks in a play may have the name of the play", s.count("\n#### BALLADYNA\n") == s.count("\n#### ALINA\n") == 10, s[:600])
    if PLAYER.exists():
        differs("that, too", players(packed(files)), s)
    many = {f"c{i:02d}.html": f"<h2>Story {i}</h2>" + "".join(f"<h3>{t}</h3><p>{prose(R, 3)}</p>" for t in ("Morning", "Evening")) for i in range(12)}
    name, s = made("x.epub", packed(epub(many)))
    if PLAYER.exists():
        differs("short sections", players(packed(epub(many))), s)
    check("short sections are headings, but not in the list of chapters", s.count("\n# Story") == 12 and s.count("\n#### Morning") == s.count("\n#### Evening") == 12, s[:600])
    long = {f"c{i:02d}.html": f"<h2>Story {i}</h2>" + "".join(f"<h3>{t}</h3><p>{prose(R, 60)}</p>" for t in (f"Morning {i}", f"Evening {i}", "Note")) for i in range(12)}
    name, s = made("x.epub", packed(epub(long)))
    if PLAYER.exists():
        differs("long ones", players(packed(epub(long))), s)
    check("long ones are, but not the ones that are called the same", s.count("\n# Story") == 12 and s.count("\n## Morning") == s.count("\n## Evening") == s.count("\n#### Note") == 12, s[:600])
    parts = {"one.html": f"<h2>Part One</h2><h2>Chapter 1</h2><p>{a}</p><h2>Part Two</h2><h2>Chapter 2</h2><p>{a}</p>", "a.html": "<h2>Part One</h2><h2>Chapter 1</h2><h2>Part Two</h2><h2>Chapter 2</h2>", "z.html": "<h3>The End</h3>"}
    same("titles of parts stay, lists of chapters go, even if they look like titles", "x.epub", packed(epub(parts, order=["a.html", "one.html", "z.html"])), f"""# The Old Mill
#### Ann Example
# Part One
# Chapter 1
{a}
# Part Two
# Chapter 2
{a}
#### The End""")

    links = "".join(f'<p><a href="{n}.xhtml">{prose(R, 1)}</a></p>' for n in ("one", "two") for _ in range(6))
    motto = "Who has not heard of the old mill, and of all those who have never come back from it?"
    files = epub({"first.xhtml": f"<h1>The Old Mill</h1><h2>by Ann Example</h2><p>{motto}</p><p>So it is.</p><h2>Contents</h2>{links}", "one.xhtml": f"<h1>One</h1><p>{a}</p>", "two.xhtml": f"<h1>Two</h1><p>{b}</p>",
                  "z.xhtml": f"<h1>Words</h1><p>{c}</p><p>Mill, a house.</p>{links * 9}"}, order=["first.xhtml", "one.xhtml", "two.xhtml", "z.xhtml"])
    same("a page of links goes, but not what stands above them", "x.epub", packed(files), f"""# The Old Mill
#### Ann Example
{motto}
So it is.
# One
{a}
# Two
{b}
# Words
{c}
Mill, a house.""")

    files = epub({"one.xhtml": f"<h1>One</h1><p>{a}</p><table><tr><td>First<br/><br/>Second</td><td>Third</td></tr><tr><td>1</td><td>{b}<br/> <br/>Two<br/><br/><br/>Three</td><td>4</td></tr></table>"
                               f"<table><tr><td>{'<br/>'.join([b[:150]] * 5)}</td><td>5</td></tr><tr><td>6</td><td>7<br/>8</td></tr></table><p>{c}</p>"})
    same("a cell of a table with several paragraphs in it", "x.epub", packed(files), "\n".join(["# The Old Mill", "#### Ann Example", "# One", a, "First", "Second", "Third", "1", b, "Two", "Three", "4",
                                                                                              *[b[:150].strip()] * 5, "5", "6 | 7\u20288", c]))

    files = epub({"one.xhtml": f"<h1>One</h1><p>{a}</p><table><tr><td>Rain</td><td><hr/></td><td>Wind</td></tr><tr><td>Sun</td><td><ul><li>Light</li></ul></td></tr>"
                               f"<tr><td>Fog</td><td><p>Damp</p><ol><li>Cold</li><li>Dark</li></ol></td></tr><tr><td>Ice</td><td><table><tr><td>Hard</td></tr></table></td><td>Clear</td></tr>"
                               f"<tr><td>Snow</td><td>White</td></tr></table><p>{b}</p>"})
    same("a rule, a list and a table in the cells of a table", "x.epub", packed(files), "\n".join(["# The Old Mill", "#### Ann Example", "# One", a, "Rain", "* * *", "Wind", "Sun", "• Light", "Fog", "Damp", "1. Cold", "2. Dark",
                                                                                                  "Ice", "Hard", "Clear", "Snow | White", b]))
    for top, left in (("by</p><p>Ann Example", []), ("by<br/>Ann Example,", []), ("The Old Mill<br/>by</p><p>Ann Example", []), ("by</p><p>Bob Other", ["by", "Bob Other"]), ("by<br/>Bob Other", ["by\u2028Bob Other"]),
                      ("written by</p><p>Ann Example", []), ("Door</p><p>Door.</p><p>Ann Example", ["Door"]), ("Door</p><p>Door.</p><p>A door", ["Door", "Door.", "A door"])):
        files = epub({"one.xhtml": f"<p>The Old Mill</p><p>{top}</p>", "two.xhtml": f"<h1>Mill</h1><h2>Morning</h2><p>{a}</p><h1>Hill</h1><h2>Evening</h2><p>{b}</p>"})
        same(f'"by" goes only with the name of the writer: {top}', "x.epub", packed(files), "\n".join(["# The Old Mill", "#### Ann Example", *left, "# Mill", "## Morning", a, "# Hill", "## Evening", b]))
    files = epub({"one.xhtml": f"<h1>One</h1><p>by</p><p>J. Other (B.A.)</p><p>{a}</p><h1>Two</h1><p>{b}</p>"}, author="")
    same('"by" in a book that does not say who has written it', "x.epub", packed(files), "\n".join(["# The Old Mill", "# One", "by", "J. Other (B.A.)", a, "# Two", b]))

    files = epub({"one.xhtml": f"<p>The Old Mill²⁵</p><h1>One</h1><p>{a}</p><ol start='3'><li>Old stone by the river&nbsp;&nbsp;and light in night&nbsp;&nbsp;&nbsp;&nbsp;there</li><li>Rain&nbsp;&nbsp;here</li></ol><h1>Two</h1><p>{b}</p>"})
    same("the title with a small number, and blanks that do not break", "x.epub", packed(files), "\n".join(["# The Old Mill", "#### Ann Example", "# One", a, "3. Old stone by the river and light in night there",
                                                                                                            "4. Rain\xa0\xa0here", "# Two", b]))

    for left, want in (("<span class='pagenum'><small>12</span>", "Rain and light."), ("<span class='pagenum'><a id='p12'>12</span>", "Rain and light."), ("<span hidden=''><b><i>12</b></span>", "Rain and light.")):
        files = epub({"one.xhtml": f"<h1>One</h1><p>Rain {left}and light.</p><p>{a}</p>", "two.xhtml": f"<h1>Two</h1><p>{b}</p>"})
        same(f"something that does not end, in a part that is not read: {left}", "x.epub", packed(files), "\n".join(["# The Old Mill", "#### Ann Example", "# One", want, a, "# Two", b]))
    many = "Konstantinos Papadopoulos, Bartholomew Featherstonehaugh, Wilhelmina Vandenberghe-Oosterhuis"
    for who in (many, many.upper(), "Аполлинария Константинопольская, Екатерина Владимировна Преображенская, Александр Вознесенский"):
        files = epub({"one.xhtml": f"<h1>The Old Mill</h1><p>{who}</p>", "two.xhtml": f"<h1>Morning</h1><p>{a}</p>", "three.xhtml": f"<p>by {who}, 1912</p><h1>Evening</h1><p>{b}</p>"}, author=who)
        same(f"authors with more than 80 letters: {who[:12]}", "x.epub", packed(files), "\n".join(["# The Old Mill", f"#### {who}", "# Morning", a, "# Evening", b]))

    many, long = "Maria Lopez, John Peter Smith, Anna Katharina Weber, Jean-Baptiste Martin, Olga Petrovna Sokolova, Wilhelmina van den Berg and Others", "The Remarkable and Surprising History of the Old Mill by the River, Its Millers and Their Neighbours, as Told by One of Them in the Winter of the Great Flood"
    files = epub({"one.xhtml": f"<h1>{long}</h1><p>{many}</p>", "two.xhtml": f"<h1>Morning</h1><p>{a}</p><h1>Evening</h1><p>{b}</p>"}, title=long, author=many)
    same("a title and authors too long for one line", "x.epub", packed(files), "\n".join([f"# {long.split(', as')[0].rsplit(' ', 1)[0]}…", long, f"#### {many.split(', Wil')[0]}…", many, "# Morning", a, "# Evening", b]))
    files = epub({"one.xhtml": f"<h1>Morning</h1><p>{a}</p>", "two.xhtml": f"<h1>Evening</h1><p>{b}</p>"}, title="Солнце над рекой " * 12, author="Ann Example " * 30)
    lines = players(packed(files)).split("\n") if PLAYER.exists() else []
    check("a title of more than 255 bytes is cut off, and not left out", not lines or lines[0].startswith("# Солнце над рекой Солнце") and lines[1].startswith("Солнце над рекой Солнце") and len(lines[1].encode()) > 240 and lines[2].startswith("#### Ann Example Ann"), f"     {lines[:4]}")

    far = "Г л а в а п е р"
    files = epub({"one.xhtml": f'<h1>One</h1><p>So <a href="#x">{far}</a> is <a href="#x">ש ל ו ם ע ל י כ ם</a>.</p><p id="x">{a}</p>', "toc.xhtml": "<h1>All Parts</h1>" + "".join(
        f'<p><a href="one.xhtml#x">{x} глава, часть</a></p>' for x in ("Первая", "Вторая", "Третья", "Другая"))}, author="Poe, Edgar Allan the Third of That Long and Old Name of the Family")
    same("short links with many bytes, and a long name turned round", "x.epub", packed(files), f"""# The Old Mill
#### Edgar Allan the Third of That Long and Old Name of the Family Poe
# One
So {far} is ש ל ו ם ע ל י כ ם.
{a}""")

    scenes = [("".join(f'<p{" id=\'list\'" if not i else ""}><a href="{n}b.xhtml">{prose(R, 1)}</a></p>' for i in range(9)), n) for n in ("one", "two", "three")]
    files = epub({"one.xhtml": f"<h1>The First Play</h1><h2>Contents</h2><p>Act One</p><hr/>{scenes[0][0]}", "oneb.xhtml": f"<h2>Persons</h2><p>{a}</p>",
                  "two.xhtml": f"<h1>The Second Play</h1><h2>Table of Contents:</h2>{scenes[1][0]}", "twob.xhtml": f"<h2>Persons</h2><p>{b}</p>",
                  "three.xhtml": f"<h1>Three Songs</h1><p>to a friend</p>{scenes[2][0]}", "threeb.xhtml": f"<h2>The First</h2><p>{c}</p>"},
                 nav='<li><a href="one.xhtml">The First Play</a></li><li><a href="one.xhtml#list">All Scenes</a></li><li><a href="two.xhtml">The Second Play</a></li><li><a href="three.xhtml">Three Songs</a></li>')
    same("the title of a part above its own list of links stays, but not what the list is called", "x.epub", packed(files), f"""# The Old Mill
#### Ann Example
# The First Play
#### Persons
{a}
# The Second Play
#### Persons
{b}
# Three Songs
to a friend
#### The First
{c}""")

    kinds = ("Mills at a river", "Mills on a hill", "Mills without a roof")
    files = epub({"toc.xhtml": "<h2>Contents</h2><p>One</p><p>Two</p><p>Three</p>", "one.xhtml": f"<h1>One</h1><p>{a}</p><h3>This is the end of the first part of what there was to say.</h3>",
                  "two.xhtml": "<h1>Two</h1><p>There are only three kinds of mills in this valley:</p><ul>" + "".join(f"<li>{k}</li>" for k in kinds) + "</ul>" + "".join(f"<h3>{k}</h3><p>{b}</p>" for k in kinds) + "<h3>Nothing</h3>",
                  "z.xhtml": f"<h1>Three</h1><p>{c}</p>"}, order=["toc.xhtml", "one.xhtml", "two.xhtml", "z.xhtml"])
    same("a list in the text stays, even if its lines come again as titles, and a sentence that looks like a title", "x.epub", packed(files), f"""# The Old Mill
#### Ann Example
# One
{a}
This is the end of the first part of what there was to say.
# Two
There are only three kinds of mills in this valley:
""" + "".join(f"• {k}\n" for k in kinds) + "".join(f"## {k}\n{b}\n" for k in kinds) + f"""# Three
{c}""")

    files = epub({"one.xhtml": f'''<h1>One</h1><p>{a}</p><p>So they said <a name="r1"></a><a href="#n1"><font size="1">1</font></a>, and more <a name="r2"></a><a href="#n2"><font size="1">2</font></a>.</p><p>See <a href="#x">3:16</a>.</p>
<p><a name="n1"></a><a href="#r1">12:1</a> Who they were is not known.</p><p><a name="n2"></a><a href="#r2">12:2</a> Much more.</p><p id="x">{b}</p><object data="a.xml" type="x/y"><p>This can be read.</p></object>'''})
    same("notes with the number of a page before their own, and what stands in an object", "x.epub", packed(files), f"""# The Old Mill
#### Ann Example
# One
{a}
So they said [1], and more [2].
[1] Who they were is not known.
[2] Much more.
See 3:16.
{b}
This can be read.""")

    more = [prose(R, 1) for _ in range(20)]
    links = ["".join(f'<p><a href="one.xhtml">{x}</a></p>' for x in some) for some in (more[:10], more[10:])]
    told = prose(R, 8)
    files = epub({"one.xhtml": f"<h1>One</h1><p>{a}</p>", "z.xhtml": f"<h1>The Other Mills</h1>{links[0]}<p>{told}</p>{links[1]}"})
    same("a page of links stays, if there is a text between them", "x.epub", packed(files), "\n".join(["# The Old Mill", "#### Ann Example", "# One", a, "# The Other Mills", *more[:10], told, *more[10:]]))

    files = epub({"first.xhtml": f"<h1>The Old Mill</h1><p>Second revised edition, 1887</p><p>Produced by Somebody Else</p><h2>Preface</h2><p>I hope you enjoy this new edition of it.</p>"
                                 f"<p>Prepared for a long winter, they went on.</p><p>{b}</p>", "one.xhtml": f"<h1>One</h1><p>{a}</p>"})
    same("a line about the edition goes, and who has made the book, but not a sentence with the same words", "x.epub", packed(files), f"""# The Old Mill
#### Ann Example
# Preface
I hope you enjoy this new edition of it.
Prepared for a long winter, they went on.
{b}
# One
{a}""")

    names = ("One", "Two", "Three", "Four", "Five")
    files = epub({"one.xhtml": "".join(f"<h1>{n}</h1><p>{a}</p><p>{b}</p><h2>Exercises</h2><h3>The river at {n}</h3><p>{c}</p>" for n in names)})
    same("a title that comes again in each chapter stays, also right above a smaller one", "x.epub", packed(files), "# The Old Mill\n#### Ann Example\n" +
         "\n".join(f"# {n}\n{a}\n{b}\n#### Exercises\n## The river at {n}\n{c}" for n in names))


LOCK = ('<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><EncryptedData xmlns="http://www.w3.org/2001/04/xmlenc#"><EncryptionMethod Algorithm="{}"/>'
        '<CipherData><CipherReference URI="{}"/></CipherData></EncryptedData></encryption>')
AES = "http://www.w3.org/2001/04/xmlenc#aes128-cbc"


def locked():
    """as shops do it"""
    return packed(epub({"one.xhtml": f"<h1>One</h1><p>{LONG[0]}</p>"}, more={"META-INF/encryption.xml": LOCK.format(AES, "OEBPS/one.xhtml"), "META-INF/rights.xml": "<rights/>"}))


def test_wide():
    """Pages of two bytes a letter, with little but numbers: in what unpacks them, 0 comes second"""
    r, rows = random.Random(300), {}
    for i in range(24):
        rows[f"p{i:02d}.xhtml"] = [f"Line {r.randrange(1000)}" for _ in range(300)]
    files = epub({n: "" for n in rows}, nav="".join(f'<li><a href="{n}">Part {i + 1}</a></li>' for i, n in enumerate(rows)))
    for n, lines in rows.items():
        files["OEBPS/" + n] = page("".join(f"<p>{x}</p>" for x in lines)).replace("utf-8", "utf-16").encode("utf-16")
    same("pages of numbers, two bytes a letter: each begins with its name from the list of contents", "x.epub", packed(files), "\n".join(
        ["# The Old Mill", "#### Ann Example"] + [x for i, lines in enumerate(rows.values()) for x in [f"# Part {i + 1}"] + lines]))


def wide(data, how, r, before=b"", comment=b""):
    """The same archive with something before it and a comment behind it. how: 1 = it tells with numbers of 64 bits, too, where its list is (ZIP64), as a few programs always
    do; 2 = only so; 3 = for its files, too, it tells some numbers only so, others or none; 0 = as usual"""
    files, size, start = struct.unpack_from("<HII", data, data.rfind(b"PK\5\6") + 10)
    entries, at = b"", start
    for _ in range(files):
        entry, (n, more, last) = bytearray(data[at:at + 46]), struct.unpack_from("<HHH", data, at + 28)
        name, told = data[at + 46:at + 46 + n], data[at + 46 + n:at + 46 + n + more]
        at += 46 + n + more + last
        if how == 3:
            only = [i for i in (24, 20, 42) if r.random() < .6]  # how long it is unpacked, and packed, and where it is
            parts = [told, struct.pack("<HH", 1, 8 * len(only)) + b"".join(struct.pack("<Q", *struct.unpack_from("<I", entry, i)) for i in only), struct.pack("<HHBI", 0x5455, 5, 1, 7)]
            r.shuffle(parts)
            told = b"".join(parts)
            for i in only:
                entry[i:i + 4] = b"\xff" * 4
            entry[30:34] = struct.pack("<HH", len(told), 0)
        entries += entry + name + told
    end = struct.pack("<4sQHHIIQQQQ", b"PK\6\6", 44, 45, 45, 0, 0, files, files, len(entries), start) + struct.pack("<4sIQI", b"PK\6\7", 0, start + len(entries), 1) if how else b""
    usual = b"\xff" * 12 if how > 1 else struct.pack("<HHII", files, files, len(entries), start)
    return before + data[:start] + entries + end + b"PK\5\6" + bytes(4) + usual + struct.pack("<H", len(comment)) + comment


def test_archive():
    """Wherever the list of the files is, and however its numbers are told: it is the same book"""
    data, r, bad = packed(epub({f"{i}.xhtml": f"<h1>Part {i}</h1><p>{LONG[i]}</p>" for i in range(3)})), random.Random(int(os.environ.get("SEED", 1))), []
    want = made("x.epub", data)[1]
    lengths = [0, 0, 0, 0, *range(898, 930), *range(1825, 1857), *(r.randrange(65536) for _ in range(24)), 65532, 65533, 65534, 65535]  # of the comment: where the player goes on looking, too
    for i, n in enumerate(lengths):
        before = bytes(r.choice((0, 0, 1, 77, 3000)))
        b = wide(data, i % 4, r, before, bytes(n))
        got = [want if before else made("x.epub", b)[1], players(b) if PLAYER.exists() else want]  # the computer takes only what begins as an archive
        bad += [f"{who}, kind {i % 4}, a comment of {n} bytes: {s[-100:]!r}" for who, s in zip(("the computer", "the player"), got) if s != want]
    check(f"{len(lengths)} archives of all kinds", LONG[2] in want and not bad, f"     {bad[:4]} and {max(len(bad) - 4, 0)} more")


def test_without():
    """What has to be in an EPUB is not there"""
    pages = epub({"one.xhtml": f"<h1>One</h1><p>{LONG[0]}</p>", "two.xhtml": f"<h1>Two</h1><p>{LONG[1]}</p>"})
    name, package, says = "META-INF/container.xml", "OEBPS/content.opf", []
    for more in ({package: None}, {package: None, name: None}, {package: None, name: "<container/>"}, {"OEBPS/one.xhtml": None, "OEBPS/two.xhtml": None}):
        says.append(players(packed({k: v for k, v in {**pages, **more}.items() if v is not None})) if PLAYER.exists() else "no text: damaged")
    check("the player says it of a book without its package, and of one without its pages", says == ["no text: damaged"] * 4, f"     {says}")
    refused("a package that is named, but not there", "x.epub", packed({k: v for k, v in pages.items() if k != package}), "the list of its pages is missing")
    for more in ({name: None}, {name: "<container/>"}, {name: pages[name].replace("content", "other")}):
        files = packed({k: v for k, v in {**pages, **more}.items() if v is not None})
        same("a package that nothing names, or by another name", "x.epub", files, f"# The Old Mill\n#### Ann Example\n# One\n{LONG[0]}\n# Two\n{LONG[1]}")


def test_named():
    """A book without a title is called as its file. That often tells the author, too, who stands below the title already"""
    two = "Terry Pratchett</dc:creator><dc:creator>Neil Gaiman"
    for name, author, title, who in (("The Sea Road - Edda Fallow", "Edda Fallow", "The Sea Road", "Edda Fallow"), ("Edda Fallow - The Sea Road", "Fallow, Edda", "The Sea Road", "Edda Fallow"),
                                     ("Fallow, Edda - The Sea Road", "Edda Fallow", "The Sea Road", "Edda Fallow"), ("Émile - Jean-Jacques Rousseau", "Jean-Jacques Rousseau", "Émile", "Jean-Jacques Rousseau"),
                                     ("Catch-22 - Joseph Heller", "Joseph Heller", "Catch-22", "Joseph Heller"), ("1984 - George Orwell", "George Orwell", "1984", "George Orwell"),
                                     ("Sea - Road - Edda Fallow", "Edda Fallow", "Sea - Road", "Edda Fallow"), ("THE SEA ROAD - EDDA FALLOW", "Edda Fallow", "The Sea Road", "Edda Fallow"),
                                     ("Good Omens - Terry Pratchett & Neil Gaiman", two, "Good Omens", "Terry Pratchett, Neil Gaiman"),
                                     ("The Sea Road - Edda Fallow", "Nora Hale", "The Sea Road - Edda Fallow", "Nora Hale"), ("The Sea Road - Edda Fallow", "", "The Sea Road - Edda Fallow", ""),
                                     ("The Sea Road - 12", "", "The Sea Road - 12", ""), ("The Sea Road", "Edda Fallow", "The Sea Road", "Edda Fallow"),
                                     ("Edda Fallow - Edda Fallow", "Edda Fallow", "Edda Fallow", "Edda Fallow")):
        data = packed(epub({"one.xhtml": f"<h1>One</h1><p>{LONG[0]}</p>"}, title="", author=author))
        want = f"# {title}\n" + (f"#### {who}\n" if who else "") + f"# One\n{LONG[0]}\n"
        called, s = made(f"{name}.epub", data)
        check(f"{name}, by {who or 'nobody'}: its author once", s == want and called == (f"{title} - {who}.txt" if who else f"{title}.txt"), f"     {called}: {s[:90]!r}")
        if PLAYER.exists():
            differs(f"{name}, by {who or 'nobody'}", players(data, f"{name}.epub"), want)
    data = packed(epub({"one.xhtml": "<h1>The Sea Road</h1><p>by</p><p>Edda Fallow</p>", "two.xhtml": f"<h1>One</h1><p>{LONG[0]}</p>"}, title="", author="Edda Fallow"))
    want = f"# The Sea Road\n#### Edda Fallow\n# One\n{LONG[0]}\n"
    check("and its own first page is not there twice", made("The Sea Road - Edda Fallow.epub", data)[1] == want)
    if PLAYER.exists():
        differs("its own first page", players(data, "The Sea Road - Edda Fallow.epub"), want)
    for inside in "Edda Fallow - The Sea Road", "The Sea Road - Edda Fallow":
        same(f'a book that calls itself "{inside}"', "x.epub", packed(epub({"one.xhtml": f"<h1>One</h1><p>{LONG[0]}</p>"}, title=inside, author="Edda Fallow")), f"# The Sea Road\n#### Edda Fallow\n# One\n{LONG[0]}")


def book_with_notes(r):
    """(what kind it is, an EPUB, the words that have to be in its text once each): every note and every paragraph has one of its own. The notes stand before their
    text or behind it, on its page or on another one; they lead back or do not; there are up to 30 of them in one paragraph, some are led to twice, and some by
    another note. And in some books the name of a note is at the end of the paragraph before it"""
    many, kind, back = r.choice([1, 2, 3, 10, 23, 24, 25, 30, 60]), r.choice(["noteref", "sup", "plain"]), r.random() < .7
    places = ["before", "behind", "a.xhtml", "z.xhtml"]
    place = r.choice([*places, "mixed"])
    at = {i: r.choice(places) if place == "mixed" else place for i in range(1, many + 1)}
    early, within = r.random() < .3, r.random() < .3

    def link(i):
        to = f'href="{at[i] if "." in at[i] else "one.xhtml"}#n{i}" id="r{i}"'
        return {"noteref": f'<a epub:type="noteref" {to}>{i}</a>', "sup": f"<sup><a {to}>{i}</a></sup>", "plain": f"<a {to}>[{i}]</a>"}[kind]

    def notes(where):
        all_of = [i for i, p in at.items() if p == where]
        s = f'<p><a id="n{all_of[0]}"></a></p>' if early and all_of else ""
        for i, after in zip(all_of, [*all_of[1:], 0]):
            more = f" See there{link(r.randint(1, many)).replace(' id=', ' class=')}." if within and r.random() < .3 else ""
            s += f"""<p{"" if early else f' id="n{i}"'}>{f'<a href="one.xhtml#r{i}">{i}</a>' if back else i} This is note{i}x and more of it.{more}"""
            s += (f'<a id="n{after}"></a>' if early and after else "") + "</p>"
        return s
    text, left, n = "", list(range(1, many + 1)), 0
    while left:
        k, n = r.choice([1, 2, 30]), n + 1
        text += f"<p>Here is text{n}x. " + " ".join(prose(r, 1) + link(i) for i in left[:k] + ([r.randint(1, many)] if r.random() < .3 else [])) + "</p>"
        left = left[k:]
    pages = {"a.xhtml": f"<h1>Notes</h1>{notes('a.xhtml')}", "one.xhtml": f"<h1>One</h1><p>{prose(r, 4)}</p>{notes('before')}{text}{notes('behind')}", "z.xhtml": f"<h1>More notes</h1>{notes('z.xhtml')}"}
    pages = {name: body for name, body in pages.items() if "<p" in body}
    return f"{many} notes, {kind}, {place}{', they lead back' if back else ''}{', names at the end' if early else ''}{', notes to notes' if within else ''}", packed(epub(pages, order=list(pages))), [f"note{i}x" for i in at] + [f"text{i}x" for i in range(1, n + 1)]


def test_notes():
    """Nothing is lost and nothing is there twice, wherever the notes stand"""
    seed = os.environ.get("SEED", "1")
    for n in range(80):
        what, data, all_of = book_with_notes(random.Random(f"notes {seed} {n}"))
        for who, s in ("the computer", made("x.epub", data)[1]), ("the player", players(data) if PLAYER.exists() else None):
            wrong = {x: s.count(x) for x in all_of if s.count(x) != 1} if s is not None else {}
            wrong.update({f"[{m[1]}]": m[2][:30] for m in re.finditer(r"(?m)^\[(\d+)\] (.*)", s or "") if f"note{m[1]}x" not in m[2]})  # another note than that
            if wrong or n == 79:
                check(f"every note and every paragraph once, {who}: {what}", not wrong, f"     {len(wrong)} are wrong, so often they are there: {dict(list(wrong.items())[:8])}")


def test_locked():
    pages = {"one.xhtml": f"<h1>One</h1><p>{LONG[0]}</p>"}
    shops = locked()
    refused("a book that is locked by its shop", "x.epub", shops, "locked by the shop")
    name, s = made("x.epub", packed(epub(pages, more={"META-INF/encryption.xml": LOCK.format("http://www.idpf.org/2008/embedding", "OEBPS/font.otf")})))
    check("one of which only the fonts are disguised", name and LONG[0] in s, s)
    name, s = made("x.epub", packed(epub(pages, more={"META-INF/encryption.xml": LOCK.format(AES, "OEBPS/film.mp4")})))
    check("one of which only a film is locked", name and LONG[0] in s, s)
    if PLAYER.exists():
        differs("only a film is locked", players(packed(epub(pages, more={"META-INF/encryption.xml": LOCK.format(AES, "OEBPS/film.mp4")}))), s)
        check("the player says so as well", players(shops) == "no text: locked" and players(packed(epub({"one.xhtml": '<img src="a.jpg"/>'}))) == "no text: only pictures" and
              players(shops[:-40]) == "no text: damaged", f"     {players(shops)}, {players(shops[:-40])}, {players(packed(epub({'one.xhtml': '<img src=x>'})))}")


# ---------- FB2 ----------

def fb2(code="utf-8"):
    s = f"""<?xml version="1.0" encoding="{code}"?>
<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink">
<stylesheet type="text/css">p {{}}</stylesheet>
<description><title-info><genre>prose</genre><author><first-name>Анна</first-name><middle-name>П.</middle-name><last-name>Мельник</last-name></author><book-title>Старая мельница</book-title>
<annotation><p>О книге.</p></annotation><lang>ru</lang><translator><first-name>No</first-name></translator></title-info><document-info><author><nickname>no</nickname></author></document-info></description>
<body><title><p>Анна Мельник</p><p>Старая мельница</p></title><epigraph><p>Вода течёт.</p><text-author>Пословица</text-author></epigraph>
<section><title><p>Глава 1</p><p>Река</p></title><p>Однажды<a l:href="#n1" type="note">[1]</a> вечером.</p><empty-line/><p>Потом <strong>ночью</strong>.</p>
<poem><stanza><v>Первая строка,</v><v>вторая строка.</v></stanza><stanza><v>Третья.</v></stanza></poem></section>
<section><title><p>Глава 2</p></title><p>{'Тихо шумела вода у старой мельницы. ' * 90}</p><subtitle>* * *</subtitle><p>Конец.</p></section></body>
<body name="notes"><title><p>Примечания</p></title><section id="n1"><title><p>1</p></title><p>Давно.</p></section></body>
<binary id="cover.jpg" content-type="image/jpeg">/9j/4AAQSkZJRg==</binary></FictionBook>"""
    return s.encode(code)


def test_fb2():
    want = f"""# Старая мельница
#### Анна П. Мельник
Вода течёт.
Пословица
# Глава 1
### Река
Однажды[1] вечером.
[1] Давно.

Потом ночью.
Первая строка,\u2028вторая строка.
Третья.
# Глава 2
{('Тихо шумела вода у старой мельницы. ' * 90).strip()}
* * *
#### Конец."""
    for code in "utf-8", "windows-1251", "koi8-r", "utf-16":
        same(f"FB2 in {code}", "x.fb2", fb2(code), want, "Старая мельница - Анна П. Мельник.txt")
    same("FB2 in an archive", "x.fb2.zip", packed({"book.fb2": fb2()}), want)


# ---------- covers ----------

def painted(color, how=("-c:v", "mjpeg", "-f", "mjpeg")):
    return subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=c={color}:s=300x450", "-frames:v", "1", *how, "-"], capture_output=True, check=True).stdout


def test_covers():
    """However a book says which picture is on its cover, that lies beside its text, as the shelf of the player takes it"""
    if not book.shutil.which("ffmpeg"):
        print("skip  covers: they need ffmpeg")
        return
    red, blue = painted("red"), painted("blue", ("-c:v", "png", "-f", "image2pipe"))
    one, first = {"one.xhtml": f"<h1>Chapter 1</h1><p>{LONG[0]}</p>"}, '<img alt="" src="pics/b%20ig.png"/>'
    item = lambda i, name, more="": f'<item id="{i}" href="{name}" media-type="image/{"png" if name.endswith("png") else "jpeg"}"{more}/>'

    def book_of(pages=one, items="", order=None, more=(), **k):
        files = epub(pages, order=order, more={"OEBPS/r.jpg": red, "OEBPS/pics/b ig.png": blue, **dict(more)}, **k)
        files["OEBPS/content.opf"] = files["OEBPS/content.opf"].replace("</manifest>", items + "</manifest>")
        return packed(files)

    both, start = item("x", "r.jpg") + item("y", "pics/b%20ig.png"), ["a.xhtml", "one.xhtml"]
    sheet = pdf([[(60, 700, 24, "Red")]] + [[(60, 790 - 16 * i, 10, "The lamp burned low, and nobody spoke.") for i in range(40)]] * 3)
    fill = b"BT /F1 24 Tf"
    assert sheet.count(fill) == 1
    said = {
        "EPUB 3": (book_of(items=both.replace('"x"', '"x" properties="cover-image"')), "red"),
        "EPUB 2": (book_of(items=both, meta='<meta name="cover" content="y"/>'), "blue"),
        "EPUB 2, the file instead of its number": (book_of(items=both, meta='<meta name="cover" content="OEBPS/r.jpg"/>'), "red"),
        "a page for it": (book_of({**one, "a.xhtml": f"<div>{first}</div>"}, both, start, guide='<guide><reference type="cover" title="C" href="a.xhtml"/></guide>'), "blue"),
        "the first page is a drawing with it": (book_of({**one, "a.xhtml": '<svg xmlns:xlink="x"><image width="9" xlink:href="r.jpg"/></svg>'}, both, start), "red"),
        "only its name says it": (book_of(items=both.replace('"y"', '"my-Cover"')), "blue"),
        "a picture on a page with text": (book_of({"one.xhtml": f"{first}<p>{LONG[0]}</p>"}, both), None),
        "nothing says it": (book_of(items=both), None),
        "a drawing": (book_of(items='<item id="cover" href="c.svg" media-type="image/svg+xml" properties="cover-image"/>', more={"OEBPS/c.svg": "<svg/>"}), None),
        "a damaged one": (book_of(items=item("cover", "c.jpg"), more={"OEBPS/c.jpg": red[:300]}), None),
        "one that is not there": (book_of(items=item("cover", "c.jpg")), None),
        "FB2": (fb2().replace(b"</title-info>", b'<coverpage><image l:href="#cover.jpg"/></coverpage></title-info>').replace(b"/9j/4AAQSkZJRg==", base64.encodebytes(red)), "red"),
        "FB2, damaged": (fb2().replace(b"</title-info>", b'<coverpage><image l:href="#cover.jpg"/></coverpage></title-info>'), None),
        "PDF": (sheet.replace(fill, b"1 0 0 rg 0 0 595 842 re f " + fill), "red"),
        "PDF, a white sheet": (sheet, None),
    }
    for what, (data, want) in said.items():
        if what.startswith("PDF") and not (book.shutil.which("pdftoppm") and book.shutil.which("pdftotext")):
            continue
        name, text = made("x." + ("pdf" if what.startswith("PDF") else "fb2" if what.startswith("FB2") else "epub"), data)
        beside = OUT / Path(name or "none").with_suffix(".cvr")
        b = beside.read_bytes() if beside.exists() else b""
        beside.unlink(missing_ok=True)
        colors = {struct.unpack_from("<H", b, i)[0] for i in range(0, len(b) - 16, 320 * 7)}  # one from each seventh row
        good = not b if want is None else len(b) == 40 * 320 + 16 and b[-16:] == struct.pack("<4s3I", MADE_MARK, 0, 0, 0) and all(
            abs((c >> 11) - (31 if want == "red" else 0)) < 2 and abs((c & 31) - (31 if want == "blue" else 0)) < 2 for c in colors)
        check(f"the cover of {what}", good and name and len(text) > 1000, f"     {name}: {len(b)} bytes, {colors}, {text[:200]}")


# ---------- Word, OpenDocument, RTF ----------

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'


def docx(body, notes="", extra=None):
    styles = f"""<w:styles {W}><w:style w:type="paragraph" w:styleId="Titel"><w:name w:val="Title"/></w:style><w:style w:type="paragraph" w:styleId="berschrift1"><w:name w:val="heading 1"/></w:style>
<w:style w:type="paragraph" w:styleId="Mein"><w:name w:val="My own"/><w:basedOn w:val="berschrift2"/></w:style><w:style w:type="paragraph" w:styleId="berschrift2"><w:name w:val="heading 2"/><w:pPr><w:outlineLvl w:val="1"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Verz"><w:name w:val="toc 1"/></w:style></w:styles>"""
    numbering = f"""<w:numbering {W}><w:abstractNum w:abstractNumId="4"><w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/></w:lvl><w:lvl w:ilvl="1"><w:start w:val="1"/>
<w:numFmt w:val="lowerLetter"/><w:lvlText w:val="%1.%2)"/></w:lvl></w:abstractNum><w:abstractNum w:abstractNumId="5"><w:lvl w:ilvl="0"><w:numFmt w:val="bullet"/><w:lvlText w:val="\uf0b7"/></w:lvl></w:abstractNum>
<w:num w:numId="1"><w:abstractNumId w:val="4"/></w:num><w:num w:numId="2"><w:abstractNumId w:val="5"/></w:num></w:numbering>"""
    return packed({"[Content_Types].xml": "<Types/>", "word/document.xml": f'<?xml version="1.0"?><w:document {W}><w:body>{body}</w:body></w:document>', "word/styles.xml": styles, "word/numbering.xml": numbering,
                   "word/footnotes.xml": f'<w:footnotes {W}><w:footnote w:type="separator" w:id="0"><w:p><w:r><w:t>no</w:t></w:r></w:p></w:footnote>{notes}</w:footnotes>',
                   "docProps/core.xml": '<cp:coreProperties xmlns:cp="a" xmlns:dc="b"><dc:title>Die alte Mühle</dc:title><dc:creator>Änne Beispiel</dc:creator></cp:coreProperties>', **(extra or {})})


def para(s, style="", more=""):
    return f'<w:p><w:pPr>{f"<w:pStyle w:val={chr(34)}{style}{chr(34)}/>" if style else ""}{more}</w:pPr><w:r><w:t xml:space="preserve">{s}</w:t></w:r></w:p>'


def test_office():
    a = LONG[3]
    point = lambda n, level=0: f'<w:numPr><w:ilvl w:val="{level}"/><w:numId w:val="{n}"/></w:numPr>'
    body = (para("Die alte Mühle", "Titel") + para("Kapitel 1", "berschrift1") + para("Kapitel 1 ........ 3", "Verz") + para(a)
            + '<w:p><w:r><w:t>Gesagt</w:t></w:r><w:r><w:footnoteReference w:id="2"/></w:r><w:r><w:t xml:space="preserve"> und</w:t><w:tab/><w:t>getan</w:t><w:br/><w:t>und</w:t></w:r><w:del><w:r><w:delText>no</w:delText><w:t>no</w:t></w:r></w:del>'
              '<w:r><w:noBreakHyphen/><w:softHyphen/><w:sym w:font="Symbol" w:char="F0B7"/></w:r><w:r><w:rPr><w:vanish/></w:rPr><w:t>no</w:t></w:r></w:p>'
            + para("Erstens", more=point(1)) + para("Zweitens", more=point(1)) + para("genauer", more=point(1, 1)) + para("Punkt", more=point(2)) + para("") + para("Kapitel 2", "berschrift1") + para(a) + para("Unterwegs", "Mein") + para(a)
            + '<w:p><w:r><w:fldChar w:fldCharType="begin"/><w:instrText>PAGE no</w:instrText><w:t>Ende.</w:t></w:r></w:p>'
              '<w:p><w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:t>Bild</w:t></mc:Choice><mc:Fallback><w:t>no</w:t></mc:Fallback></mc:AlternateContent></w:r></w:p>'
              '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Tag</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Regen</w:t></w:r></w:p></w:tc></w:tr></w:tbl>')
    same("Word: headings by any name, footnotes, lists that count, nothing deleted", "x.docx", docx(body, '<w:footnote w:id="2"><w:p><w:r><w:footnoteRef/></w:r><w:r><w:t xml:space="preserve"> Von wem?</w:t></w:r></w:p></w:footnote>'), f"""# Die alte Mühle
#### Änne Beispiel
# Kapitel 1
{a}
Gesagt[1] und getan\u2028und\u2011\xad•
[1] Von wem?
1. Erstens
2. Zweitens
2.a) genauer
• Punkt
# Kapitel 2
{a}
## Unterwegs
{a}
Ende.
Bild
Tag | Regen""", "Die alte Mühle - Änne Beispiel.txt")

    odt = packed({"mimetype": "application/vnd.oasis.opendocument.text", "META-INF/manifest.xml": "<manifest:manifest/>",
                  "meta.xml": "<office:document-meta><office:meta><dc:title>Old Mill</dc:title><dc:creator>Ann Example</dc:creator></office:meta></office:document-meta>",
                  "content.xml": f'<office:document-content><office:automatic-styles><style:style>no</style:style></office:automatic-styles><office:body><office:text><text:tracked-changes><text:p>no</text:p></text:tracked-changes>'
                                 f'<text:h text:outline-level="1">First</text:h><text:p>{a}</text:p><text:p>So<text:note><text:note-citation>1</text:note-citation><text:note-body><text:p>A note.</text:p></text:note-body></text:note> it<text:s/>went.<text:line-break/>On.</text:p>'
                                 f'<text:p/><text:list><text:list-item><text:p>Point</text:p></text:list-item></text:list><text:h text:outline-level="1">Second</text:h><text:p>{a}</text:p></office:text></office:body></office:document-content>'})
    same("OpenDocument", "x.odt", odt, f"""# Old Mill
#### Ann Example
# First
{a}
So[1] it went.\u2028On.
[1] A note.

• Point
# Second
{a}""")

    odt = packed({"META-INF/manifest.xml": "<manifest:manifest/>", "meta.xml": "<office:document-meta><office:meta><dc:title>Old Mill | A Site</dc:title></office:meta></office:document-meta>",
                  "content.xml": '<office:document-content><office:automatic-styles><style:style style:name="P7" style:family="paragraph" style:parent-style-name="Heading_20_1"/></office:automatic-styles><office:body><office:text>'
                                 f'<text:p text:style-name="Heading_20_1">Old Mill</text:p><text:p>By ANN de EXAMPLE</text:p><text:p text:style-name="P7">First</text:p><text:p>{a}</text:p><text:p text:style-name="P7">Second</text:p><text:p>{a}</text:p>'
                                 '</office:text></office:body></office:document-content>'})
    same("one whose headings have only the look of some, the author below the title", "x.odt", odt, f"# Old Mill\n#### Ann de Example\n# First\n{a}\n# Second\n{a}", "Old Mill - Ann de Example.txt")

    rtf = (r"{\rtf1\ansi{\stylesheet{\s0 Normal;}{\s1\sbasedon0\b\fs48 heading 1;}{\*\cs9 no;}{\s2\sbasedon0 heading 2;}}{\info{\upr{\title Ann\'92s Mill}{\*\ud{\title Ann\u8217\'92s Mill}}}{\author Ann}}"
           r"\pard\s1 One\par\pard\s0 " + a + r"\par\pard\s1 Two\par\pard\s0 " + a + r"\par\pard\s2 Below\par\pard " + a + r"\par}")
    same("RTF: headings by the names of their styles, a title in Unicode", "x.rtf", rtf.encode("ascii"), f"# Ann’s Mill\n#### Ann\n# One\n{a}\n# Two\n{a}\n## Below\n{a}", "Ann’s Mill - Ann.txt")

    rtf = (r"{\rtf1\ansi\ansicpg1251\deff0{\fonttbl{\f0\fcharset204 Times;}{\f1\fcharset0 Arial;}}{\stylesheet{\s0 Normal;}{\s1\outlinelevel0 heading 1;}}{\info{\title \'cc\'e5\'eb\'fc\'ed\'e8\'f6\'e0}{\author Ann}}"
           r"{\header no}{\*\generator no;}\pard\s1 \'c3\'eb\'e0\'e2\'e0 1\par\pard\s0\f0 \'c2\'ee\'e4\'e0 \u1090?\u1077?\u1095?\u1105?\u1090?{\footnote\pard \'c4\'e0.}\emdash{\i  \'f2\'e8\'f5\'ee}.\par"
           r"{\pict\wmetafile8 0102030405}\f1 caf\'e9\~\{x\}\line \lquote a\rquote{\v no}\par \uc2\u8364 EUgone\par\pard\outlinelevel0 Zwei\par\pard Ende\par}")
    name, s = made("x.rtf", rtf.encode("ascii"))
    same("RTF: letters of every font, footnotes, headings, nothing hidden", "x.rtf", rtf.encode("ascii"), """# Мельница
#### Ann
# Глава 1
Вода течёт[1]— тихо.
[1] Да.
café\xa0{x}\u2028‘a’
€gone
# Zwei
#### Ende""", "Мельница - Ann.txt")


# ---------- Markdown, HTML ----------

def test_marked():
    a = LONG[4]
    md = f"""---
title: "The Old Mill"
author: Ann Example
---
# One
{a[:300]}
{a[300:]}

Some *words* and **others**, `code`, a [link](http://example.com/a_(b)) and snake_case_name.[^x]
Next line.  \x20
A break. 2 \\* 3 \\_ and &copy; <b>bold</b> ![no](no.png)

[^x]: A note
    with two lines.

* First
* Second [ref][r]
  goes on
1. Number

> Quoted
> text

Two
===

```
a  *b*
  c
```
- - -
| A | B |
|---|---|
| 1 | 2 |

{a}

[r]: http://example.com
"""
    same("Markdown", "x.md", md.encode(), f"""# The Old Mill
#### Ann Example
# One
{a}
Some words and others, code, a link and snake_case_name.[1] Next line.\u2028A break. 2 * 3 _ and © bold
[1] A note with two lines.
• First
• Second ref goes on
1. Number
Quoted text
# Two
a *b*\u2028\xa0\xa0c
* * *
A | B
1 | 2
{a}""")
    html = f"<html><head><meta charset=iso-8859-2><title>Stary m\xb3yn</title><meta name=author content='A. Przyk\xb3ad'></head><body><h1>Rozdzia\xb3 1</h1><p>{a}<h1>Rozdzia\xb3 2</h1><p>\xbfaba &oacute; x &lt; y & z <b>gruba</i></b><p>{a}</body>"
    same("HTML in the letters that it names", "x.html", html.encode("latin-1"), f"""# Stary młyn
#### A. Przykład
# Rozdział 1
{a}
# Rozdział 2
żaba ó x < y & z gruba
{a}""")


# ---------- plain text ----------

SAMPLES = {
    "de": "Es war nicht mehr weit bis zur Mühle, und die Kinder wären gern früher angekommen. „Schön“, sagte er, „dass ihr hier seid.“ Für die Straße müssen wir größere Schuhe kaufen, natürlich.",
    "fr": "Il était une fois un vieux moulin près de la rivière où personne n’habitait déjà plus. « Ça va être très long », répondit-elle. L’été à côté des forêts, même après la fête, était doux.",
    "es": "Había una vez un molino junto al río; nadie vivía allí desde hacía muchos años. ¿Quién está ahí? —preguntó el niño—. ¡Qué mañana más bonita! También él tenía razón.",
    "pl": "Stary młyn stał nad rzeką, ale już nikt w nim nie mieszkał. Był późny wieczór, więc dzieci wróciły się do domu. „Może przyjdzie jeszcze ktoś” – powiedział. Światło padało przez okno, że aż żal było iść.",
    "cs": "Starý mlýn stál u řeky, ale už v něm nikdo nežil. Bylo pozdě večer, když se děti vrátily domů. „Možná přijde ještě někdo,“ řekl. Světlo padalo přes okno, že bylo škoda jít.",
    "hu": "A régi malom a folyó mellett állt, de már senki sem élt benne. Késő este volt, és a gyerekek hazatértek. „Talán jön még valaki” – mondta. Az ősz még csak így kezdődött, két évvel később.",
    "tr": "Eski değirmen nehrin yanında duruyordu, ama artık içinde kimse yaşamıyordu. Çok geç olmuştu, çocuklar eve döndü. Işık pencereden düşüyordu ve şu güzel gün için hiçbir şey söylemedi. Ağır ağır yürüdü.",
    "ru": "Старая мельница стояла у реки, но уже никто в ней не жил. Был поздний вечер, и дети вернулись домой. «Может быть, ещё кто-нибудь придёт», — сказал он. Свет падал через окно, и ему было жаль уходить.",
    "uk": "Старий млин стояв біля річки, але вже ніхто в ньому не жив. Був пізній вечір, і діти повернулися додому. «Може, ще хтось прийде», — сказав він. Світло падало через вікно, і їй було шкода йти.",
    "el": "Ο παλιός μύλος ήταν δίπλα στο ποτάμι, αλλά κανείς δεν ζούσε πια εκεί. Ήταν αργά το βράδυ και τα παιδιά γύρισαν στο σπίτι. «Ίσως έρθει κάποιος ακόμα», είπε. Το φως έπεφτε από το παράθυρο.",
    "he": "הטחנה הישנה עמדה ליד הנהר, אבל איש לא גר בה עוד. היה ערב מאוחר והילדים חזרו הביתה. הוא אמר: אולי יבוא עוד מישהו. האור נפל דרך החלון, והיה לו חבל ללכת.",
    "ar": "كانت الطاحونة القديمة بجانب النهر، ولكن لم يعد أحد يعيش فيها. كان الوقت متأخرا في المساء وعاد الأطفال إلى البيت. قال: ربما يأتي شخص آخر. سقط الضوء من النافذة.",
    "th": "โรงสีเก่าตั้งอยู่ริมแม่น้ำ แต่ไม่มีใครอาศัยอยู่ที่นั่นอีกแล้ว เป็นเวลาค่ำแล้วและเด็กๆ ก็กลับบ้าน เขาพูดว่า บางทีอาจจะมีคนมาอีก แสงส่องผ่านหน้าต่าง",
    "zh": "老磨坊在河边，但是已经没有人住在那里了。那是一个很晚的晚上，孩子们都回家了。他说：“也许还会有人来的。”光从窗户里照下来，他觉得离开这里很可惜。",
    "tw": "老磨坊在河邊，但是已經沒有人住在那裡了。那是一個很晚的晚上，孩子們都回家了。他說：「也許還會有人來的。」光從窗戶裡照下來，他覺得離開這裡很可惜。",
    "ja": "古い水車小屋は川のそばにありましたが、もう誰も住んでいませんでした。夜も遅くなり、子供たちは家に帰りました。「まだ誰か来るかもしれない」と彼は言いました。窓から光が落ちていた。",
    "ko": "오래된 물레방아는 강가에 있었지만 이제는 아무도 살지 않았다. 늦은 저녁이었고 아이들은 집으로 돌아갔다. 그는 아직 누군가 올지도 모른다고 말했다. 빛이 창문으로 들어왔다.",
}
WRITTEN = {"de": "cp1252 mac_roman cp850", "fr": "cp1252 mac_roman", "es": "cp1252 mac_roman", "pl": "cp1250 iso8859-2", "cs": "cp1250 iso8859-2", "hu": "cp1250 iso8859-2", "tr": "cp1254", "ru": "cp1251 koi8_r cp866 iso8859-5 mac_cyrillic",
           "uk": "cp1251 koi8_u", "el": "cp1253", "he": "cp1255", "ar": "cp1256", "th": "cp874", "zh": "gb18030", "tw": "cp950", "ja": "cp932 euc_jp iso2022_jp", "ko": "cp949"}


def test_text():
    wrong = []
    for lang, codes in WRITTEN.items():
        s = SAMPLES[lang]
        for code in codes.split() + ["utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "utf-32"]:
            b = s.encode(code, "ignore")
            if book.decoded(b) != b.decode(code):
                wrong.append((lang, code, book.decoded(b)[:40]))
    check(f"{sum(len(c.split()) + 6 for c in WRITTEN.values())} times the letters of a text are recognized, from two sentences", not wrong, f"     {wrong}")

    r = random.Random(3)
    paragraphs = [prose(r, r.randint(2, 9)) for _ in range(30)]
    broken = "\r\n\r\n".join("\r\n".join(textwrap(p, 70)) for p in paragraphs)
    s = ("The Project Gutenberg eBook of The Old Mill\r\n\r\nTitle: The Old Mill\r\n\r\nAuthor: Ann Example\r\n\r\n*** START OF THE PROJECT GUTENBERG EBOOK THE OLD MILL ***\r\n\r\n\r\nTHE OLD MILL\r\n\r\nby Ann Example\r\n\r\n\r\nCONTENTS\r\n\r\n"
         "Chapter I. The River  3\r\nChapter II. The Mill 9\r\nChapter III. The End . . 12\r\n\r\n\r\n\r\n\r\nCHAPTER I.\r\n\r\nTHE RIVER\r\n\r\n\r\n" + broken + "\r\n\r\n\r\n\r\nCHAPTER II.\r\nThe Mill\r\n\r\n\r\n" + broken + "\r\n\r\nCHAPTER III. THE END\r\n\r\n      Rows of verses\r\n      stand alone\r\n\r\n"
         "It was _not_ so.\r\n\r\n\r\n\r\n*** END OF THE PROJECT GUTENBERG EBOOK THE OLD MILL ***\r\n\r\nSection 1. General Terms\r\n")
    name, got = made("x.txt", s.encode())
    if SHOW:
        print(got[:900])
    want = ["# The Old Mill", "#### Ann Example", "# CHAPTER I.", "### THE RIVER"] + paragraphs + ["# CHAPTER II.", "### The Mill"] + paragraphs + ["# CHAPTER III. THE END", "Rows of verses\u2028stand alone", "It was not so.", ""]
    lines = got.split("\n")
    bad = next((i for i, (x, y) in enumerate(zip(lines, want)) if x != y), min(len(lines), len(want)))
    check("a text from Project Gutenberg: its broken lines joined, its chapters found, its licence gone", lines == want, f"     line {bad}: {lines[bad:bad + 2]}\n     not      {want[bad:bad + 2]}")

    chapters = ["# Chapter 1", *paragraphs[:9], "# Chapter 2", *paragraphs[9:20]]
    rest = "\n\n\n" + "\n\n".join("\n".join(textwrap(x.lstrip("# "), 70)) for x in chapters)
    start = "*** START OF THE PROJECT GUTENBERG EBOOK 11 ***\n\n[Illustration]\n\n\n\n"
    same("The End is a heading, but no chapter", "x.txt", (start + "The Mill\n\nby Ann Example" + rest + "\n\n\nTHE END\n").encode(), "\n".join(["# The Mill", "#### Ann Example", *chapters, "", "#### THE END"]))
    for what, top, title, author, more in (
            ("in its first lines; the edition is left out", start + "Ann’s Mill by the River\n\nby Ann Example\n\nTHE MILLENNIUM FULCRUM EDITION 3.0", "Ann’s Mill by the River", "Ann Example", []),
            ("in capitals, in two parts; and who has typed it", start + "Produced by John Doe and the People at\nhttp://example.org\n\n\nTHE STRANGE CASE OF\n\nDR. MILL AND MR. O'RIVER IV\n\nBY\n\nANN VAN DER MILL",
             "The Strange Case of Dr. Mill and Mr. O'River IV", "Ann van der Mill", []),
            ("in a list above it", "Title: The Old Mill\n       Or, the River\nAuthor: Example, Ann (1850-1920)\nLanguage: English\n\n\nTHE OLD MILL\n\nBy Ann Example/Beispiel\n\nSecond edition, revised", "The Old Mill", "Ann Example", []),
            ("and what looks like that but tells something", "The Old Mill\n\nby Ann Example\n\nThis edition is for my mother, who has read all others.\n\nBy the river there was a mill.", "The Old Mill", "Ann Example",
             ["This edition is for my mother, who has read all others.", "By the river there was a mill."])):
        same(f"title and author of a text, {what}", "x.txt", (top + rest).encode(), "\n".join([f"# {title}", f"#### {author}", *more, *chapters]), f"{title} - {author}.txt")

    want = "\n".join(["# x", "# THE RIVER", *paragraphs[:4], "## The bank", *paragraphs[4:8], "* * *", *paragraphs[8:12], "# THE MILL", *paragraphs[12:16]])
    lines = ["THE RIVER", "", ""]
    for i, p in enumerate(paragraphs[:16]):
        lines += {4: ["", "The bank", "--------", ""], 8: ["", "        *       *       *", ""], 12: ["", "", "", "THE MILL", "", ""]}.get(i, []) + textwrap("   " + p, 66, "   ")
    same("paragraphs that only begin farther to the right, headings by a line below them or in capitals", "x.txt", "\n".join(lines).encode(), want)
    lines = "\n\n".join("\n".join(textwrap(p, 60)) for p in paragraphs[:12]).split("\n")
    lines[5:5] = ["", "[Illustration: A mill", "[at the river]]", ""]
    lines[2] += " [Illustration]"
    same("pictures leave nothing behind, not even within a sentence", "x.txt", "\n".join(lines).encode(), "\n".join(["# x"] + paragraphs[:12]))
    signs = "天地人山水火木金土日月年春夏秋冬東西南北大小多少上下左右前後"
    said = ["".join(r.choice(signs) for _ in range(r.randint(20, 300))) + "。" for _ in range(240)]
    names = ["第一回　甄士隱夢幻識通靈　賈雨村風塵懷閨秀", "第二回　賈夫人仙逝揚州城　冷子興演說榮國府", "第三回　托內兄如海酬訓教　接外孫賈母惜孤女"]
    lines = []
    for i, p in enumerate(said):
        width = 36 if i < 120 else 30  # it was typed by two people
        lines += ["", names[i // 80], ""] if i % 80 == 0 else []
        lines += ["　　" + p[:width - 2]] + [p[j:j + width] for j in range(width - 2, len(p), width)]
    same("Chinese in lines of two lengths: joined without spaces", "x.txt", "\n".join(lines).encode("utf-16"), "\n".join(["# x"] + [x for i, p in enumerate(said) for x in ([f"# {names[i // 80]}"] if i % 80 == 0 else []) + [p]]))
    done = "# Title\n#### Ann\n# One\n## Two\n### Its name\nText\n\nmore[1]\n[1] A note\n* * *\n• point\u2028next line\n#### Small\nEnd\n"
    same("a finished text stays as it is", "x.txt", done.encode(), done, "Title - Ann.txt")
    verses = [x.capitalize() for x in textwrap(" ".join(prose(r, 40) for _ in range(6)), 50)][:40]
    poem = [x for i in range(0, 40, 4) for x in (*verses[i:i + 4], "")]
    same("a poem: each verse stays a line, however alike they are in length, and the stanzas stay apart", "x.txt", "\n".join(poem).encode(), "\n".join(["# x", *poem]))
    nouns = [x if i % 5 < 2 else x.lower() for i, x in enumerate(verses)]
    same("lines of which two in five begin with a capital letter, as in German: joined", "x.txt", "\n".join(nouns).encode(), "# x\n" + " ".join(nouns))
    same("a text without broken lines, with empty ones between all paragraphs", "tale.txt", "\n\n".join(["One day.", LONG[5], "Then.", LONG[6]]).encode(), f"# tale\nOne day.\n{LONG[5]}\nThen.\n{LONG[6]}", "tale.txt")
    same("letters that need to be named", "x.txt", "Ñandú".encode("cp850"), "# x\nÑandú", code="cp850")
    same("a name that no card takes", "x.html", b"<title>Who? What: \"This/that\" | <i>CON.</i></title><p>Text", '# Who? What: "This/that" | CON.\nText', "Who What - 'This-that' - CON.txt")
    refused("a file without a letter", "x.txt", b"  \n\n \r\n", "no text")
    refused("a file that is no text", "x.txt", bytes(random.Random(1).randbytes(20000)), "no text")
    refused("an empty file", "x.epub", b"", "")


def textwrap(s, width, first=""):
    out = [first]
    for w in s.split():
        if out[-1].strip() and len(out[-1]) + 1 + len(w) > width:
            out.append("")
        out[-1] += (" " if out[-1].strip() else "") + w
    return out


# ---------- PDF ----------

def pdf(pages):
    """A small one, of pages of lines each: (how far from the left, from below, size, text), in letters that are all 0.6 times as wide as large"""
    objects = ["<</Type/Catalog/Pages 2 0 R>>", f"<</Type/Pages/Count {len(pages)}/Kids[{' '.join(f'{4 + 2 * i} 0 R' for i in range(len(pages)))}]>>", "<</Type/Font/Subtype/Type1/BaseFont/Courier/Encoding/WinAnsiEncoding>>"]
    for i, lines in enumerate(pages):
        s = "BT " + " ".join(f"/F1 {size} Tf 1 0 0 1 {x} {y} Tm ({t}) Tj" for x, y, size, t in lines) + " ET"
        objects += [f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 3 0 R>>>>/Contents {5 + 2 * i} 0 R>>", f"<</Length {len(s)}>>stream\n{s}\nendstream"]
    out, at = "%PDF-1.4\n", []
    for i, o in enumerate(objects):
        at.append(len(out))
        out += f"{i + 1} 0 obj\n{o}\nendobj\n"
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n" + "".join(f"{a:010d} 00000 n \n" for a in at) + f"trailer<</Size {len(objects) + 1}/Root 1 0 R>>\nstartxref\n{start}\n%%EOF"
    return out.encode("latin-1")


def test_pdf():
    if not book.shutil.which("pdftotext"):
        path, os.environ["PATH"] = os.environ["PATH"], ""
        refused("PDF without pdftotext: it is told what to install", "x.pdf", pdf([[(60, 700, 10, "Hello")]]), "pdftotext")
        os.environ["PATH"] = path
        return
    r = random.Random(5)
    pages, want, y = [[(100, 600, 24, "The Old Mill"), (150, 500, 14, "by Ann Example")]], ["# The Old Mill", "#### Ann Example"], 0
    note, waiting, said = 0, None, ""

    def line(x, size, s, down):
        nonlocal y
        if y - down < 110:
            y = 760
            pages.append([(200, 800, 8, f"The Old Mill - {len(pages) + 1}"), (290, 40, 9, f"- {len(pages) + 1} -")])
        y -= down
        pages[-1].append((x, y, size, s))

    for i in range(24):
        if i % 6 == 0:
            y = 0
            line(60, 18, f"Chapter {i // 6 + 1}", 40)
            line(60, 18, "Of the river", 22)
            want += [f"# Chapter {i // 6 + 1}", "### Of the river"]
            y -= 20
        p = prose(r, 9)
        words, rows, now = p.split(), [], "  "
        while words:
            w = words.pop(0)
            if len(now) + 1 + len(w) > 78:
                if len(w) > 6 and len(now) + 6 <= 78:  # the word is parted at the end of the line
                    now, w = f"{now} {w[:3]}-", w[3:]
                rows.append(now)
                now = w
            else:
                now += (" " if now.strip() else "") + w
        rows.append(now)
        for j, x in enumerate(rows):
            line(60 + 6 * (len(x) - len(x.lstrip())), 10, x.strip(), 13)
            if j == 0 and waiting and len(pages) > waiting:
                want, waiting = want + [said], None
        want.append(p)
        if waiting and (len(pages) > waiting or i % 6 == 5):  # behind the paragraph with which the page ends
            want, waiting = want + [said], None
        if i % 6 == 3:
            note += 1
            of = ("mill", "river", "grass", "light")[note - 1]
            pages[-1] += [(60, 80, 7, f"{note} A note that is so long that it does"), (60, 71, 7, f"not fit into one line: the {of}.")]
            said, waiting = f"{note} A note that is so long that it does not fit into one line: the {of}.", len(pages)
    same("PDF: headings by their size, paragraphs over lines and pages, parted words, notes, nothing of what stands above and below", "x.pdf", pdf(pages), "\n".join(want), "The Old Mill - Ann Example.txt")
    refused("a PDF of pictures", "x.pdf", pdf([[]] * 3), "pictures")


# ---------- traps ----------

def test_traps():
    refused("an archive that unpacks to far too much", "x.epub", packed(epub({"one.xhtml": "<p>" + "a" * (book.MOST + 9)})), "too large")
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as f:
        for i in range(book.MOST_FILES + 1):
            f.writestr(f"{i}.html", "x")
    refused("an archive with far too many files", "x.zip", z.getvalue(), "too many")
    files = epub({"one.xhtml": f"<p>{LONG[0]}"}, title="../../../evil")
    files["../../evil.txt"] = files["/evil.txt"] = "x"
    name, s = made("x.epub", packed(files))
    check("paths that lead elsewhere", name and "/" not in name and not name.startswith(".") and not (DIR.parent / "evil.txt").exists(), f"     {name}")
    laughs = '<!DOCTYPE html [<!ENTITY a "ha"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]>'
    name, s = made("x.epub", packed(epub({"one.xhtml": laughs + f"<p>{LONG[0]}</p><p>&b;</p>"})))
    check("names for letters that name each other", name and len(s) < len(LONG[0]) + 200, f"     {s[:200]}")
    slow = {"200,000 open elements": "<div><b><p>" * 66000 + "x", "elements that overlap": "<b><i></b></i>" * 60000 + "x", "a hundred thousand brackets": "<" * 100000 + "x", "comments that never end": "<!--" * 60000 + "x", "tables in tables": "<table><tr><td>x" * 20000,
            "one long tag": "<p " + "a='" * 100000 + "x", "links": "<p>x<a href='#n'>1</a><a id='n' href='#n'>1</a>" * 10000, "notes": "".join(f"<p>x<a id=r{i} href=#n{i}>{i}</a></p>" for i in range(9999)) + "".join(f"<p id=n{i}><a href=#r{i}>{i}</a> y</p>" for i in range(9999)),
            "lists in lists": "<ul><li>x" * 20000, "lines": "x<br>" * 100000, "nothing but spaces": "<p>" + " " * 3000000 + "x"}
    for what, s in slow.items():
        t = time.process_time()
        name, got = made("x.html", b"<html>" + s.encode())
        t = time.process_time() - t
        check(f"{what}: {t:.1f} s", t < 6 and (name or "damaged" in got or "no text" in got), f"     {name} {got[:100]!r}")
    for what, name, s in (("Markdown full of brackets", "x.md", "[" * 30000 + "](" * 30000), ("of stars", "x.md", "*a **b _c " * 20000), ("of notes", "x.md", "[^a]: x\n" * 20000 + "[^a]" * 20000), ("of ticks", "x.md", "`" * 99999),
                          ("RTF of braces", "x.rtf", "{\\rtf1 " + "{" * 200000), ("of numbers", "x.rtf", "{\\rtf1 " + "\\u99999999\\bin99999999999 " * 9999 + "}"), ("a line of 20 MB", "x.txt", "word " * 4000000), ("300,000 lines", "x.txt", "a\n" * 300000)):
        t = time.process_time()
        got = made(name, s.encode())
        t = time.process_time() - t
        check(f"{what}: {t:.1f} s", t < 25, f"     {got[1][:100]!r}")


# ---------- much of one thing, or deep inside others ----------

def test_much():
    """Both converters write the same, and nothing of the text is lost"""
    if not PLAYER.exists():
        return
    many, tale, deep = lambda f, n: "".join(f(i) for i in range(n)), f"<p>{LONG[0]}</p>", lambda s: "<div>" * 60 + s + "</div>" * 60
    book_of = lambda s: packed(epub({"one.xhtml": "<h1>One</h1>" + s + "<h1>Two</h1>" + tale}))
    for what, s in {"600 links without a word in one paragraph": "<p>Before " + many(lambda i: f"<a href='#n{i}'></a>", 600) + "behind.</p>",
                    "a script 60 elements deep": deep("<p>In the deep.</p><script>var x = 1;</script><p>After it.</p>"), "a style, too": "<span>" * 50 + "<style>p {}</style>" + LONG[1] + "</span>" * 50,
                    "what is hidden there": deep("<p hidden='hidden'>Hidden.</p><p>Seen.</p>"), "and within something hidden": "<div hidden='hidden'>" + deep("No.") + "</div><p>Yes.</p>",
                    "a quotation there": deep("<p><q>Yes</q>, and <q>no</q>.</p>"), "verses there": deep("<pre>one\n  two</pre>") + "<p>three\n  four</p>", "elements that never end": many(lambda i: f"<div><p>{LONG[i % 12][:200]}</p>", 90),
                    "900 raised numbers": "<p>" + many(lambda i: f"x<sup>{i}</sup>", 900) + "</p>", "halves of letters": "<p>" + "Half a letter&#xD83D; or both&#xD83D;&#xDE00; of them. " * 50 + "</p>", "3,000 new lines": "<p>" + "<br/>" * 3000 + "</p>"}.items():
        data = book_of(s)
        differs(what, players(data), made("x.epub", data)[1])
    far = [i * 7 % 5 * 2 for i in range(43)]  # a poem that winds down the page
    data = book_of("<pre>" + "".join(" " * (6 + n) + f"{i} " + "la " * (1 + i * 5 % 7) + "\n" for i, n in enumerate(far)) + "</pre>")
    poem = made("x.epub", data)[1]
    differs("43 lines of a poem", players(data), poem)
    stand = [m[1].count("\xa0") for m in re.finditer("(\xa0*)[0-9]+ la", poem)]
    check("..and each stands in as far as it did", stand == far, f"     {stand}\n     {poem[:300]!r}")
    data = book_of("<pre>" + "".join(" " * (6 + n) + f"{i} " + "la " * (1 + i * 5 % 7) + ("\n \n" if i == 20 else "\n") for i, n in enumerate(far)) + "</pre>")
    differs("..and with a line of spaces between two verses", players(data), made("x.epub", data)[1])
    for what, n, label in ("40 notes to one paragraph", 40, "{}"), ("signs of notes that are long", 9, "note number {}"):
        s = players(book_of("<p>" + many(lambda i: f"Verse {i}<a epub:type='noteref' href='#k{i}'>{label.format(i)}</a>. ", n) + f"</p>{tale}" + many(lambda i: f"<aside epub:type='footnote' id='k{i}'><p>Told of {i}.</p></aside>", n)))
        check(f"{what}: all of them are there", all(s.count(f"Told of {i}.") == 1 for i in range(n)), f"     {[i for i in range(n) if s.count(f'Told of {i}.') != 1]}")


# ---------- damaged files ----------

def test_whole():
    """A file that is whole is never called damaged, whatever goes wrong here"""
    data, was = packed(epub({"one.xhtml": f"<h1>One</h1><p>{LONG[0]}</p>"})), book.assembled
    refused("an EPUB of which the end is missing", "x.epub", data[:-40], "This file is damaged.")
    book.assembled = lambda *_: int("x")
    refused("one that is whole, and something goes wrong here", "x.epub", data, "can't be read. If another program can open it")
    book.assembled = was
    check("..and it is the same file", LONG[0] in made("x.epub", data)[1])


def damaged(r, b):
    b = bytearray(b)
    for _ in range(r.choice((1, 1, 2, 5, 40))):
        if not b:
            break
        i, n = r.randrange(len(b)), r.choice((1, 1, 2, 4, 16, 200))
        how = r.randrange(6)
        if how == 0:
            b[i] ^= 1 << r.randrange(8)
        elif how == 1:
            b[i:i + n] = r.randbytes(n)
        elif how == 2:
            del b[i:i + n]
        elif how == 3:
            b[i:i] = b[(j := r.randrange(len(b))):j + n]
        elif how == 4:
            b[i:i + n] = r.choice((b"\0", b"\xff", b"<", b"{", b"\\", b"&", b'"', b"#")) * n
        elif r.random() < .2:
            del b[i:]
    return bytes(b)


def test_damaged(many):
    a = LONG[7]
    plain = {
        "x.epub": epub({"one.xhtml": f'<h1>Chapter 1</h1><p id="r1">{a[:200]}<a href="two.xhtml#n1" epub:type="noteref"><sup>1</sup></a></p><table><tr><td>a</td><td>b</td></tr></table>', "two.xhtml": '<ul><li>x</li></ul><p id="n1"><a href="one.xhtml#r1">1</a> Note</p>'},
                       nav='<li><a href="one.xhtml">Chapter 1</a><ol><li><a href="two.xhtml#n1">x</a></li></ol></li>', ncx='<navPoint><navLabel><text>I</text></navLabel><content src="one.xhtml"/></navPoint>'),
        "x.docx": {i.filename: z.read(i) for z in [zipfile.ZipFile(io.BytesIO(docx(para("A", "berschrift1") + para(a[:100], more='<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>') + '<w:p><w:r><w:footnoteReference w:id="2"/></w:r></w:p>',
                                                                                 '<w:footnote w:id="2"><w:p><w:r><w:t>N</w:t></w:r></w:p></w:footnote>')))] for i in z.infolist()},
        "x.fb2": fb2()[:3000], "x.html": page(f"<h1>A</h1><p>{a[:300]}<ol type=i><li>x</ol><pre>a\n b</pre>").encode(),
        "x.rtf": rb"{\rtf1\ansi\ansicpg1252{\fonttbl{\f0\fcharset204 T;}}{\stylesheet{\s1\outlinelevel0 h;}}{\info{\title T}}\pard\s1 A\par\pard\f0 \'c2\u1090?\uc1 b{\footnote N}\line c\par{\pict 00}\cell\row}",
        "x.md": ("---\ntitle: T\n---\n# A\n" + a[:200] + "[^1] *b* `c` [d](e)\n\n[^1]: N\n\n* x\n\n```\ny\n```\n| a | b |\n").encode(),
        "x.txt": ("CHAPTER I\n\n" + "\n".join(textwrap(a, 60)) + "\n\nCHAPTER II\n\n" + "\n".join(textwrap(a, 60)) + "\n").encode(), "ru.txt": SAMPLES["ru"].encode("cp1251"), "ja.txt": SAMPLES["ja"].encode("cp932"),
    }
    if book.shutil.which("pdftotext"):
        lines = textwrap(a, 80)
        plain["x.pdf"] = pdf([[(60, 700, 18, "Chapter 1")] + [(60, 660 - 13 * i, 10, x) for i, x in enumerate(lines)] + [(60, 80, 7, "1 Note")]] * 2)
    read, slowest = 0, (0, "")
    seed = int(os.environ.get("SEED", 1))
    for n in range(1, many + 1):
        r = random.Random(f"{seed} {n}")
        name = r.choice(list(plain))
        b = plain[name]
        if isinstance(b, dict):
            one = r.choice(list(b))
            files = {k: v if isinstance(v, bytes) else v.encode() for k, v in b.items()}
            if r.random() < .8:
                files[one] = damaged(r, files[one])
                if r.random() < .1:
                    del files[one]
                b = packed(files)
            else:
                b = damaged(r, packed(files))
        else:
            b = damaged(r, b)
        t = time.process_time()
        try:
            got = made(name, b)
        except Exception as e:
            (DIR.parent / f"damaged-{name}").write_bytes(b)
            check(f"damaged file {n} (seed {seed}): {type(e).__name__}: {e}, kept as {DIR.parent}/damaged-{name}", False)
            return
        slowest = max(slowest, (time.process_time() - t, f"{n} {name}"))
        if got[0]:
            read += 1
            s = got[1]
            if any(c < " " and c != "\n" or "\ue000" <= c <= "\uf8ff" or c == "\ufeff" for c in s) or not s.startswith("# ") or "\n\n\n" in s or any(len(x) > 0 and x != x.strip(" ") for x in s.split("\n")):
                check(f"damaged file {n} (seed {seed}, {name}): something in the text that does not belong there", False, repr(next((x for x in s.split("\n") if re.search("[\0-\x1f\ue000-\uf8ff\ufeff]", x) or x != x.strip(" ")), s[:200])))
                return
    check(f"{n} damaged files: {read} could be read, the others were refused with a sentence; the slowest took {slowest[0]:.1f} s", slowest[0] < 8, f"     {slowest}")


# ---------- both converters ----------

def at_random(r, deep=0):
    """Some part of a page. Everything in it is as it should be, but it makes no sense"""
    near = "the mill river of old stone wheel turns night they said nobody knows Ann went home rain field light door".split()
    far = "мельница река старая камень ночь утро сказал никто не знает дом дождь поле свет вода дверь".split()
    words = lambda n: " ".join(r.choices(far if r.random() < .15 else near, k=r.randint(1, n))).capitalize()
    place = lambda: f"a{r.randint(0, 5)}"

    def line(n, deep=0):
        out = []
        for _ in range(r.choice((1, 1, 2, 3))):
            s, k = words(n), r.randrange(18)
            out.append(f"<b>{line(4, deep + 1)}</b>" if k == 0 and deep < 3 else f"<i>{s}</i>" if k == 1 else s + "<br/>" * r.randint(1, 3) + words(3) if k == 2 else
                       f"{s}<sup>{r.randint(1, 30)}</sup>" if k == 3 else f'<a href="{r.choice(("one.xhtml", "two.xhtml", "#" + place(), "two.xhtml#" + place(), "http://x.org/"))}">{s}</a>' if k == 4 else
                       f'<span id="{place()}">{s}</span>' if k == 5 else s + "&nbsp;" * r.randint(1, 4) + words(2) if k == 6 else f"&#8212;{s}\n  {words(2)}" if k == 7 else
                       f"<q>{s}</q>" if k == 8 else f"{s}<sub>{r.randint(1, 30)}</sub>" if k == 9 else s + r.choice((".", ",", "", "!")))
        return " ".join(out)

    k, rows, a = r.randrange(20) if deep < 3 else 0, range(r.randint(1, 4)), r.choice(("", ' type="a"', ' type="I"', ' start="3"', ' style="list-style: none"'))
    if k < 6:
        return f"<p>{line(r.choice((4, 12, 40)))}</p>"
    if k == 6:
        return f"<h{2 + deep}>{words(5)}</h{2 + deep}>"
    if k in (7, 8):
        return f"<{'uo'[k - 7]}l{a}>" + "".join(f"<li>{line(6)}{at_random(r, deep + 1) if r.random() < .2 else ''}</li>" for _ in rows) + f"</{'uo'[k - 7]}l>"
    if k in (9, 10, 11):
        cell = lambda: r.choice((line(3), line(3), "", at_random(r, deep + 1)))
        return "<table>" + "".join("<tr>" + "".join(f"<td>{cell()}</td>" for _ in range(r.randint(1, 4))) + "</tr>" for _ in rows) + "</table>"
    if k == 12:
        return f"<blockquote>{at_random(r, deep + 1)}{at_random(r, deep + 1)}</blockquote>"
    if k == 13:
        return f'<div id="{place()}">{line(5)}{at_random(r, deep + 1)}{line(3)}</div>'
    return r.choice(("<hr/>", "<p>&nbsp;</p>", "<p></p>", f"<div>{line(8)}</div>", f"<dl><dt>{words(2)}</dt><dd>{line(6)}</dd></dl>", f"<pre>{words(4)}\n  {words(4)}\n\n{words(3)}</pre>"))


def test_both(many):
    """Pages at random: the texts of both converters are the same"""
    seed = int(os.environ.get("SEED", 1))
    for n in range(1, many + 1):
        r = random.Random(f"both {seed} {n}")
        files = epub({f"{name.lower()}.xhtml": f"<h1>{name}</h1><p>{prose(r, 3)}</p>{''.join(at_random(r) for _ in range(r.randint(1, 7)))}<p>{prose(r, 3)}</p>" for name in ("One", "Two")})
        got, want = players(packed(files)), made("x.epub", packed(files))[1]
        if got != want:
            (DIR.parent / "both.epub").write_bytes(packed(files))
            differs(f"random pages {n} (seed {seed}), kept as {DIR.parent}/both.epub", got, want)
            return
    check(f"{many} books of random pages are the same on the player", True)


# ---------- the program itself ----------

def test_program():
    a, b, tool = DIR / "a.md", DIR / "b.epub", Path(__file__).with_name("book.py")
    a.write_text(f"# A\n{LONG[0]}")
    b.write_bytes(b"PK\x03\x04 nothing")
    run = lambda *w: subprocess.run([sys.executable, str(tool), *map(str, w)], capture_output=True, text=True, cwd=DIR)
    r = run(a, b, DIR / "none.txt", DIR, "-o", DIR / "new/Books")
    made_ = DIR / "new/Books/a.txt"
    check("several files at once: what can be read is, the others are named", r.returncode == 1 and r.stdout.strip() == str(made_) and made_.exists() and "b.epub: This file is damaged." in r.stderr and "none.txt: There is no such file." in r.stderr
          and "This is a folder, not a book." in r.stderr and "Traceback" not in r.stderr, f"     {r}")
    r = run(a, "-o", made_.parent)
    check("the same book again: no second file", r.returncode == 0 and len(list(made_.parent.iterdir())) == 1, f"     {r}")
    a.write_text(f"# A\n{LONG[1]}")
    r = run(a, "-o", made_.parent)
    check("another book of the same name: both are there", r.returncode == 0 and sorted(f.name for f in made_.parent.iterdir()) == ["a 2.txt", "a.txt"], f"     {r}")
    t = DIR / "t.txt"
    t.write_text(LONG[2])
    r = run(t)
    check("a text beside its book does not replace it", r.returncode == 0 and t.read_text() == LONG[2] and (DIR / "t 2.txt").exists(), f"     {r}")
    said = []
    book.convert(t, DIR / "x", lambda what, f: said.append((what, f)))
    def full(*_):
        raise OSError(book.errno.ENOSPC, "full")

    replace, book.os.replace = book.os.replace, full
    try:
        why = book.convert(a, DIR / "full")
    except book.Problem as e:
        why = str(e)
    book.os.replace = replace
    check("no room on the card: it says so, and leaves nothing behind", "no room" in str(why) and not list((DIR / "full").iterdir()), f"     {why}")
    check("how far it is", said[0] == ("t.txt", 0) and said[-1] == ("t.txt", 1) and all(x[1] <= y[1] for x, y in zip(said, said[1:])), f"     {said}")


def main():
    for program in READER, PLAYER:
        if program.exists() and subprocess.run(["make", "-q", "-C", program.parent, program.name], capture_output=True).returncode:
            sys.exit(f"sim/{program.name} is older than what it is made of, so it says nothing about the player as it is now. Build it first: make -C sim {program.name}")
    many = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    only = os.environ.get("ONLY", "")
    for f in (test_epub, test_wide, test_archive, test_without, test_named, test_notes, test_locked, test_fb2, test_covers, test_office, test_marked, test_text, test_pdf, test_program, test_traps, test_much,
              test_whole):
        if only in f.__name__:
            f()
    if only in "test_damaged" and many:
        test_damaged(many)
    if only in "test_both" and PLAYER.exists() and many:
        test_both(many // 5)
    print("all passed" if not failed else f"{failed} failed")
    sys.exit(failed > 0)


if __name__ == "__main__":
    main()
