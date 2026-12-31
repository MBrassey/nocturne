#!/usr/bin/env python3
"""Test of tools/book.py with books of every kind that are made here, then with traps and with thousands of damaged files.
Usage: tools/test_book.py [how many damaged files]. SHOW=1 prints what became of the books."""
import io
import os
import random
import re
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book
from usb import Problem

DIR = Path(tempfile.mkdtemp(prefix="books-"))
OUT = DIR / "out"
READER = Path(__file__).resolve().parent.parent / "sim/pages"  # the player's own program, if it was built: make -C sim pages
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


def same(what, name, data, want, called=None, code=None):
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
    same("letters as pictures, lists, tables, soft hyphens, ligatures; nothing hidden", "x.epub", packed(epub({"one.xhtml": odd})), f"""# The Old Mill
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

    many = {f"c{i:02d}.html": f"<h2>Story {i}</h2>" + "".join(f"<h3>{t}</h3><p>{prose(R, 3)}</p>" for t in ("Morning", "Evening")) for i in range(12)}
    name, s = made("x.epub", packed(epub(many)))
    check("short sections are headings, but not in the list of chapters", s.count("\n# Story") == 12 and s.count("\n#### Morning") == s.count("\n#### Evening") == 12, s[:600])
    long = {f"c{i:02d}.html": f"<h2>Story {i}</h2>" + "".join(f"<h3>{t}</h3><p>{prose(R, 60)}</p>" for t in (f"Morning {i}", f"Evening {i}", "Note")) for i in range(12)}
    name, s = made("x.epub", packed(epub(long)))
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


def test_locked():
    lock = ('<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><EncryptedData xmlns="http://www.w3.org/2001/04/xmlenc#"><EncryptionMethod Algorithm="{}"/>'
            '<CipherData><CipherReference URI="{}"/></CipherData></EncryptedData></encryption>')
    pages = {"one.xhtml": f"<h1>One</h1><p>{LONG[0]}</p>"}
    aes = "http://www.w3.org/2001/04/xmlenc#aes128-cbc"
    refused("a book that is locked by its shop", "x.epub", packed(epub(pages, more={"META-INF/encryption.xml": lock.format(aes, "OEBPS/one.xhtml"), "META-INF/rights.xml": "<rights/>"})), "locked by the shop")
    name, s = made("x.epub", packed(epub(pages, more={"META-INF/encryption.xml": lock.format("http://www.idpf.org/2008/embedding", "OEBPS/font.otf")})))
    check("one of which only the fonts are disguised", name and LONG[0] in s, s)
    name, s = made("x.epub", packed(epub(pages, more={"META-INF/encryption.xml": lock.format(aes, "OEBPS/film.mp4")})))
    check("one of which only a film is locked", name and LONG[0] in s, s)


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


# ---------- damaged files ----------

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
    many = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    only = os.environ.get("ONLY", "")
    try:
        for f in (test_epub, test_locked, test_fb2, test_office, test_marked, test_text, test_pdf, test_program, test_traps):
            if only in f.__name__:
                f()
        if only in "test_damaged" and many:
            test_damaged(many)
    finally:
        book.shutil.rmtree(DIR, ignore_errors=True)
    print("all passed" if not failed else f"{failed} failed")
    sys.exit(failed > 0)


if __name__ == "__main__":
    main()
