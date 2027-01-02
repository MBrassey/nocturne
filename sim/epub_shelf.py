#!/usr/bin/env python3
"""Real EPUBs: is every word of them in the text that the player makes (os/src/epubapp.c), and are its chapters those of the list of contents? What is in a book
is read here once more, without anything from tools/book.py, which follows the same rules as the player and would lose the same.
epub_shelf.py BOOK.epub...      a line for each: size, words, how many of them are missing (numbers and lists of links for themselves), chapters found of those listed;
                                then the longest pieces that are missing. SHOWN=n: so many; MADE=folder keeps the texts there; PROGRAM: another build of epub.c"""
import bisect, collections, difflib, html, html.parser, os, posixpath, re, subprocess, sys, tempfile, unicodedata, urllib.parse, zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROGRAM = os.environ.get("PROGRAM", HERE / "epub")
SHOWN = int(os.environ.get("SHOWN", 4))
LINK, OVER = "\ue000", "\ue001"  # a link begins and ends
VOID = set("br img hr input meta link col area base embed source track wbr param".split())
INLINE = set("a span b i em strong small sup sub u font big ruby rb abbr cite q s tt code ins del bdo bdi dfn kbd samp var time mark".split())
SILENT = set("script style head rt rp svg template".split())
EAST = "\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\u3005\u3006\uac00-\ud7a3"  # each of these letters counts as a word
WORD = re.compile(rf"[{EAST}]|[^\W_{EAST}]+")


class Page(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.open, self.silent, self.links = [], [], 0, 0

    def handle_starttag(self, tag, attrs):
        tag, attrs = tag.split(":")[-1], dict(attrs)
        if tag in VOID:
            self.out.append(" " if tag in ("br", "hr", "img") else "")
            return
        quiet = tag in SILENT or "hidden" in attrs
        self.open.append((tag, quiet))
        self.silent += quiet
        if tag == "a" and "href" in attrs:
            self.out.append(LINK)
            self.links += 1
        if tag not in INLINE:
            self.out.append("\n")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag.split(":")[-1] not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.split(":")[-1]
        at = next((i for i in range(len(self.open) - 1, -1, -1) if self.open[i][0] == tag), None)
        if tag in VOID or at is None:
            return
        self.silent -= sum(quiet for _, quiet in self.open[at:])
        del self.open[at:]
        if tag == "a" and self.links:
            self.out.append(OVER)
            self.links -= 1
        if tag not in INLINE:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.silent:
            self.out.append(data)


def text_of(raw):
    code = re.search(rb"encoding=[\"']([\w-]+)", raw[:200])
    s = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else code[1].decode() if code else "utf-8", "replace")
    p = Page()
    p.feed(re.sub(r"<(script|style|title)\b[^>]*/>", "", re.sub(r"<!\[CDATA\[.*?\]\]>", "", s, flags=re.S)))
    p.close()
    return "".join(p.out)


def even(s):
    return unicodedata.normalize("NFKC", re.sub("[\xad\u200b\u034f]", "", s)).casefold()


def words(s):
    """[(a word, does it stand in a link?)], without what Project Gutenberg writes before and behind a book"""
    m = re.search(r"\*\*\*\s*START OF TH[^*]*\*\*\*", s)
    s = s[m.end():] if m else s
    s = re.split(r"\*\*\*\s*END OF TH", s)[0]
    s = re.sub(rf"{LINK}([^\w{LINK}{OVER}]*\d+[^\w{LINK}{OVER}]*){OVER}", rf" {LINK}\1{OVER} ", even(s))  # the sign of a note is no part of the word before it
    plain, linked, now = [], [], False
    for c in s:
        if c in (LINK, OVER):
            now = c == LINK
        else:
            plain.append(c)
            linked.append(now)
    return [(m[0], linked[m.start()]) for m in WORD.finditer("".join(plain))]


def local(e):
    return e.tag.rsplit("}", 1)[-1]


def contents_of(raw):
    """The titles in a list of contents, of the new kind or the old one"""
    s = raw.decode("utf-8", "replace")
    if "<navMap" in s or ":navMap" in s:
        return ["".join(next(t for t in p.iter() if local(t) == "text").itertext()) for p in ET.fromstring(raw).iter() if local(p) == "navPoint"]
    m = re.search(r"<nav[^>]*toc.*?</nav>", s, re.S)
    return [html.unescape(re.sub("<[^>]+>", "", x)) for x in re.findall(r"<a[^>]*href=[^>]*>(.*?)</a>", m[0] if m else s, re.S)]


def read(path):
    """([(name of a page, its text)], [title of a chapter])"""
    with zipfile.ZipFile(path) as z:
        names = {n.lower(): n for n in z.namelist()}

        def get(base, name):
            return z.read(names.get(posixpath.normpath(posixpath.join(base, urllib.parse.unquote(name.split("#")[0]))).lower(), "?"))

        root = next(e.get("full-path") for e in ET.fromstring(get("", "META-INF/container.xml")).iter() if local(e) == "rootfile")
        base, main = posixpath.dirname(root), ET.fromstring(re.sub(rb"&(?!(amp|lt|gt|quot|apos|#\w+);)", b"&amp;", get("", root)))
        items = {e.get("id"): e for e in main.iter() if local(e) == "item"}
        pages = []
        for e in main.iter():
            if local(e) == "itemref" and e.get("idref") in items and "svg" not in (items[e.get("idref")].get("media-type") or ""):
                name = items[e.get("idref")].get("href")
                try:
                    pages.append((posixpath.basename(name), text_of(get(base, name))))
                except KeyError:
                    pass  # it is named, but not there
        spine = next(e for e in main.iter() if local(e) == "spine")
        lists = [e for e in items.values() if "nav" in (e.get("properties") or "").split()] + [e for i, e in items.items() if i == spine.get("toc") or "ncx" in (e.get("media-type") or "")]
        titles = next((t for t in (contents_of(get(base, e.get("href"))) for e in lists) if t), [])
    return pages, [t.strip() for t in titles if t.strip()]


def pieces(want, got):
    """[from, to) of the words that are only in `want`: between fives that are there once in both, as many of them as stand in the same order"""
    def once(w):
        at = {}
        for i in range(len(w) - 4):
            k = tuple(w[i:i + 5])
            at[k] = -1 if k in at else i
        return at
    here, there = once(want), once(got)
    pairs = sorted((i, there[k]) for k, i in here.items() if i >= 0 and there.get(k, -1) >= 0)
    ends, last, back = [], [], []
    for n, (_, j) in enumerate(pairs):
        k = bisect.bisect_left(ends, j)
        ends[k:k + 1], last[k:k + 1] = [j], [n]
        back.append(last[k - 1] if k else -1)
    n, line = last[-1] if last else -1, []
    while n >= 0:
        line.append(pairs[n])
        n = back[n]
    out, i, j = [], 0, 0
    for x, y in line[::-1] + [(len(want), len(got))]:
        a, b = want[i:x], got[j:y]
        if a and len(a) * len(b) < 4000000:
            out += [(i + p, i + q) for t, p, q, _, _ in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if t in ("delete", "replace")]
        elif a:
            out.append((i, x))
        i, j = max(i, min(x + 5, len(want))), max(j, min(y + 5, len(got)))
    return out


def chapters(titles, heads):
    """How many of the titles are among the headings, in the same order"""
    def flat(s):
        return re.sub(r"[\W_]+", "", even(s))
    titles, heads = [flat(t) for t in titles if flat(t)], [flat(h) for h in heads]
    row = [0] * (len(heads) + 1)
    for t in titles:
        new = [0]
        for i, h in enumerate(heads):
            same = h and (t == h or len(h) > 2 and t.startswith(h) or len(t) > 2 and h.startswith(t) or len(t) > 5 and t in h or len(h) > 5 and h in t)
            new.append(max(new[i], row[i + 1], row[i] + 1 if same else 0))
        row = new
    return row[-1], len(titles)


def main():
    kept = os.environ.get("MADE")
    with tempfile.TemporaryDirectory() as d:
        for path in map(Path, sys.argv[1:]):
            name = path.stem
            to = Path(kept or d) / f"{name}.txt"
            r = subprocess.run([PROGRAM, "make", path, to], capture_output=True, text=True, errors="replace", env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"})
            if r.returncode:
                print(f"{name}: {(r.stdout + r.stderr).strip()[-200:]}", flush=True)
                continue
            made = to.read_text("utf-8", "replace").split("\n")
            pages, titles = read(path)
            want, linked, where = [], [], []
            for page, s in pages:
                some = words(s)
                want += [w for w, _ in some]
                linked += [x for _, x in some]
                where += [page] * len(some)
                if re.search(r"\*\*\*\s*END OF TH", s):
                    break
            got = [w for line in made for w, _ in words(re.sub("^#+ ", "", line))]
            gone = pieces(want, got)
            lists = [(a, b) for a, b in gone if sum(linked[a:b]) * 5 > (b - a) * 3]
            said = [(a + m.start(), a + m.end()) for a, b in lists for m in re.finditer("0+", "".join("01"[x] for x in linked[a:b]))]  # what is no link in them
            links = collections.Counter(want[i] for a, b in lists for i in range(a, b) if linked[i])
            lost = collections.Counter(want) - collections.Counter(got) - links
            numbers = sum(n for w, n in lost.items() if w.isdigit())
            found, listed = chapters(titles, [re.sub("^#+ ", "", x) for x in made if x.startswith("#")])
            print(f"{name}: {path.stat().st_size >> 10} KB, {len(want):,} words, {sum(lost.values()) - numbers} missing, {numbers} numbers, "
                  f"{sum(links.values())} words of lists; {found} of {listed} chapters", flush=True)
            real = [(a, b) for a, b in gone if (a, b) not in lists and b - a > 2 and sum((collections.Counter(want[a:b]) & lost).values()) * 2 > b - a]
            said = [(a, b) for a, b in said if b - a > 1]
            for a, b in sorted(real + said, key=lambda x: x[0] - x[1])[:SHOWN]:
                print(f"    {b - a} words in {where[a]}: {' '.join(want[a:min(b, a + 14)])}{' ...' if b - a > 14 else ''}")


if __name__ == "__main__":
    main()
