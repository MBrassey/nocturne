#!/usr/bin/env python3
"""Turns books into text files that read well on the player.

  book.py FILE... [-o FOLDER] [-e ENCODING]

FILE     EPUB, FB2, HTML, Markdown, Word (.docx), OpenDocument (.odt), RTF, plain text in any encoding, and PDF if the
         program pdftotext is there
FOLDER   where the texts go, for example the folder Books of the player or its card. Otherwise each lies beside its book
ENCODING how the letters of a text file are written (cp1251, gb18030, ...), if that was not recognized

The result is UTF-8 with one paragraph in a line. Headings are marked with #, as the player's list of chapters needs them
(docs/dev/books.md); footnotes follow the paragraph they belong to. A book that is locked by its shop stays closed.
"""
import argparse
import base64
import errno
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import unicodedata
import zipfile
import zlib
from collections import Counter
from html import unescape
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

import cover
from usb import Problem, reason

MOST = 256 << 20       # bytes of a book, unpacked: more is no book but a trap
MOST_FILES = 20000
BR = "\u2028"          # a new line within a paragraph: verses, addresses
HEADING = 99           # letters; the player takes no longer one for a heading..
MOST_CHAPTERS = 500    # ..and has no more of them in its list
SENTENCE = 24         # letters; a heading with more says something, even if nothing follows it
TOLD = 40             # letters; a line with more is no title of a list
MOTTO = 60            # letters; more than that, in a paragraph among links, are a text
NOTE = 1000            # letters; a longer footnote stays where it was
CHAPTER = 2000         # letters; sections that are shorter on average are not listed
LINK = re.compile("\uf8fe(\\d+)\uf8ff")  # stands for a link that may lead to a footnote
SPACES = re.compile("[ \t\r\n\f\v]+")
EMPTY = " \xa0\u2002\u2003\u200b\u3000"
ODD = re.compile("[\x00-\x08\x0e-\x1f\x7f-\x9f\ue000-\uf8ff\ufeff\ufff9-\uffff\ufb00-\ufb06]")
SYMBOLS = {"\uf0b7": "•", "\uf0a7": "▪", "\uf0d8": "➢", "\uf0fc": "✓", "\uf0e0": "→", "\uf02d": "−"}  # of the font Symbol


def letters(s):
    """What counts when two titles are compared: not the small number of a note"""
    return "".join(c for c in unicodedata.normalize("NFKD", re.sub("[¹²³⁰⁴-⁹₀-₉]", "", s)).casefold() if c.isalnum())


def person(s):
    """Lewis Carroll, not "Carroll, Lewis, 1832-1898\""""
    s = re.sub(r",?\s*\(?\d{3,4}\??\s*[-–—]\s*(?:\d{3,4}\??)?\)?$", "", SPACES.sub(" ", s).strip())
    last, comma, first = s.partition(", ")
    return f"{first} {last}" if comma and ", " not in first and (" " not in last or last.split()[0].islower()) else s


def legible(s):
    """Without what nobody can see"""
    if s.isascii() and s.isprintable():
        return s
    return ODD.sub(lambda m: SYMBOLS.get(m[0]) or (unicodedata.normalize("NFKC", m[0]) if "\ufb00" <= m[0] <= "\ufb06" else ""), s)


# ---------- the text of a book as it grows ----------

class Block:
    """A paragraph (p), a heading (h) or the name below one (n), a rule (r), or some empty space (g)"""
    __slots__ = "kind", "text", "level", "listed", "linked", "links_below", "entry", "ids", "notes"

    def __init__(self, kind, text="", level=0):
        self.kind, self.text, self.level = kind, text, level
        self.listed, self.linked, self.links_below, self.entry, self.ids, self.notes = 0, 0, False, False, (), ()


NUMERAL = "[0-9]{1,4}|(?-i:[IVXLCDM]{1,8}|[ivxlc]{1,8})"  # "Mill" is none
PARTS = ("part|partie|parte|teil|theil|deel|del|część|část|часть|частина|μέρος|kısım|osa|rész|phần|book|livre|buch|libro|livro|liber|boek|bok|księga|kniha|книга|volume|band|tome|tomo|tom|том")
CHAPTERS = ("chapter|chapitre|kapitel|kapitlet|kapittel|kapitulli|capítulo|capitulo|capítol|capitolo|capitolul|hoofdstuk|rozdział|kapitola|kapitula|poglavlje|глава|розділ|раздел|κεφάλαιο|bölüm|luku|fejezet|peatükk|"
            "nodaļa|skyrius|bab|chương|kabanata|act|akt|acte|acto|atto|canto|chant|gesang|letter|story|lesson")
SCENES = "scene|szene|scène|escena|scena|section|abschnitt|article|artikel"
ALONE = ("prologue|epilogue|preface|foreword|introduction|afterword|appendix|conclusion|notes|acknowledge?ments|glossary|bibliography|index|prolog|epilog|vorwort|vorrede|einleitung|nachwort|anhang|einführung|"
         "avant-propos|préface|postface|épilogue|prólogo|epílogo|prefacio|introducción|prefazione|prologo|epilogo|introduzione|voorwoord|nawoord|przedmowa|wstęp|posłowie|předmluva|úvod|doslov|"
         "пролог|эпилог|предисловие|введение|послесловие|от автора|πρόλογος|επίλογος|önsöz|förord|forord|esipuhe|the end|序|序言|前言|后记|後記|尾声|尾聲|楔子")
ENOUGH = re.compile(rf"(?:(?:{PARTS}|{CHAPTERS}|{SCENES})\b.{{0,18}}|(?:{NUMERAL})[.:)]?|(?:the )?[\w-]+ (?:{PARTS}|{CHAPTERS}|{SCENES})|第\w{{1,7}}[章回节節卷部話话])\W*", re.I)  # a heading that wants a name
FIRST = "one|first|un|une|premier|première|eins|erste|erster|erstes|uno|una|primero|primera|primo|prima|primeiro|primeira|eerste|første|första|pierwsz[ya]|první|перв[аы][яй]"
WORD = r"(?:the )?[^\W\d_]{2,14}(?:[ -][^\W\d_]{2,10})?"  # a number in letters
SURE = [re.compile(x, re.I) for x in (
    rf"((?:the )?({PARTS}|{CHAPTERS}|{SCENES}) +(?:{NUMERAL}|{WORD}))(?:[.:]?|(?: *[.:] *| +[-–—] *|[–—])(\S.*))",
    rf"((?:(?:{NUMERAL})[.]? *|(?:the )?[\w-]+ )({PARTS}|{CHAPTERS}|{SCENES}))(?:[.:]?|(?: *[.:] *| +[-–—] *|[–—])(\S.*))",
    r"(第[0-9０-９一二三四五六七八九十百千零〇两兩]{1,7}([章回节節卷部話话]))(?:[\s:：.．、—-]+(\S.*?[^，。．；、,.;])|([^\s，。．；、,.;]{1,20}))?",
    rf"(({ALONE})[.:]?)()")]


def chapter(s):
    """(how deep, its first word, "Chapter 5", what it is called) if a paragraph is the heading of a chapter"""
    first, _, name = s.partition(BR)
    if len(s) > 300 or BR in name or name and chapter(name):
        return None
    for i, x in enumerate(SURE):
        m = x.fullmatch(first)
        if m and m[3] and (name or i == 1 and re.match(r"\d+ ", s)):  # "1 part. A farthing more or less"
            continue
        if m and (len(first) <= 80 or i == 2 or re.search(rf" (?:{NUMERAL}|{FIRST})$", m[1], re.I)):
            word = m[2].casefold()
            deep = 1 if i > 1 or re.fullmatch(CHAPTERS, word) else 2 if re.fullmatch(SCENES, word) else 0
            return deep, word, m[1], m[3] or name
    return None


class Text:
    def __init__(self):
        self.blocks, self.now = [], []
        self.level = 0         # of the heading that is being read
        self.prefix = ""       # what stands before the next paragraph: the point of a list
        self.ids, self.linked = [], 0
        self.at, self.span = {}, {}  # by id: the block, and all blocks of an element
        self.last, self.late, self.behind = ("", 0), "", {}  # the last id, and how much was there before it. At the end of a paragraph: what comes behind it
        self.spaces = 0        # so many rules and gaps were there, also those that stand beside another one
        self.links = []        # (target, label, how sure it is that it leads to a note: 2 = the book says so)
        self.notes = []        # of the paragraph being read
        self.title = self.author = ""
        self.contents = []     # (depth, title, id)
        self.guess = 0         # what is a heading has to be guessed: 1 = by its words, 2 = also by how alone it stands
        self.usual = 0         # so many empty lines are between two paragraphs
        self.done = ""         # the finished text, if it has been one before
        self.picture = lambda: b""  # gives the picture on its cover, as a file
        self.sheet = False     # that is only its first page: if it is nearly white it is no cover

    def say(self, s):
        self.now.append(legible(s))

    def id(self, name):
        self.ids.append(name)
        self.last = name, len(self.now)

    def block(self, kind, text="", level=0):
        b = Block(kind, text, level)
        if self.late:
            self.behind.setdefault(self.late, b)
            self.late = ""
        if self.ids or self.linked or self.notes:
            for name in self.ids:
                self.at.setdefault(name, b)
            b.ids, b.linked, b.notes = self.ids, self.linked, self.notes
            self.ids, self.linked, self.notes = [], 0, []
        self.blocks.append(b)
        return b

    def gap(self):
        self.end()
        self.spaces += 1
        if self.blocks and self.blocks[-1].kind not in "gr":
            self.blocks.append(Block("g"))

    def rule(self):
        self.end()
        self.spaces += 1
        if self.blocks and self.blocks[-1].kind == "g":
            self.blocks.pop()
        if self.blocks and self.blocks[-1].kind != "r":
            self.blocks.append(Block("r"))

    def end(self):
        """The paragraph is over. In some books the name of a note stands at the end of the one before"""
        (name, at), self.last = self.last, ("", 0)
        late = name if not self.level and "".join(self.now[:at]).strip() and not "".join(self.now[at:]).strip() else ""
        self.paragraph()
        self.late = late or self.late

    def paragraph(self):
        s, self.now = "".join(self.now), []
        if not s:
            return
        lines = [SPACES.sub(" ", x).rstrip(EMPTY) for x in unicodedata.normalize("NFC", s).split(BR)]
        bare = [x.lstrip(EMPTY) for x in lines]
        if len(lines) > 1 and not self.level:  # verses may be indented
            least = min((len(x) - len(y) for x, y in zip(lines, bare) if y), default=0)
            bare = ["\xa0" * min((len(x) - len(y) - least) // 2 * 2, 8) + y if y else "" for x, y in zip(lines, bare)]
        lines = bare
        if not any(lines):
            if "\xa0" in s or BR in s:
                self.gap()
            return
        while not lines[0]:
            del lines[0]
        while not lines[-1]:
            del lines[-1]
        if self.level:
            self.heading([x for x in lines if x])
            return
        label, self.prefix = self.prefix, ""
        entry = bool(label)
        lines[0] = label + lines[0]
        if len(lines) > 3 and sum(len(x) > 100 for x in lines) * 2 > len(lines):  # paragraphs after all
            lines = [x for line in lines for x in (line, "")]
        if len(lines) > 30 and (width := wrapped(lines)):
            for kind, x, _ in unwrapped(lines, width):
                self.block(kind, x)
            return
        some = []
        for x in [*lines, ""]:
            if x:
                some.append(x)
            elif some:
                s = BR.join(some)[len(label):]
                if sum(x.lstrip("\xa0").count("\xa0") for x in s.split(BR)) > 4 + s.count(" ") // 4:  # a habit of some programs, but not before a line: that is how far it stands in
                    s = SPACES.sub(" ", s.replace("\xa0", " "))
                s, label = label + s, ""
                self.block("r" if all(c in "*-–—_=~#.·•⁂ \xa0" + BR for c in s) and len(s) > 1 or s == "⁂" else "p", s).entry = entry
                some = []

    def heading(self, lines):
        s = BR.join(lines)
        if not any(c.isalnum() for c in LINK.sub("", s)):
            self.rule()
        elif len(s) > 2 * HEADING:  # a whole paragraph in large letters
            self.block("p", s)
        else:
            self.block("h", s, self.level)

    def row(self, cells):
        """Lists of blocks, side by side in a table: one line if they are short, and no table or list is in them"""
        cells = [c for c in cells if c]
        if (len(cells) > 1 and all(len(c) == 1 and c[0].kind == "p" and not c[0].entry for c in cells)
                and sum(len(c[0].text) + 1 for c in cells) < 400 and sum(len(c[0].text.encode()) + 1 for c in cells) <= 768):
            first = cells[0][0]
            for c in cells[1:]:
                first.text += " | " + c[0].text
                first.linked += c[0].linked
                first.notes = [*first.notes, *c[0].notes]
                for name in c[0].ids:
                    self.at[name] = first
            keep = {id(first)}
            n = sum(map(len, cells))
            self.blocks[-n:] = [b for b in self.blocks[-n:] if id(b) in keep]


# ---------- HTML and XML ----------

TAG = re.compile(r"</?([a-zA-Z][^\s/>]*)")
ATTRIBUTE = re.compile(r"""[\s/]*([^\s/>=]+)(?:\s*=\s*("[^"]*"|'[^']*'|[^\s>]*))?""")
END = re.compile(r"[\s/=]*>?")


def tags(s, raw=()):
    """A page in pieces, however badly it is written: ("text", what), ("start", name, attributes) and ("end", name). In the
    elements `raw` there are no others. Nothing is looked for twice, so that no page takes long."""
    i, n, missing = 0, len(s), set()

    def beyond(what, i):
        """After the next one of these, or None"""
        if what in missing:
            return None
        j = s.find(what, i)
        if j < 0:
            missing.add(what)
            return None
        return j + len(what)

    while i < n:
        j = s.find("<", i)
        j = n if j < 0 else j
        if j > i:
            yield "text", unescape(s[i:j]), None
        if j == n:
            return
        if s.startswith("<!--", j):
            i = beyond("-->", j + 4) or j + 4
        elif s.startswith("<![CDATA[", j):
            i = beyond("]]>", j) or n
            yield "text", s[j + 9:i - 3 if s.endswith("]]>", 0, i) else i], None
        elif s.startswith(("<!", "<?"), j):
            i = beyond(">", j) or n
            if "[" in s[j:min(i, j + 2000)] and s.startswith("<!", j):  # it brings definitions of its own: nobody needs them
                i = beyond("]>", j) or i
        elif not (m := TAG.match(s, j)):
            yield "text", "<", None
            i = j + 1
        elif s[j + 1] == "/":
            i = beyond(">", m.end()) or n
            yield "end", m[1].lower(), None
        else:
            name, i, a = m[1].lower(), m.end(), {}
            while (m := ATTRIBUTE.match(s, i)):
                v = m[2] or ""
                a.setdefault(m[1].lower(), unescape(v[1:-1] if v[:1] in ('"', "'") and v[-1:] == v[:1] and len(v) > 1 else v))
                i = m.end()
            m = END.match(s, i)
            i = m.end()
            yield "start", name, a
            if m[0].endswith("/>"):
                yield "end", name, None
            elif name in raw:
                m = re.compile(f"</{name}", re.I).search(s, i)
                yield "text", s[i:m.start() if m else n], None
                i = m.start() if m else n


class Reader:
    """Follows the elements of a page. enter() tells what is special about one, and leave() ends that"""
    raw, inline, void = (), frozenset(), frozenset()

    def __init__(self, text):
        self.text, self.open, self.many = text, [], Counter()
        self.quiet = 0         # elements around that are not to be read

    def read(self, s):
        for what, name, a in tags(s, self.raw):
            if what == "text":
                self.say(name)
            elif what == "start":
                state = self.enter(name, a)
                if name not in self.void:
                    self.open.append((name, a, state))
                    self.many[name] += 1
            elif self.many[name]:
                self.close(name)
        while self.open:
            self.pop()
        self.text.end()

    def pop(self, i=-1):
        name, a, state = self.open.pop(i)
        self.many[name] -= 1
        self.leave(name, a, state)

    def close(self, name):
        if name in self.inline:  # what overlaps stays open, but not what began in something that is not to be read
            for i in range(1, min(len(self.open), 60) + 1):
                if self.open[-i][0] == name:
                    while i > 1 and self.open[-i][2] == "quiet":
                        self.pop()
                        i -= 1
                    self.pop(-i)
                    return
        while self.open[-1][0] != name:
            self.pop()
        self.pop()

    def close_open(self, names, within):
        """An element of these that was never closed ends when the next one begins"""
        for name, _, _ in reversed(self.open[-40:]):
            if name in within:
                return
            if name in names:
                self.close(name)
                return

    def say(self, s):
        if not self.quiet:
            self.text.say(s)

    def enter(self, name, a):
        return None

    def leave(self, name, a, state):
        pass


def words(s):
    return frozenset(s.split())


SMALL = str.maketrans("0123456789+-=()ni", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ"), str.maketrans("0123456789+-=()", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎")
LABEL = re.compile(r"[\[({]?\s*(\d{1,4}(?::\d{1,3})?|[*†‡§¶]{1,4}|[a-zA-Z]|[ivxl]{1,6})\s*[\])}]?[.:]?")
BACK = re.compile(r"[\s\ufe0e\ufe0f\[\](){}]*(?:[↩↑←⤴⏎⬆^]+|back|return|zurück|retour|назад)?[\s\ufe0e\ufe0f\[\](){}.]*", re.I)


class Html(Reader):
    raw = ("script", "style")
    void = words("area base br col embed hr img input link meta param source track wbr")
    inline = words("a abbr acronym b bdi bdo big cite code del dfn em font i ins kbd label mark q rp rt ruby s samp small span strike strong sub sup time tt u var")
    blocks = words("address article aside blockquote body caption center dd details dialog dir div dl dt fieldset figcaption figure footer form h1 h2 h3 h4 h5 h6 "
                   "header hgroup html legend li main menu ol p pre section summary table tbody td tfoot th thead tr ul")
    silent = words("head script style svg audio video canvas iframe noscript template select button textarea datalist map applet noembed noframes nav rp del")

    def __init__(self, text, path=""):
        super().__init__(text)
        self.path = path       # of this page, to know where its links lead
        self.lists, self.rows, self.pre, self.bodies = [], [], 0, 0

    def name(self, target):
        """The id of a target, among those of all pages"""
        path, _, part = target.partition("#")
        return (inside(self.path, unquote(path)) if path else self.path) + "#" + unquote(part)

    def hidden(self, name, a):
        kind = f"{a.get('epub:type', '')} {a.get('role', '')} {a.get('class', '')}".lower()
        return (name in self.silent or "hidden" in a or a.get("aria-hidden") == "true" and name != "a" or "display:none" in a.get("style", "").replace(" ", "").lower()
                or re.search(r"\b(?:doc-)?pagebreak\b|\b(?:page|line|l|verse)-?(?:num(?:ber)?|no)s?\b|\bpg-boilerplate\b|\bnoprint\b", kind))

    def enter(self, name, a):
        t = self.text
        if self.quiet or self.hidden(name, a):
            if name not in self.void:
                self.quiet += 1
            return "quiet"
        block = name in self.blocks
        if block:
            if name in ("tr", "td", "th", "li", "p", "dt", "dd"):
                self.close_open(*{"tr": (("tr",), ("table",)), "li": (("li",), ("ul", "ol", "menu", "dir")), "p": (("p",), self.blocks - {"p"}),
                                  "dt": (("dt", "dd"), ("dl",)), "dd": (("dt", "dd"), ("dl",))}.get(name, (("td", "th"), ("tr", "table"))))
            t.end()
        state = None
        for key in ("id", "name") if name == "a" else ("id",):
            if a.get(key):
                t.id(self.path + "#" + a[key])
                state = len(t.blocks) if block else None
        if name == "br":
            t.now.append(BR)
        elif name == "hr":
            t.rule()
        elif name == "img":
            alt = SPACES.sub(" ", a.get("alt") or "").strip()
            if len(alt) == 1 and alt.isalnum() or t.level and len(alt) <= HEADING and not re.search(r"\.\w{3,4}$", alt):  # the first letter of a chapter, or its title
                t.say(alt)
        elif name[0] == "h" and name[1:] in ("1", "2", "3", "4", "5", "6"):
            t.level, t.prefix = int(name[1]), ""
        elif name in ("ul", "ol", "menu", "dir"):
            first = a.get("start", "1")
            bare = re.search(r"list-style(?:-type)?\s*:\s*none", a.get("style", ""))
            self.lists.append([name, int(first) if re.fullmatch(r"-?\d{1,6}", first) else 1, a.get("type", ""), bare])
        elif name == "li":
            t.prefix = self.point(a)
        elif name == "pre":
            self.pre += 1
        elif name in ("sub", "sup", "a", "q", "rt"):
            t.say({"q": "“", "rt": "("}.get(name, ""))
            state = len(t.now)
        elif name == "tr":
            if self.rows:  # a table in a cell
                self.rows[-1].append((None, None))
            self.rows.append([])
        elif name in ("td", "th") and self.rows:
            state = state, len(t.blocks), t.spaces
        return state

    def point(self, a):
        """What stands before an entry of a list"""
        if not self.lists:
            return "• "
        kind, n, how, bare = now = self.lists[-1]
        if kind != "ol":
            return "" if bare else "•–·"[min(sum(x[0] != "ol" for x in self.lists[-3:]), 3) - 1] + " "
        if re.fullmatch(r"-?\d{1,6}", a.get("value", "")):
            n = int(a["value"])
        now[1] = n + 1
        return "" if bare else number(n, how) + ". "

    def leave(self, name, a, state):
        t = self.text
        if state == "quiet":
            self.quiet -= 1
            return
        if name == "pre":
            self.pre -= 1
            self.preformatted()
        if name in self.blocks:
            t.end()
        if name[0] == "h" and name[1:] in ("1", "2", "3", "4", "5", "6"):
            t.level = 0
        elif name in ("ul", "ol", "menu", "dir"):
            if self.lists:
                self.lists.pop()
            t.prefix = ""
        elif name == "li":
            t.prefix = ""
        elif name in ("sub", "sup"):
            s = "".join(t.now[state:])
            if s and len(s) < 12 and not LINK.search(s) and s.translate(SMALL[name == "sub"]) != s and not re.search("[a-hj-mo-zA-Z]", s):
                t.now[state:] = [s.strip().translate(SMALL[name == "sub"])]
        elif name in ("q", "rt"):
            t.say({"q": "”", "rt": ")"}[name])
        elif name == "a":
            self.link(a, state)
        elif name in ("td", "th") and self.rows and state:
            state, first, spaces = state
            self.rows[-1].append(t.blocks[first:] if spaces == t.spaces else (None, None))
        elif name == "tr" and self.rows:
            t.row(self.rows.pop())
        if name in self.blocks and isinstance(state, int) and 0 < len(t.blocks) - state < 12:
            t.span[self.path + "#" + a["id"]] = t.blocks[state:]

    def link(self, a, start):
        """A short one within the book may lead to a footnote: that is seen when everything has been read"""
        t, target = self.text, a.get("href") or a.get("l:href") or a.get("xlink:href") or ""
        s = "".join(t.now[start:])
        if "#" not in target and "://" not in target and target:
            t.linked += len(s.strip())
        if "#" not in target or re.match(r"[a-z]+:", target):
            return
        kind = f"{a.get('epub:type', '')} {a.get('role', '')} {a.get('type', '')} {a.get('rel', '')}".lower()
        raised = bool(self.many["sup"]) or any(c in "⁰¹²³⁴⁵⁶⁷⁸⁹" for c in s)
        plain = unicodedata.normalize("NFKC", LINK.sub("", s)).strip()
        m = LABEL.fullmatch(plain)
        back = "backlink" in kind or not m and BACK.fullmatch(plain)
        sure = 2 if "noteref" in kind or "note" in kind.split() else raised
        if back or m or sure and len(plain) < 12:
            t.links.append((self.name(target), "" if back else m[1] if m else plain.strip("[](){}.: "), 0 if back else 1 + sure))
            t.now[start:] = [f"\uf8fe{len(t.links) - 1}\uf8ff"]
        else:
            t.linked += len(plain)

    def preformatted(self):
        t = self.text
        s, t.now = "".join(t.now), []
        lines = s.expandtabs(4).split("\n")
        if len(lines) > 400 or len(lines) > 40 and wrapped(lines):  # a whole book
            _, _, blocks, t.usual = plain_text(s)
            for kind, x, n in blocks:
                if kind == "p" and n > t.usual:
                    t.gap()
                t.block(kind, x, n)
            return
        least = min((len(x) - len(x.lstrip(" ")) for x in lines if x.strip()), default=0)
        t.now = [BR.join("\xa0" * min(len(x) - len(x.lstrip(" ")) - least, 8) + x.strip() if x.strip() else "" for x in lines)]

    def say(self, s):
        if not self.quiet:
            self.text.say(s if self.pre else SPACES.sub(" ", s))


class Head(Reader):
    """The title, and who has written it"""
    raw = ("script", "style")

    def say(self, s):
        if self.many["title"] and not self.many["svg"] and len(self.text.title) < 300:
            self.text.title += s

    def enter(self, name, a):
        if name == "meta" and a.get("name", "").lower() in ("author", "dc.creator") and not self.text.author:
            self.text.author = person(a.get("content", ""))


def number(n, how):
    """5 as 5, e, E, v or V"""
    if how in ("a", "A") and n > 0:
        s = ""
        while n:
            n, r = divmod(n - 1, 26)
            s = chr(97 + r) + s
        return s.upper() if how == "A" else s
    if how in ("i", "I") and 0 < n < 4000:
        s = ""
        for v, r in zip((1000, 900, 500, 400, 100, 90, 50, 40, 10, 9, 5, 4, 1), "m cm d cd c xc l xl x ix v iv i".split()):
            s, n = s + r * (n // v), n % v
        return s.upper() if how == "I" else s
    return str(n)


# ---------- archives ----------

def inside(base, path):
    """Where a path leads from the file `base` on, within an archive. It never leaves it, as it is only looked up there"""
    out = [] if path.startswith("/") else list(PurePosixPath(base).parts[:-1])
    for part in path.split("/"):
        if part == "..":
            del out[-1:]
        elif part not in ("", "."):
            out.append(part)
    return "/".join(out)


class Archive:
    """A zip file. Nothing in it is unpacked to the disk, and no more of it to memory than a book may have"""

    def __init__(self, path):
        self.zip, self.left = zipfile.ZipFile(path), MOST
        if len(self.zip.infolist()) > MOST_FILES:
            raise Problem("This is no book: there are too many files in it.")
        self.names = {}
        for i in self.zip.infolist():
            self.names.setdefault(i.filename.lstrip("/"), i)
        self.loose = {}        # some books do not mind capital letters
        for name, i in self.names.items():
            self.loose.setdefault(name.casefold(), i)

    def find(self, name):
        return self.names.get(name) or self.loose.get(name.casefold())

    def read(self, name):
        i = self.find(name)
        if not i:
            return b""
        if i.flag_bits & 1:
            raise Problem("This book is locked with a password.")
        try:
            with self.zip.open(i) as f:
                b = f.read(self.left + 1)
        except OSError as e:
            if e.errno == errno.EINVAL:  # it is said to lie before the beginning
                raise zipfile.BadZipFile from e
            raise
        self.left -= len(b)
        if self.left < 0:
            raise Problem("This is no book: unpacked, it is far too large.")
        return b

    def text(self, name):
        return marked_up(self.read(name))


def marked_up(b):
    """The letters of a page of HTML or XML, which may say itself how they are written"""
    if b[:3] == b"\xef\xbb\xbf" or b[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return decoded(b)
    m = re.search(rb"""(?:encoding|charset)\s*=\s*["']?\s*([\w.:-]+)""", b[:4000])
    if m and m[1].lower() not in (b"utf-8", b"utf8"):
        try:
            s = b.decode({"iso-8859-1": "cp1252", "latin1": "cp1252", "us-ascii": "cp1252", "gb2312": "gb18030", "gbk": "gb18030", "ks_c_5601-1987": "cp949", "euc-kr": "cp949",
                          "shift_jis": "cp932", "x-sjis": "cp932"}.get(m[1].decode().lower(), m[1].decode()), "replace")
            if s.count("\ufffd") <= len(s) // 200:
                return s
        except (LookupError, UnicodeError):
            pass
    return decoded(b)


# ---------- EPUB ----------

class Package(Reader):
    """The papers of an EPUB: what it is called, its files and their order; and its list of contents, in the old or the new form"""

    def __init__(self, text, path):
        super().__init__(text)
        self.path = path
        self.items, self.spine, self.roots, self.locked = {}, [], [], []
        self.spine_toc, self.words, self.method, self.depth, self.toc, self.target = "", [], "", 0, 0, ""
        self.cover = self.guide = ""  # the item with the picture on its cover, and the page with that

    def enter(self, name, a):
        name = name.split(":")[-1]
        get = lambda key: next((v for k, v in a.items() if k.split(":")[-1] == key), "")
        there = lambda key: inside(self.path, unquote(get(key).split("#")[0]))
        if name == "rootfile":
            self.roots.append(unquote(get("full-path")))
        elif name == "item":
            self.items[get("id")] = there("href"), get("media-type"), get("properties").split()
        elif name == "itemref":
            self.spine.append((get("idref"), get("linear").lower() != "no"))
        elif name == "spine":
            self.spine_toc = get("toc")
        elif name == "meta" and get("name").lower() == "cover":
            self.cover = get("content")
        elif name == "reference" and get("type").lower() == "cover":
            self.guide = there("href")
        elif name == "encryptionmethod":
            self.method = get("algorithm")
        elif name == "cipherreference":
            self.locked.append((self.method, unquote(get("uri")).lstrip("/")))
        elif name in ("title", "creator", "text", "a", "span"):
            self.words = [] if name != "span" or not self.many["a"] else self.words
            if name == "a":
                self.target = get("href")
        elif name == "nav":
            self.toc += "toc" in get("type").split() or "doc-toc" in get("role")
            return "toc" if self.toc else None
        elif name in ("navmap", "ol", "navpoint"):
            self.depth += 1
        elif name == "content" and self.many["navmap"] + self.many["ncx:navmap"]:
            self.entry(get("src"))

    def entry(self, target):
        title = SPACES.sub(" ", "".join(self.words)).strip()
        if title and target:
            path, _, part = target.partition("#")
            self.text.contents.append((self.depth, legible(title), (inside(self.path, unquote(path)) if path else self.path) + "#" + unquote(part)))

    def say(self, s):
        self.words.append(s)

    def leave(self, name, a, state):
        name, t = name.split(":")[-1], self.text
        if name in ("title", "creator"):
            s = SPACES.sub(" ", "".join(self.words)).strip()
            if name == "title" and not t.title:
                t.title = s
            elif name == "creator" and s and a.get("opf:role", "aut") == "aut" and t.author.count(",") < 2:
                t.author += (", " if t.author else "") + person(s)
        elif name == "a" and self.toc:
            self.entry(self.target)
        elif state == "toc":
            self.toc -= 1
        elif name in ("navmap", "ol", "navpoint"):
            self.depth -= 1


FONTS = ("http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC")  # only its fonts are disguised


def cover_of(archive, papers, first):
    """The picture on the cover, as the papers of the book say it, or as most books have it. first: its first page"""
    drawn = {i: path for i, (path, kind, _) in papers.items.items() if kind.startswith("image/") and "svg" not in kind}
    some = [path for i, (path, _, kinds) in papers.items.items() if "cover-image" in kinds and i in drawn]
    some += [path for i, path in drawn.items() if papers.cover in (i, path)] if papers.cover else []
    for page in papers.guide, first:
        s = archive.text(page) if page and not some and page not in drawn.values() else ""
        if len(re.sub(r"\s+", "", re.sub(r"(?s)<head\b.*?</head>|<[^>]*>", "", s))) < 200:  # and not a page with text, and a small picture in it
            some += [inside(page, unquote(unescape(m))) for m in re.findall(r"""<(?:img|(?:\w+:)?image)\b[^>]*?(?:src|href)\s*=\s*["']([^"'#]+)""", s)[:1]]
        some += [page] * (page in drawn.values())
        some += [path for i, path in drawn.items() if re.search(r"(?i)cover|couverture|portada|copertina|omslag|okładka|обложка", i + path.rpartition("/")[2])] * (page != first)
    return next(filter(None, map(archive.read, some)), b"")


def epub(archive, text, progress):
    boxes = Package(Text(), "")
    boxes.read(archive.text("META-INF/container.xml"))
    root = next((r for r in boxes.roots if archive.find(r)), None) or next((n for n in archive.names if n.lower().endswith(".opf")), None)
    if not root:
        raise Problem("This EPUB is damaged: the list of its pages is missing.")
    papers = Package(text, root)
    papers.read(archive.text(root))
    locks = Package(Text(), "")
    locks.read(archive.text("META-INF/encryption.xml"))
    locked = {path.casefold() for method, path in locks.locked if method not in FONTS}
    order = [papers.items[i][0] for want in (True, False) for i, linear in papers.spine if linear == want and i in papers.items]
    order = [p for p in dict.fromkeys(order) if archive.find(p)] or [p for p, kind, _ in papers.items.values() if "html" in kind and archive.find(p)]
    if any(p.casefold() in locked for p in [root, *order]):
        raise Problem("This book is locked by the shop it comes from (copy protection), so only its own programs can open it.\nMany shops and most libraries of free books have it without a lock.")
    text.picture = lambda: cover_of(archive, papers, order[0] if order else "")
    nav = next((p for p, _, kinds in papers.items.values() if "nav" in kinds), None)
    text.contents = []
    if nav:
        papers.path = nav
        papers.read(archive.text(nav))
    if not text.contents:
        ncx = papers.items.get(papers.spine_toc, ("", "", ""))[0] or next((p for p, kind, _ in papers.items.values() if "ncx" in kind), "")
        papers.path, papers.depth = ncx, 0
        papers.read(archive.text(ncx))
    text.now = []
    for i, path in enumerate(order):
        progress(i / len(order))
        if path == nav:
            continue
        text.id(path + "#")
        first = len(text.blocks)
        Html(text, path).read(archive.text(path))
        first = next((i + 1 for i in range(first, len(text.blocks)) if (m := its_license(text.blocks[i])) and m[1] == "START"), first)
        some = text.blocks[first:]
        if sum(b.linked for b in some) * 10 > sum(len(b.text) for b in some) * 7:  # a list of contents goes, but for what stands above it
            above = next(i for i, b in enumerate(some) if b.linked)
            if sum(len(b.text) for b in some[above:] if b.kind == "p" and len(b.text) > MOTTO and b.linked * 5 < len(b.text)) < 300:  # else all stays: there is a text in between
                while above and not some[above - 1].text:
                    above -= 1
                del text.blocks[first + above:]
                for b in text.blocks[-1:]:
                    b.links_below = True
        text.ids = []


# ---------- FB2 ----------

class Fb2(Html):
    raw = ()
    void = frozenset()
    inline = words("a strong emphasis style strikethrough sub sup code")
    blocks = words("body section title subtitle epigraph annotation cite poem stanza p text-author date table tr td th")
    silent = words("binary stylesheet document-info publish-info custom-info src-title-info history coverpage")

    def __init__(self, text):
        super().__init__(text)
        self.person, self.parts = [], []

    def enter(self, name, a):
        t = self.text
        if self.quiet or name in self.silent:
            self.quiet += 1
            return "quiet"
        if name in ("book-title", "first-name", "middle-name", "last-name", "nickname"):
            self.parts = t.now = []
        elif name in ("annotation", "genre", "keywords", "lang", "translator", "sequence") and self.many["title-info"]:
            self.quiet += 1
            return "quiet"
        elif name == "empty-line":
            t.gap()
        elif name == "v" or name == "p" and t.level:
            t.say(BR if t.now else "")
        else:
            state = super().enter(name, a)
            if name == "title":
                t.level = min(max(self.many["section"], 1), 6)
            elif name == "subtitle":
                t.level = 6
            return state

    def leave(self, name, a, state):
        t = self.text
        if state != "quiet" and name in ("book-title", "first-name", "middle-name", "last-name", "nickname"):
            s = SPACES.sub(" ", "".join(t.now)).strip()
            t.now = []
            if name == "book-title":
                t.title = t.title or s
            elif self.many["author"] and s and (name != "nickname" or not self.person):
                self.person.append(s)
        elif name == "author" and self.person:
            t.author += (", " if t.author else "") + " ".join(self.person)
            self.person = []
        elif not (name == "p" and t.level):
            super().leave(name, a, state)
            if name in ("title", "subtitle"):
                t.level = 0


# ---------- Word and OpenDocument ----------

def outline(name, level=None):
    """How deep a heading with this style is; 0 = it is none"""
    m = re.fullmatch(r"heading (\d)", name.lower())
    return int(m[1]) if m else 1 if name.lower() == "title" else 6 if name.lower() == "subtitle" else min(level + 1, 6) if level is not None and level < 9 else 0


class Styles(Reader):
    """What Word calls its styles, and how its lists count"""

    def __init__(self, text):
        super().__init__(text)
        self.styles, self.abstract, self.lists, self.now, self.level = {}, {}, {}, {}, 0

    def enter(self, name, a):
        v = a.get("w:val", "")
        if name == "w:style":
            self.now = self.styles[a.get("w:styleid", "")] = {}
        elif name == "w:abstractnum":
            self.now = self.abstract[a.get("w:abstractnumid", "")] = {}
        elif name == "w:num":
            self.now = self.lists[a.get("w:numid", "")] = {}
        elif name == "w:lvl":
            self.level = a.get("w:ilvl", "0")
            self.now[self.level] = {}
        elif name in ("w:name", "w:basedon", "w:abstractnumid"):
            self.now[name] = v
        elif name in ("w:outlinelvl", "w:numid") and self.many["w:style"]:
            self.now[name] = v
        elif name in ("w:numfmt", "w:lvltext", "w:start") and isinstance(self.now.get(self.level), dict):
            self.now[self.level][name] = v

    def style(self, name, what):
        for _ in range(12):
            s = self.styles.get(name, {})
            if what in s:
                return s[what]
            name = s.get("w:basedon", "")
        return ""


class Word(Reader):
    skipped = words("w:del w:movefrom mc:fallback w:instrtext w:deltext w:ppr w:sectpr w:tblpr w:tblgrid w:drawing-text")

    def __init__(self, text, styles, notes):
        super().__init__(text)
        self.styles, self.notes, self.count, self.format = styles, notes, {}, []
        self.found, self.rows = [], []
        self.hush = 0          # text of a run that is hidden

    def enter(self, name, a):
        t, v = self.text, a.get("w:val", "")
        if name == "w:p":
            t.end()
            self.format.append({})
        elif self.format and self.many["w:ppr"] and name in ("w:pstyle", "w:outlinelvl", "w:numid", "w:ilvl"):
            self.format[-1].setdefault(name, v)
        elif name == "w:vanish" and self.many["w:r"] and v not in ("0", "false"):
            self.hush = 1
        elif name == "w:r":
            self.hush = 0
        if self.quiet or name in self.skipped:
            self.quiet += 1
            return "quiet"
        if name == "w:tab":
            t.say(" ")
        elif name in ("w:br", "w:cr") and a.get("w:type", "textwrapping") == "textwrapping":
            t.now.append(BR)
        elif name == "w:nobreakhyphen":
            t.say("\u2011")
        elif name == "w:softhyphen":
            t.say("\xad")
        elif name == "w:sym":
            c = a.get("w:char", "")
            t.say(chr(int(c, 16)) if re.fullmatch("[0-9a-fA-F]{4}", c) else "")
        elif name in ("w:footnotereference", "w:endnotereference"):
            s = self.notes.get((name[2], a.get("w:id")))
            if s:
                self.found.append(s)
                t.say(f"[{len(self.found)}]")
                t.notes.append(f"[{len(self.found)}] {s}")
        elif name == "w:tr":
            self.rows.append([])
        elif name == "w:tc" and self.rows:
            return len(t.blocks)
        return None

    def leave(self, name, a, state):
        t = self.text
        if state == "quiet":
            self.quiet -= 1
        elif name == "w:p":
            self.paragraph(self.format.pop() if self.format else {})
        elif name == "w:tc" and self.rows:
            self.rows[-1].append(t.blocks[state:])
        elif name == "w:tr" and self.rows:
            t.row(self.rows.pop())

    def paragraph(self, f):
        t, s = self.text, self.styles
        style = f.get("w:pstyle", "")
        name, level = s.style(style, "w:name"), f.get("w:outlinelvl") or s.style(style, "w:outlinelvl")
        if name.lower().startswith("toc"):  # its page numbers mean nothing here
            t.now = []
        t.level = outline(name, int(level) if level.isdigit() else None)
        before = self.point(f.get("w:numid") or s.style(style, "w:numid"), f.get("w:ilvl") or str(max(t.level - 1, 0)))
        if "".join(t.now).strip():
            t.prefix = "" if t.level else before
            if t.level and before and before[0] not in "•–·":
                t.now.insert(0, before)
        elif name:
            t.now = t.now or ["\xa0"]  # an empty line
        if name.lower() == "title" and not t.title:
            t.title = SPACES.sub(" ", "".join(t.now)).strip()
        t.end()
        t.level, t.prefix = 0, ""

    def point(self, which, level):
        """The number or the point before a paragraph"""
        kinds = self.styles.abstract.get(self.styles.lists.get(which, {}).get("w:abstractnumid"), {})
        kind = kinds.get(level)
        if not isinstance(kind, dict) or not level.isdigit() or which == "0":
            return ""
        how = {"lowerletter": "a", "upperletter": "A", "lowerroman": "i", "upperroman": "I"}
        if kind.get("w:numfmt", "") in ("bullet", "none"):
            return "•–·"[min(int(level), 2)] + " " if kind["w:numfmt"] == "bullet" else ""
        first = lambda k: int(k.get("w:start", "1")) if k.get("w:start", "1").isdigit() else 1
        now = self.count.setdefault(which, {})
        now[level] = now.get(level, first(kind) - 1) + 1
        for deeper in [k for k in now if int(k) > int(level)]:
            del now[deeper]
        value = lambda m: number(now.get(str(int(m[1]) - 1), 1), how.get(kinds.get(str(int(m[1]) - 1), {}).get("w:numfmt", "").lower(), ""))
        s = legible(re.sub(r"%(\d)", value, kind.get("w:lvltext", "%" + str(int(level) + 1) + ".")[:60])).strip()
        return s + " " if s else ""

    def say(self, s):
        if not self.quiet and not self.hush and self.many["w:t"]:
            self.text.say(s)


def docx(archive, text, progress):
    styles, about = Styles(Text()), Package(text, "")
    for part in "styles", "numbering":
        styles.read(archive.text(f"word/{part}.xml"))
    about.read(archive.text("docProps/core.xml"))
    notes = {}
    for part in "footnote", "endnote":
        s = archive.text(f"word/{part}s.xml")
        for m in re.finditer(rf"<w:{part}\s([^>]*)>(.*?)</w:{part}>", s, re.S):
            t = Text()
            Word(t, styles, {}).read(m[2])
            which = re.search(r'w:id="(-?\d+)"', m[1])
            if which and "w:type=" not in m[1]:
                notes[part[0], which[1]] = " ".join(b.text for b in t.blocks if b.text)
    progress(.3)
    Word(text, styles, notes).read(archive.text("word/document.xml"))


class Office(Reader):
    """OpenDocument"""
    skipped = words("office:annotation text:tracked-changes text:table-of-content text:alphabetical-index text:sequence-decls office:styles office:automatic-styles office:master-styles "
                    "text:note-citation svg:title svg:desc office:forms")

    def __init__(self, text):
        super().__init__(text)
        self.parents = {}

    def enter(self, name, a):
        t = self.text
        if name == "style:style":
            self.parents[a.get("style:name", "")] = a.get("style:parent-style-name", "")
        if self.quiet or name in self.skipped:
            self.quiet += 1
            return "quiet"
        if name == "text:note":
            state, t.now = t.now, []
            return state, t.level, t.prefix, len(t.blocks)
        if name in ("text:p", "text:h") and not self.many["text:note"]:
            t.end()
            level = a.get("text:outline-level", "1")
            style = a.get("text:style-name", "")
            t.level = (min(int(level), 6) if level.isdigit() else 1) if name == "text:h" else outline(self.parents.get(style, style).replace("_20_", " "))
        elif name == "text:s":
            t.say(" ")
        elif name == "text:tab":
            t.say(" ")
        elif name == "text:line-break":
            t.now.append(BR)
        elif name == "text:list-item":
            t.prefix = "• "
        elif name == "table:table-row":
            return []
        elif name == "table:table-cell":
            return len(t.blocks)
        return None

    def leave(self, name, a, state):
        t = self.text
        if state == "quiet":
            self.quiet -= 1
        elif name == "text:note":
            s = SPACES.sub(" ", "".join(t.now)).strip()
            t.now, t.level, t.prefix, _ = state
            self.notes = getattr(self, "notes", 0) + 1
            t.say(f"[{self.notes}]")
            t.notes.append(f"[{self.notes}] {s}")
        elif name in ("text:p", "text:h"):
            if self.many["text:note"]:
                t.say(" ")
                return
            if not "".join(t.now).strip():
                t.now = ["\xa0"]
            t.end()
            t.level = 0
        elif name == "table:table-cell":
            for tag, _, row in reversed(self.open[-9:]):
                if tag == "table:table-row":
                    row.append(t.blocks[state:])
                    break
        elif name == "table:table-row":
            t.row(state)

    def say(self, s):
        if not self.quiet and (self.many["text:p"] or self.many["text:h"]):
            self.text.say(SPACES.sub(" ", s))


def odt(archive, text, progress):
    Package(text, "").read(archive.text("meta.xml"))
    if b"manifest:encryption-data" in archive.read("META-INF/manifest.xml"):
        raise Problem("This document is locked with a password.")
    progress(.3)
    Office(text).read(archive.text("content.xml"))


# ---------- RTF ----------

RTF = re.compile(rb"\\([a-z]{1,32})(-?\d{1,10})? ?|\\'([0-9a-fA-F]{2})|\\([^a-z'])|([{}])|[\r\n]+|([^\\{}\r\n]+)", re.S)
CHARSETS = {0: "cp1252", 77: "mac_roman", 128: "cp932", 129: "cp949", 134: "gb18030", 136: "cp950", 161: "cp1253", 162: "cp1254", 163: "cp1258", 177: "cp1255", 178: "cp1256",
            186: "cp1257", 204: "cp1251", 222: "cp874", 238: "cp1250"}
SAID = {b"par": "", b"sect": "", b"page": "", b"row": "", b"line": BR, b"tab": " ", b"emdash": "—", b"endash": "–", b"lquote": "‘", b"rquote": "’", b"ldblquote": "“", b"rdblquote": "”", b"bullet": "•",
        b"emspace": " ", b"enspace": " ", b"cell": " | ", b"zwj": "\u200d", b"zwnj": "\u200c"}
UNSEEN = {b"fonttbl", b"colortbl", b"stylesheet", b"pict", b"object", b"header", b"headerl", b"headerr", b"headerf", b"footer", b"footerl", b"footerr", b"footerf", b"nonshppict", b"fldinst",
          b"info", b"listtext", b"pntext", b"xe", b"tc", b"generator", b"listtable", b"listoverridetable"}


def rtf(b, text, progress):
    """Groups in braces, each with a state of its own: (destination, font, hidden?, bytes that stand for a letter which was already said)"""
    code, fonts, styles, size = "cp1252", {}, {}, len(b)
    where, font, hidden, skip = "text", None, False, 1
    stack, waiting, pending, pending_code = [], 0, bytearray(), code
    level = style = None
    buffers = {"title": [], "author": [], "note": [], "font": [], "style": []}
    notes = 0
    high = 0

    def say(s):
        if hidden or where == "none":
            return
        if where == "text":
            text.say(s)
        elif where in buffers:
            buffers[where].append(s)

    def flush():
        if pending:
            say(bytes(pending).decode(pending_code, "replace"))
            pending.clear()

    def byte(c):
        nonlocal pending_code
        now = fonts.get(font) or code
        if now != pending_code:
            flush()
            pending_code = now
        pending.append(c)

    def paragraph():
        n = level if level is not None else styles.get(style, 0)
        text.level = n if n and n < 7 else 0
        if not "".join(text.now).strip(" |"):
            text.now = ["\xa0"]
        elif text.now[-1] == " | ":
            text.now.pop()
        text.end()
        text.level = 0

    i, turn = 0, 0
    while i < size:
        m = RTF.match(b, i)
        if not m:
            i += 1
            continue
        i = m.end()
        turn += 1
        if turn % 50000 == 0:
            progress(i / size)
        word, value, hexa, sign, brace, plain = m.groups()
        if hexa:
            if waiting:
                waiting -= 1
            else:
                byte(int(hexa, 16))
            continue
        if plain:
            cut = min(waiting, len(plain))
            waiting -= cut
            for c in plain[cut:]:
                if c < 0x80 and not pending:
                    break
                byte(c)
                cut += 1
            flush()
            say(plain[cut:].decode("ascii", "ignore") if plain[cut:].isascii() else plain[cut:].decode(fonts.get(font) or code, "replace"))
            continue
        if word != b"u" or value is None:
            flush()
        if brace == b"{":
            stack.append((where, font, hidden, skip))
            waiting = 0
            if len(stack) > 5000:
                raise Problem("This RTF file is damaged.")
        elif brace == b"}":
            waiting = 0
            before = where
            if stack:
                where, font, hidden, skip = stack.pop()
            if before == "note" and where != "note":
                s = legible(SPACES.sub(" ", "".join(buffers["note"]))).strip()
                buffers["note"].clear()
                if s:
                    notes += 1
                    text.say(f"[{notes}]")
                    text.notes.append(f"[{notes}] {s}")
            elif before == "style":
                n = outline("".join(buffers["style"]).strip(" ;"))
                if n:
                    styles.setdefault(style, n)
                buffers["style"].clear()
        elif sign:
            if sign == b"*":
                where = "none" if where != "none" and not re.match(rb"\\(?:shppict|footnote)\b", b[i:i + 12]) else where
            elif waiting:
                waiting -= 1
            else:
                say({b"~": "\xa0", b"_": "\u2011", b"-": "\xad", b"\n": "\n", b"\r": "\n", b"\\": "\\", b"{": "{", b"}": "}"}.get(sign, ""))
                if sign in (b"\n", b"\r") and where == "text":
                    paragraph()
        elif word:
            n = int(value) if value else None
            if word == b"u" and n is not None:
                n &= 0xffff
                if 0xd800 <= n < 0xdc00:
                    high = n
                elif 0xdc00 <= n < 0xe000:
                    flush()
                    say(chr(0x10000 + ((high & 0x3ff) << 10 | n & 0x3ff)) if high else "")
                    high = 0
                else:
                    flush()
                    say(chr(n))
                waiting = skip
            elif waiting and word != b"uc":
                waiting -= 1
            elif word == b"uc":
                skip = min(max(n or 0, 0), 8)
            elif word == b"bin":
                i += min(max(n or 0, 0), size)
            elif word == b"ansicpg" and n:
                try:
                    "a".encode(f"cp{n}")
                    code = f"cp{n}"
                except LookupError:
                    pass
            elif word == b"mac":
                code = "mac_roman"
            elif word == b"fonttbl":
                where = "font"
            elif word == b"stylesheet":
                where = "style"
            elif word == b"footnote" and where != "none":
                where = "note"
            elif word in (b"title", b"author") and where in ("none", "info"):
                where = word.decode()
                buffers[where].clear()  # Unicode comes as a second one
            elif word == b"info":
                where = "info"
            elif word in UNSEEN:
                where = "none"
            elif word == b"fcharset" and where == "font":
                fonts[font] = CHARSETS.get(n)
            elif word == b"f":
                font = n
            elif word == b"v":
                hidden = n != 0
            elif word == b"deleted":
                hidden = n != 0
            elif word == b"plain":
                hidden = False
            elif word == b"pard":
                level = style = None
            elif word == b"s":
                style = n
            elif word == b"outlinelevel" and where == "text":
                level = min((n or 0) + 1, 7)
            elif word == b"outlinelevel" and where == "style":
                styles[style] = min((n or 0) + 1, 7)
            elif word in SAID:
                say(SAID[word])
                if not SAID[word] and where == "text":
                    paragraph()
                elif not SAID[word]:
                    say(" ")
    flush()
    where = "text"
    text.end()
    text.title, text.author = (SPACES.sub(" ", "".join(buffers[k])).strip() for k in ("title", "author"))


# ---------- plain text ----------

RUSSIAN = "не что он на я как это но она по его только было так", "оеаинтсрвлкмдпуяыьгзбчйхжшюцщэфъё"
UKRAINIAN = "не що він на я як це але вона по його та", "оаиніевтрслкдмупязьбгчйхжшюцщєїф"
# How texts were written before Unicode: words that show it, and letters that are common then
CODES = [
    ("cp1252", "für über können müssen schön größe wäre hätte natürlich à été où même très près être voilà más también él sí qué está había não é são já até também então você è più perché così città på är för också når være også één",
     "éèàêçùâôîûäöüßñáíóúœãå" "’“”–—…«»„¿¡"),
    ("cp1250", "że się był była także już być może więc który ě že když byl při není být však proč které který aj už sú ako és volt még csak így ő két după că să și şi în mă fără še če pri več",
     "ěščřžýáíéúůťďňąćęłńóśźżőűöüăâîşţ" "’“”–—…«»„"),
    ("iso8859-2", "że się był była także już być może więc który že když byl při není být však proč které který už sú és volt még csak így ő két după că să şi în mă", "ěščřžýáíéúůťďňąćęłńóśźżőűöüăâîşţ"),
    ("cp1254", "için değil çok şey şu daha gibi olduğunu ağır güzel küçük büyük başka", "ğışçöüâ" "’“”–—…"),
    ("cp1257", "ir kad už šią į iš būti yra kā tā viņš viņa jā nē tā ka või üle pärast", "āčēģīķļņšūžąęėįųõäöü" "’“”–—…"),
    ("cp1251", *RUSSIAN), ("koi8_r", *RUSSIAN), ("cp866", *RUSSIAN), ("iso8859-5", *RUSSIAN), ("mac_cyrillic", *RUSSIAN), ("cp1251", *UKRAINIAN), ("koi8_u", *UKRAINIAN),
    ("cp1253", "και το να του η της με που ο την τα από", "αοιετσνηυρπκμλςάέήίόύώγδχθφωξζψβ"), ("cp1255", "של את על לא הוא היא זה כי אני", "אבגדהוזחטיכלמנסעפצקרשתםןץףך"),
    ("cp1256", "في من على إلى أن لا هذا التي ما هو و از را که این به", "ابتثجحخدذرزسشصضطظعغفقكلمنهويةىأإ،؟پچژگ"), ("cp874", "", "กขคงจชซญดตถทนบปผพฟมยรลวศษสหอฮะาิีึืุูเแโใไ่้็์ั"),
    ("gb18030", "", "的一是不了在人有我他这个们中来上大为和国地到以说时要就出会可也你对生能而子那得于着下自之年过发后作里，。“”：；、！？"),
    ("cp950", "", "的一是不了在人有我他這個們中來上大為和國地到以說時要就出會可也你對生能而子那得於著下自之年過發後作裡，。「」：；、！？"),
    ("cp932", "", "のにはをたがでてとしれさいるなもっんりこ、。「」あうえおかきくけそちつまみめやよらろわっアイスントルー"), ("euc_jp", "", "のにはをたがでてとしれさいるなもっんりこ、。「」あうえおかきくけそちつまみめやよらろわっ"),
    ("cp949", "", "이다는을의가에고지하도은를한그리나자사기로었서있어아게만대해시"), ("cp850", "für über à été où même très être más también él sí não è più perché", "éèàêçùâôîûäöüßñáíóú"),
    ("mac_roman", "für über können à été où même très être más también él sí não è più perché", "éèàêçùâôîûäöüßñáíóúœ" "’“”–—…«»"),
]


CONTROLS = bytes(c for c in range(32) if c not in b"\t\n\r\f\v\x1a")


def decoded(b, code=None):
    """The letters of a text file, however they are written"""
    if code:
        return b.decode(code, "replace")
    for mark, code in ((b"\xef\xbb\xbf", "utf-8"), (b"\xff\xfe\0\0", "utf-32-le"), (b"\0\0\xfe\xff", "utf-32-be"), (b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be")):
        if b.startswith(mark):
            return b[len(mark):].decode(code, "replace")
    if b"\x1b$B" in b[:4000] or b"\x1b$@" in b[:4000]:
        return b.decode("iso2022_jp", "replace")
    some = b[:20000]
    if len(some.translate(None, CONTROLS)) * 50 < len(some) * 49:  # no text in bytes has them
        strange = lambda code: sum(unicodedata.category(c) in ("Cc", "Cn", "Co", "Cs", "So") and c not in "\r\n\t" for c in some.decode(code, "replace"))
        odd, code = min((strange(code), code) for code in ("utf-16-le", "utf-16-be"))
        if odd * 20 < len(some) // 2:
            return b.decode(code, "replace")
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        pass
    s = b.decode("utf-8", "surrogateescape")
    bad = sum("\udc80" <= c <= "\udcff" for c in s)
    if bad * 50 < sum(c > "\x7f" for c in s):  # only a few letters are not
        return re.sub("[\udc80-\udcff]", lambda m: bytes([ord(m[0]) - 0xdc00]).decode("cp1252", "replace"), s)
    some = b if len(b) < 60000 else b"\n".join(b[i:i + 6000].partition(b"\n")[2] for i in range(0, len(b), len(b) // 10))
    best = 0, "cp1252"
    for code, usual, common in CODES:
        s = some.decode(code, "replace")
        strange = [c for c in s if c > "\x7f"]
        if s.count("\ufffd") > len(s) // 300 + (code[2:5] in ("950", "932", "949")) * 2 or not strange:
            continue
        found = Counter(re.findall(r"\w+", s))
        known = sum(found[w] for w in usual.split() if not w.isascii()) if usual else 0
        good = sum(map(Counter(strange).__getitem__, set(common))) + .2 * sum(map(Counter(strange).__getitem__, set(common.upper()) - set(common)))
        worst = sum(unicodedata.category(c) in ("So", "Cc", "Cn", "Co", "Sk", "Sm", "No") for c in strange)
        best = max(best, ((good - 2 * worst + 6 * known) / len(strange), code), key=lambda x: x[0])
    return b.decode(best[1], "replace")


WIDE = re.compile("[\u2e80-\ua4cf\uf900-\ufaff\uff00-\uff60]")  # there are no spaces between their words
RULE = re.compile(r"\s*([-=_*~#+.—–])(?:\s*\1){2,}\s*")


def indent(s):
    return len(s) - len(s.lstrip(EMPTY))


def first_word(s):
    s = s.lstrip(EMPTY)
    return s[:1] if WIDE.match(s) else s.split(None, 1)[0]


def wrapped(lines):
    """At which length somebody has broken the lines, or 0: most are so long that the next word had no room. Where nearly all begin with a capital letter they
    are verses. Of lines that somebody has broken one in ten does, in German four (study() in books.c counts the same)"""
    full, many, last, lengths, verses = [0] * 162, 0, "", Counter(), 0
    for x in lines[:20000]:
        if x.strip(EMPTY) and last and indent(x) <= indent(last):
            many += 1
            lengths[len(last)] += 1
            first = re.match(r"[\W\d_]{0,3}([^\W\d_])(.?)", x.lstrip(EMPTY))
            verses += bool(first) and first[1].isupper() and not first[2].isupper()  # else all letters may be capitals
            if len(last) < 160:
                full[len(last)] += 1
                full[min(len(last) + 1 + len(first_word(x)), 161)] -= 1
        last = x if x.strip(EMPTY) else ""
    best, width, now = 0, 0, 0
    for i, n in enumerate(full):
        now += n
        if now > best:
            best, width = now, i
    longer = sum(n for x, n in lengths.items() if x > width + 3)
    least = 20 if WIDE.search(last) else 30
    return width if many >= 3 and width >= least and best * 5 >= many * 3 and longer * 10 < many and verses * 5 <= many * 4 else 0


def unwrapped(lines, width):
    """The paragraphs of a text with broken lines: [(kind, text, how many empty lines are above)]"""
    known = Counter()
    if any(x.endswith("-") for x in lines):
        known.update(re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*", " ".join(lines)))
    out, now, empty = [], [], 0
    pairs = list(zip(lines, lines[1:]))
    deeper = Counter(indent(b) for a, b in pairs if a and b and indent(a) < indent(b))
    by_indent = deeper.most_common(1)[0][0] if sum(deeper.values()) > 2 * sum(bool(b) and not a for a, b in pairs) else 0  # how far in a paragraph begins; 0 = below an empty line

    def end():
        nonlocal empty
        if not now:
            return
        least = min(map(indent, now))
        s = now[0].strip(EMPTY)
        for a, b in zip(now, now[1:]):
            first = first_word(b)
            if indent(a) < indent(b) or len(a) + 1 + len(first) <= width - width // 6 or first in ("*", "-", "•"):
                s += BR + "\xa0" * (indent(b) - least)
            elif s.endswith("-") and not s.endswith("--") and len(s) > 1 and s[-2].isalpha():
                m, n = re.search(r"[^\W\d_]+(?:-[^\W\d_]+)*-$", s), re.match(r"[^\W\d_]+(?:-[^\W\d_]+)*", first)
                if m and n and n[0][0].islower() and known[m[0] + n[0]] <= known[m[0][:-1] + n[0]] > 0:  # not part of the word
                    s = s[:-1]
            elif not (WIDE.match(first) and WIDE.match(s[-1])):
                s += " "
            s += b.strip(EMPTY)
        lines = s.split(BR)
        if len(lines) > 1 and statistics.median(map(len, lines)) >= 60:  # no verses: each was the end of a paragraph
            out.extend(("p", x.strip(EMPTY), 0 if i else empty) for i, x in enumerate(lines))
        else:
            out.append(("p", s, empty))
        empty = 0
        now.clear()

    for x in lines:
        if RULE.fullmatch(x):
            if len(now) == 1 and len(now[0]) < 80 and x[-1] in "=-~" and (empty or not out) and len(now[0]) < 2 * len(x) < 5 * len(now[0]) and not chapter(now[0].strip(EMPTY)):  # a line below its heading
                out.append(("h", now.pop().strip(EMPTY), 1 + (x[-1] != "=")))
            end()
            out.append(("r", "", 0))
            empty = 0
        elif not x:
            end()
            empty += 1
        elif WIDE.search(x) and chapter(x.strip(EMPTY)):
            end()
            out.append(("p", x.strip(EMPTY), empty))
            empty = 0
        else:
            if now and by_indent and (indent(x) == by_indent or indent(now[-1]) < indent(x)):
                end()
            now.append(x)
    end()
    return out


GUTENBERG = re.compile(r"^\*\*\* ?(START|END) OF (?:THE|THIS) PROJECT GUTENBERG .*$", re.M)
SAYS = re.compile(r"^(Title|Author): *(\S.*)", re.M)  # what archives write above a text..
LIST = re.compile(r"(?:^[A-Z][\w .-]{1,40}: *\S.*\n(?:[ \t]+\S.*\n)*\n?)+", re.M)  # ..in a list with the date and other things
PICTURE = re.compile(r"\[Illustration(?::[^\[\]]{0,600}(?:\[[^\[\]]{0,300}\][^\[\]]{0,300}){0,3})?\]")


def plain_text(s):
    """(title, author, [(kind, text, how many empty lines are above)], how many are usual) of a text file"""
    s = s.replace("\r\n", "\n").replace("\r", "\n").replace("\u2029", "\n").replace("\x85", "\n")
    marks = {m[1]: m for m in GUTENBERG.finditer(s)}
    begin = marks["START"].start() if "START" in marks else 4000
    head = s[:begin]
    says = {m[1]: m[2].strip() for m in reversed([*SAYS.finditer(head)])}
    title, author = says.get("Title", ""), person(says.get("Author", ""))
    if "START" in marks:
        s = s[marks["START"].end():marks["END"].start() if "END" in marks and marks["END"].start() > marks["START"].end() else None]
    elif says:
        s = LIST.sub(lambda m: "\n" if SAYS.search(m[0]) else m[0], head) + s[begin:]
    parts = PICTURE.sub(lambda m: "\0" + "".join(f"\n\n{x}\n\n" for x in m[0].strip("[]").split("\n") if chapter(x.strip())), s.replace("\0", "")).split("\0")
    for i, (a, b) in enumerate(zip(parts, parts[1:])):
        if a.endswith("\n") and b.startswith("\n"):  # it stood between two paragraphs, or in the middle of a sentence
            a, b = a.rstrip("\n"), b.lstrip("\n")
            parts[i], parts[i + 1] = a + (" " if re.search(r"[^\W\d_,;][,;]?$", a) and b[:1].islower() else "\n\n"), b
    s = "".join(parts).replace("\f", "\n\n\n")
    s = re.sub(r"(?<!\w)_([^_\n][^_]{0,300})_(?!\w)", r"\1", s)
    lines = [x.rstrip(EMPTY) for x in s.expandtabs(4).split("\n")]
    pieces = [lines]
    widths = [wrapped(lines)]
    if not widths[0]:  # several people may have written it, each with lines of their own length
        pieces, last = [], 0
        for i, x in enumerate(lines):
            if i - last > 400 and lines[i - 1] and (not x or indent(x)):
                pieces.append(lines[last:i])
                last = i
        pieces.append(lines[last:])
        widths = [wrapped(x) for x in pieces]
    out, width = [], max(widths) if sum(map(bool, widths)) * 2 >= len(widths) else 0
    for some, w in zip(pieces, widths):
        if width and (w or sum(len(x) > width + 3 for x in some) * 10 < len(some)):
            out += unwrapped(some, w or width)
            continue
        empty = 0
        for x in some:
            if RULE.fullmatch(x):
                out.append(("r", "", 0))
            elif x:
                out.append(("p", x.lstrip(EMPTY), empty))
            empty = 0 if x else empty + 1
    many = Counter(b[2] for b in out[1:] if b[0] == "p")
    usual = many.most_common(1)[0][0] if many else 0
    return title, author, out, usual


def text_file(b, text, code):
    s = decoded(b, code)
    if s.startswith("# "):  # this has been done before
        lines = s.replace("\r\n", "\n").split("\n")
        text.title, text.done = lines[0][2:].strip(), "\n".join(map(legible, lines))
        text.author = lines[1][5:].strip() if lines[1:] and lines[1].startswith("#### ") else ""
        return
    text.guess = 2
    text.title, text.author, blocks, text.usual = plain_text(s)
    many = sum(len(x) for _, x, _ in blocks)
    if sum(c == "\ufffd" or c < " " and c != "\t" for _, x, _ in blocks for c in x) * 20 > many:
        raise Problem("This is no text.")
    for kind, s, empty in blocks:
        if kind == "p":
            if empty > text.usual:
                text.gap()
            text.now = [legible(s)]
            n = len(text.blocks)
            text.end()
            for x in text.blocks[n:n + 1]:
                x.level = empty
        elif kind == "r":
            text.rule()
        else:
            text.block(kind, legible(s), empty)


# ---------- Markdown ----------

def markdown(s, text):
    s = legible(s.replace("\r\n", "\n").replace("\r", "\n"))
    m = re.match(r"---\n(.*?)\n(?:---|\.\.\.)\n", s[:20000], re.S)
    if m:
        s = s[m.end():]
        for key in "title", "author":
            v = re.search(rf"^{key}:\s*(.+)$", m[1], re.M | re.I)
            setattr(text, key, v[1].strip(" \"'[]") if v else "")
    notes, refs = {}, {}

    def define(m):
        (notes if m[1] else refs)[m[2].casefold()] = SPACES.sub(" ", m[3]).strip()
        return ""

    s = re.sub(r"^ {0,3}\[(\^?)([^\]\n]{1,200})\]:[ \t]*(.*(?:\n(?: {4}|\t).+)*)\n?", define, s, flags=re.M)
    used = {}

    def note(m):
        key = m[1].casefold()
        if key not in notes:
            return m[0]
        n = used.setdefault(key, len(used) + 1)
        if n == len(used) and notes[key]:
            text.notes.append(f"[{n}] {inner(notes[key])}")
            notes[key] = ""
        return f"[{n}]"

    def inner(s):
        """A paragraph without its marks"""
        kept = []  # what is no mark, behind signs that nobody uses
        keep = lambda x: kept.append(x) or f"\U000f0000{len(kept) - 1}\U000f0001"
        s = re.sub(r"(?: {2,}|\\)\n", BR, re.sub("[\U000f0000\U000f0001]", "", s))
        s = re.sub(r"\\([!-/:-@\[-`{-~])", lambda m: keep(m[1]), s)
        s = re.sub(r"(`{1,3})(?!`)([^`]{1,2000})\1", lambda m: keep(m[2].strip()), s)
        s = re.sub(r"!\[[^\]\n]{0,500}\](?:\([^)\n]{0,2000}\)|\[[^\]\n]{0,200}\])", "", s)
        s = re.sub(r"\[\^([^\]\n]{1,100})\]", note, s)
        s = re.sub(r"\[([^\[\]\n]{1,1000})\]\([^()\n]{0,2000}(?:\([^()\n]{0,200}\)[^()\n]{0,200})?\)", r"\1", s)
        s = re.sub(r"\[([^\[\]\n]{1,1000})\]\[([^\]\n]{0,200})\]", lambda m: m[1] if (m[2] or m[1]).casefold() in refs else m[0], s)
        s = re.sub(r"<((?:https?|mailto):[^>\s]{1,500})>", r"\1", s)
        s = re.sub(r"(\*{1,3}|_{1,3}|~~)(?=\S)([^*_~]{1,2000}?)(?<=\S)\1(?!\w)", lambda m: m[2] if m[1][0] != "_" or not m.string[max(m.start() - 1, 0):m.start()].isalnum() else m[0], s)
        if "<" in s:
            t = Text()
            Html(t).read(re.sub(r"<(?![/!a-zA-Z])", "&lt;", s))
            s = BR.join(b.text for b in t.blocks)
        else:
            s = legible(unescape(s))
        return re.sub("\U000f0000(\\d+)\U000f0001", lambda m: kept[int(m[1])], s)

    now, code, point = [], None, ""

    def end():
        nonlocal point
        if now:
            text.prefix, point = point, ""
            text.now = [inner("\n".join(now))]
            now.clear()
            text.end()
            text.prefix = ""

    for x in s.split("\n") + [""]:
        bare = x.strip()
        if code is not None:
            if bare.startswith(code[0]):
                text.now = [BR.join("\xa0" * min(len(y) - len(y.lstrip()), 8) + y.strip() for y in code[1:])]
                text.end()
                code = None
            else:
                code.append(x.expandtabs(4))
            continue
        m = re.match(r" {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#*)?$", x)
        if re.match(r"(`{3,}|~{3,})", bare):
            end()
            code = [bare[:3]]
        elif m:
            end()
            text.level = len(m[1])
            text.now = [inner(m[2] or "")]
            text.end()
            text.level = 0
        elif now and re.fullmatch(r"=+|-+", bare):  # the heading stands above
            s = inner(" ".join(now))
            now.clear()
            text.level = 1 if bare[0] == "=" else 2
            text.now = [s]
            text.end()
            text.level = 0
        elif re.fullmatch(r"(?:[*_-][ \t]*){3,}", bare):
            end()
            text.rule()
        elif not bare:
            end()
        elif (m := re.match(r"\s*(?:([-+*])|(\d{1,9}[.)]))\s+(?:\[([ xX])\]\s+)?(.*)", x)):
            end()
            point = (m[2] + " " if m[2] else "• ") + ({"": "", " ": "☐ "}.get(m[3] or "", "☑ "))
            now.append(m[4])
        elif bare.startswith("|") and bare.count("|") > 2:
            end()
            if not re.fullmatch(r"[|:\s-]+", bare):
                text.now = [" | ".join(inner(c.strip()) for c in bare.strip("|").split("|") if c.strip())]
                text.end()
        else:
            now.append(re.sub(r"^(?:\s{0,3}>\s?)+", "", x).rstrip(" ") + ("  " if x.endswith("  ") else ""))
    if code:
        text.now = [BR.join(code[1:])]
        text.end()
    end()


# ---------- PDF ----------

PLACED = re.compile(r'<page |<block xMin="([-\d.]+)" yMin="[-\d.]+" xMax="([-\d.]+)"|<(line)|<word xMin="([-\d.]+)" yMin="([-\d.]+)" xMax="([-\d.]+)" yMax="([-\d.]+)">([^<]*)<')
PAGE_NUMBER = re.compile(r"\W*(?:(?:page|seite|p\.) *)?(?:\d{1,4}|[ivxlc]{1,7})(?: *(?:/|of|von) *\d{1,4})?\W*", re.I)
DOTS, ENTRY = re.compile(r"(?:[.·…_] ?){4,}\s*\w{1,5}$"), re.compile(rf"(?:{NUMERAL})[.)] \S")  # in a list of contents
MARK = re.compile(r"[\[(]?(?:\d{1,3}|[*†‡§])[\])]?[.\s]?\s*\S")


class Line:
    """A line of a page, or a piece of one: from x to x1, and how far below the edge of the page"""
    def __init__(self, page, column):
        self.page, self.column = page, column  # column: from where to where the lines around it go, and how many they are
        self.words, self.text = [], ""

    def end(self):
        if self.words:
            self.text = legible(SPACES.sub(" ", " ".join(unescape(w[4]) for w in self.words))).strip()
            self.x, self.x1 = self.words[0][0], self.words[-1][2]
            # what stands higher or lower, or is smaller, does not matter: half of its letters tell
            long = sorted((round((w[3] - w[1]) * 2) / 2, w[1]) for w in self.words for _ in w[4])
            self.size, self.y = long[len(long) // 2]
        return self.text and self.x1 > self.x

    def first(self):
        """How long its first word is"""
        return len(self.text.split(None, 1)[0]) * (self.x1 - self.x) / len(self.text)


def pdf(path, text, progress):
    program = shutil.which("pdftotext")
    if not program:
        how = next((h for tool, h in (("apt-get", "sudo apt-get install poppler-utils"), ("dnf", "sudo dnf install poppler-utils"), ("pacman", "sudo pacman -S poppler"),
                                      ("zypper", "sudo zypper install poppler-tools"), ("brew", "brew install poppler")) if shutil.which(tool)), "")
        raise Problem("PDF files need the program pdftotext" + (f". Type this, then try again:\n  {how}" if how else ", which is part of Poppler. Install that, then try again."))
    with tempfile.TemporaryFile() as said, subprocess.Popen([program, "-bbox-layout", "-enc", "UTF-8", os.path.abspath(path), "-"], stdout=subprocess.PIPE, stderr=said) as p:
        stop = threading.Timer(600, p.kill)
        stop.start()
        b = p.stdout.read(MOST + 1)
        late = stop.finished.is_set()
        stop.cancel()
        p.kill()
        said.seek(0)
        why = said.read(10000)
    if late:
        raise Problem("This PDF takes too long.")
    if len(b) > MOST:
        raise Problem("This is no book: it is far too large.")
    s = b.decode("utf-8", "replace")
    if "<page " not in s:
        raise Problem("This PDF is locked with a password." if b"assword" in why else "This PDF is damaged, or the program pdftotext is not the one of Poppler.")
    progress(.4)
    about = {k.lower(): unescape(v).strip() for k, v in re.findall(r'<meta name="(\w+)" content="([^"]*)"', s[:5000])}
    m = re.search("<title>([^<]*)</title>", s[:5000])
    if m and not re.search(r"\.\w{2,4}$|^(?:untitled|microsoft word.*|unknown)?$", m[1].strip(), re.I):
        text.title = unescape(m[1]).strip()
    text.author = person(about.get("author", ""))
    pages, column = [], [0, 0, 0]
    for m in PLACED.finditer(s):
        if m[4]:
            if pages and pages[-1]:
                pages[-1][-1].words.append((*map(float, m.groups()[3:7]), m[8]))
        elif m[1]:
            column = [float(m[1]), float(m[2]), 0]
        elif not m[3]:
            pages.append([])
        elif pages:
            column[2] += 1
            pages[-1].append(Line(len(pages), column))
    for lines in pages:
        some, lines[:] = [x for x in lines if x.end() and (x.size < 2 * (x.x1 - x.x) or len(x.text) < 3)], []  # what stands upright is no text
        for x in some:
            above = lines[-1] if lines else None
            if above and abs(above.y - x.y) < .3 * x.size and 0 <= x.x - above.x1 < 4 * x.size and len(above.words) < 300:  # pieces of the same line
                above.words += x.words
                above.end()
            else:
                lines.append(x)
    if sum(len(x.text) for lines in pages for x in lines) < 20 * len(pages):
        raise Problem("This PDF has only pictures of its pages, but no text.")
    if sum(len(x.text) for x in pages[0]) < 300:
        text.sheet = True
        text.picture = lambda: subprocess.run(["pdftoppm", "-singlefile", "-png", "-scale-to-x", "512", "-scale-to-y", "-1", os.path.abspath(path)],
                                              stdin=subprocess.DEVNULL, capture_output=True, timeout=60).stdout
    progress(.7)
    text.guess = 1
    sizes = Counter()
    for lines in pages:
        for x in lines:
            sizes[x.size] += len(x.text)
    body = max(sizes.most_common(1)[0][0], 1)
    pdf_text(without_margins(pages, body), body, text)
    first = text.blocks[:20]
    if letters(text.title) not in letters(" ".join(b.text for b in first)) or not text.title:  # what the papers say is often anything
        text.title = min(([b.level, i, b.text.replace(BR, " ")] for i, b in enumerate(first) if b.kind == "h" and not chapter(b.text)), default=[text.title])[-1]


def without_margins(pages, body):
    """All lines, without what stands above and below the text of each page"""
    def shape(x):  # "Chapter 5" is many times above the pages of a chapter, but "Chapter 6" is something else
        return x.size, x.text.casefold() if chapter(x.text) else re.sub(r"\d+|\b[ivxlc]{1,7}\b", "0", x.text.casefold())

    ends = []
    for lines in pages:
        order = sorted(lines, key=lambda x: x.y)
        ends.append(order[:2] + order[2:][-2:])
    often = Counter(x for some in ends for x in {shape(x) for x in some})
    away = {id(x) for some in ends for x in some if often[shape(x)] > (2 if chapter(x.text) else max(2, len(pages) // 12)) or PAGE_NUMBER.fullmatch(x.text) and x.size < body * 1.12}
    return [x for lines in pages for x in lines if id(x) not in away]


def pdf_text(lines, body, text):
    """Paragraphs, headings and footnotes, as the places and sizes of the lines tell them. body: the usual size"""
    heads = {id(x): x.size for x in lines if x.size > body * 1.12 and len(x.text) < 2 * HEADING and sum(map(str.isalnum, x.text)) * 5 > len(x.text) * 3
             and re.search(r"[^\W\d_]{3}|^(?:\d{1,3}|[IVXLC]{1,8})\W?$", x.text) and (x.size > body * 1.4 or not x.text[0].islower())}
    for x, below in zip(lines, lines[1:]):
        if x.text[-1] == "-" and id(below) not in heads:  # the first words of a paragraph
            heads.pop(id(x), None)
    levels, above = {}, None
    for z in sorted(set(heads.values()), reverse=True):  # nearly the same is the same
        levels[z] = levels[above] if above and above - z < body * .08 else min(len(set(levels.values())) + 1, 6)
        above = z
    usual = Counter(round(b.y - a.y, 1) for a, b in zip(lines, lines[1:]) if a.page == b.page and a.size == b.size == body and 0 < b.y - a.y < 3 * body)
    pitch = usual.most_common(1)[0][0] if usual else body * 1.2
    pages = {}
    for x in lines:
        if x.size == body and len(pages.setdefault(x.page, [])) < 200:
            pages[x.page].append(x)
    for x in lines:
        if x.column[2] < 3:  # a block of one or two lines does not tell how long they may be
            near = [y for y in pages.get(x.page, ()) if y.x < x.x1 and x.x < y.x1]
            if near:
                x.column = Counter(round(y.x) for y in near).most_common(1)[0][0], max(y.x1 for y in near), 0
    lowest = {}  # where the text of a page ends; below it are the footnotes
    for x in lines:
        if x.size >= body * .93:
            lowest[x.page] = max(lowest.get(x.page, 0), x.y)
    known = set(re.findall(r"[^\W\d_]+", re.sub(r"\S+[-\xad]\n\S+", " ", "\n".join(x.text for x in lines))))
    now, notes, gap, initial, above = "", [], 3, "", None

    def end():
        nonlocal now
        if now:
            text.block("p", now, gap)
        for x in notes:
            text.block("p", x)
        now = ""
        notes.clear()

    for i, x in enumerate(lines):
        s = x.text
        if x.size > body * 1.6 and len(s) == 1 and s.isalpha():  # the first letter of a chapter
            end()
            initial, above = s, None
            continue
        if id(x) in heads and not initial:
            end()
            b = text.blocks[-1] if text.blocks else None
            below = x.y - lines[i - 1].y if i and lines[i - 1].page == x.page else -1
            if b and b.kind == "h" and b.level == levels[x.size] and 0 <= below < 2.2 * x.size and len(b.text) < HEADING:
                b.text += (BR if below > x.size / 2 else " ") + s
            else:
                text.block("h", s, levels[x.size])
            above = None
            continue
        if x.size < body * .93 and x.y > lowest.get(x.page, 0) and (notes or MARK.match(s)):
            if notes and not MARK.match(s):
                notes[-1] += " " + s
            else:
                notes.append(s)
            continue
        left, right = x.column[:2]
        after = lines[i + 1] if i + 1 < len(lines) and lines[i + 1].column is x.column else None
        dented = x.x - left > .6 * body and not s[0].islower() and not (after and abs(after.x - x.x) < .3 * body)
        same = above and above.page == x.page and x.y > above.y
        distance = (x.y - above.y) / pitch if same else 1
        if not above or dented or distance > 1.4 or abs(above.size - x.size) > body * .07 or above.x1 + x.first() + body * .3 < above.column[1] or DOTS.search(above.text) or (
                re.search(r"\s\d{1,4}$", above.text) and ENTRY.match(s)):
            end()
            gap = round(distance) - 1 if above else 3
        if now.endswith(("-", "\xad")) and len(now) > 1 and now[-2].isalpha() and s[0].islower():
            a, b = re.search(r"[^\W\d_]+$", now[:-1]), re.match(r"[^\W\d_]+", s)
            joined = a and b and (a[0] + b[0] in known or not (a[0] in known and b[0] in known))
            now = now[:-1] + s if joined else now + s
        else:
            now += (" " if now else "") + initial + s
        initial, above = "", x
    end()


# ---------- from paragraphs to a book ----------

def footnotes(t):
    """Puts each note behind the paragraph it belongs to. What leads to a note, and what back from it, tells itself: they lead to
    each other, or the note begins with the same sign"""
    where = {id(b): i for i, b in enumerate(t.blocks)}
    here = [[int(n) for n in LINK.findall(b.text)] for b in t.blocks]
    says, moved, shown = {}, set(), {}

    def begins(label, b):
        return label and re.match(rf"\W*{re.escape(label)}(?!\w)", LINK.sub(lambda m: t.links[int(m[1])][1], b.text))

    def lead(target, label):
        """To this block; or to the one behind it, if the name stands at its end, and that one begins with the sign of the note"""
        b = t.behind.get(target)
        b = b if b is not None and begins(label, b) else t.at.get(target)
        return b if b is not None and id(b) in where else None
    leads = [lead(target, label) for target, label, _ in t.links]

    def note_text(n, block):
        """All blocks of the note, or none if it is too long; and its text without its sign, which may be that of the page and its own: 3:1"""
        blocks = t.span.get(t.links[n][0]) or [block]
        blocks = [b for b in blocks if b.text]
        if any(b.kind == "h" and len(b.text) > 12 for b in blocks) or sum(len(b.text) for b in blocks) > NOTE:
            return None, ""
        label = re.escape(t.links[n][1])
        s = " ".join(LINK.sub(lambda m: t.links[int(m[1])][1] + "\uf8ff", b.text) for b in blocks if b.kind != "h")
        return blocks, re.sub(rf"^[\s\[({{]*(?:\d{{1,4}}:)?{label}(?!\w)[\s\])}}.:\uf8ff]*|[\[({{][\s\uf8ff]*[\])}}]", "", s).replace("\uf8ff", "").strip(" \xa0" + BR)

    def is_first(n, block):
        """Nothing but signs stands before this link"""
        return not letters(LINK.sub(lambda m: t.links[int(m[1])][1], block.text[:block.text.index(f"\uf8fe{n}\uf8ff")]))

    def is_note(n, block, to, back):
        """In some books the notes stand before their text. Of two places that lead to each other the note is the one that begins with its link"""
        sure, there = t.links[n][2], t.links[back[-1]][2] if back else 0
        return sure < 3 == there or 0 < sure <= there and is_first(n, block) and not any(is_first(m, to) for m in back)

    for i, b in enumerate(t.blocks):
        for n in here[i] if id(b) not in moved else ():  # a note to a note stays where it is
            target, label, sure = t.links[n]
            to = leads[n]
            if n in says:
                continue
            if to is None:
                says[n] = f"[{label}]" if sure > 1 else label
                continue
            back = [m for m in here[where[id(to)]] if leads[m] is b] if to is not b else []
            starts = begins(label, to)
            if not sure:  # back to the text
                says[n] = ""
            elif not is_note(n, b, to, back) and (sure == 3 or where[id(to)] > i and (back or sure == 2 and to.kind != "h" or starts and to.kind == "p")):
                says[n] = f"[{label}]"
                blocks, s = note_text(n, to)
                if blocks and s and id(to) not in shown and to is not b and not any(id(x) in moved for x in blocks):
                    for m in back:
                        says.setdefault(m, "")
                    shown[id(to)] = n
                    b.notes = [*b.notes, f"[{label}] {s}", *(x for y in blocks for x in y.notes)]
                    moved.update(id(x) for x in blocks)
            else:
                says[n] = f"[{label}]" if sure > 1 else label
    for b in t.blocks:
        if "\uf8fe" in b.text:
            b.text = SPACES.sub(" ", LINK.sub(lambda m: says.get(int(m[1]), ""), b.text)).strip()
    t.blocks = [b for b in t.blocks if id(b) not in moved and (b.text or b.kind in "rg")]


NOTHING = re.compile(r"(?:start|(?:start|begin) reading|commencer la lecture|text|untitled|unknown|cover|title ?page|section ?\d*|part ?\d{3,}|chapter_?\d+\.\w+|[\w-]*\.(?:x?html?|xml)|\W*)", re.I)


def by_contents(t):
    """The list of contents knows best what a chapter is. Its titles are looked for where they lead to, or put there"""
    if not t.contents:
        return
    where = {id(b): i for i, b in enumerate(t.blocks)}
    before = {}
    for depth, title, target in t.contents[:5000]:
        b = t.at.get(target) or t.at.get(target.split("#")[0] + "#")
        i, want = where.get(id(b)), letters(title)
        if i is None or not want:
            continue
        for j in range(i, min(i + 4, len(t.blocks))):
            b, is_ = t.blocks[j], letters(t.blocks[j].text)
            if b.listed or len(b.text) > 2 * HEADING or b.kind in "rg":
                continue
            if is_ == want or len(is_) > 2 and (want.startswith(is_) or want.endswith(is_) and b.kind == "h" or b.kind in "hn" and (is_.startswith(want) or is_.endswith(want))):
                b.kind, b.listed = "h", depth
                nxt = t.blocks[j + 1] if j + 1 < len(t.blocks) else None
                if nxt and is_ != want and nxt.kind != "n" and nxt.text and is_ + letters(nxt.text) == want:
                    nxt.kind = "n"
                break
            if b.kind == "h" and re.fullmatch(rf"(?:{NUMERAL})\W?", b.text) and is_ in want:  # "5", where the list says "Chapter 5: ..."
                b.text, b.listed = title, depth
                break
        else:
            if not NOTHING.fullmatch(title):
                before.setdefault(i, []).append((depth, title))
    out = []
    for i, b in enumerate(t.blocks):
        for depth, title in before.get(i, ()):
            new = Block("h", title, 1)
            new.listed = depth
            out.append(new)
        out.append(b)
    t.blocks = out


def by_words(t):
    """In a text without any headings they are recognized by what they say, or by how alone they stand"""
    heads = [b for b in t.blocks if b.kind == "h"]
    if len(heads) < 2:
        t.guess = 2
    if not t.guess or t.guess == 1 and sum(chapter(b.text) is not None for b in heads) > 1:
        return
    some = [b for b in t.blocks if b.kind != "g"]
    found = {i: x for i, b in enumerate(some) if b.kind == "p" and (x := chapter(b.text))}
    often = Counter(x[1] for x in found.values())
    found = {i: x for i, x in found.items() if often[x[1]] > 1 or not re.search(rf" (?:{WORD})$", x[2]) or x[0] == 1 and re.search(rf" (?:{NUMERAL})$", x[2], re.I)}
    value = 0
    if len(found) < 2:  # nothing but numbers, one after the other
        numbers = {}
        for i, b in enumerate(some):
            m = re.fullmatch(r"\W*(\d{1,3}|[IVXLC]{1,8})\W*", b.text) if b.kind == "p" and len(b.text) < 14 else None
            if m and m[1] in (str(value + 1), number(value + 1, "I")):
                value += 1
                numbers[i] = 1, "", b.text, ""
        if value > 2:
            found.update(numbers)
    for i, (deep, _, first, name) in sorted(found.items()):
        b = some[i]
        b.kind, b.level = "h", deep
        if name and len(b.text) > 80:
            b.text = first + BR + name
        elif ENOUGH.fullmatch(b.text):
            j, n = next(((j, x) for j, x in enumerate(some[i + 1:i + 5], i + 1) if x.kind != "r"), (0, None))
            if n and n.kind == "p" and j not in found and len(n.text) < 64 and BR not in n.text and n.text[-1] not in ".,;:!?…\"”»" and j + 1 < len(some):
                n.kind = "n"
    if t.guess < 2:
        return
    alone = {}  # what stands far from everything else, and what is written in capitals
    for i, b in enumerate(some[:-1]):
        s, after = b.text, some[i + 1]
        more = b.level - t.usual if i else 3
        if b.kind != "p" or more < 1 or after.kind == "p" and not after.level or len(s) > 70 or BR in s or s[-1] in ",;:-" or sum(map(str.isalpha, s)) < 3:
            continue
        capital = s == s.upper() != s.lower()
        if capital or more > 1 and not (s[-1] in ".!?…" and s.count(" ") > 5):
            alone[i] = more
    if len(alone) * 6 < len(some):
        far = max(alone.values(), default=0) > 2
        for i, more in alone.items():
            some[i].kind, some[i].level = "h", (0 if len(found) > 1 else 1) if more > 2 else 6 if far or found else 1


def names(blocks):
    """A heading right below "CHAPTER I." is its name, unless there are more like it before the next chapter"""
    for i, b in enumerate(blocks[1:], 1):
        above = blocks[i - 1]
        if b.kind != "h" or above.kind != "h" or above.links_below or not ENOUGH.fullmatch(above.text) or ENOUGH.fullmatch(b.text) or not (above.level <= b.level or above.listed and not b.listed):
            continue
        after = next((c for c in blocks[i + 1:] if c.kind == "h" and c.level <= b.level), None)
        if not after or after.level < b.level or b.level == above.level and ENOUGH.fullmatch(after.text):
            b.kind = "n"


CONTENTS = re.compile("(?:table of )?contents|inhalt(?:sverzeichnis)?|table des matières|sommaire|índice|indice|sommario|inhoud|innehåll|indhold|innhold|spis treści|obsah|tartalom|содержание|оглавление|зміст|περιεχόμενα|目录|目錄|目次|차례|목차", re.I)


def without_contents(blocks):
    """A list of the chapters is of no use where nothing leads to them: the player has its own"""
    titles, last = set(), ""
    for b in blocks:
        if b.kind in "hn":
            titles |= {letters(b.text), last + letters(b.text), *map(letters, b.text.split(BR))}
            last = letters(b.text) if b.kind == "h" else ""

    def entry(s):
        """Is it one of the titles? A number may be before it, and that of a page behind it"""
        both = s, re.sub(r"[\s.·…_|\t]*(?:\d{1,4}|[ivxlc]{1,7})$", "", s)
        return any(letters(x) in titles or letters(re.sub(r"^\W*(?:\d{1,3}|[IVXLC]{1,8})\b\W*", "", x)) in titles for x in both)

    matches = lambda b: b.kind == "p" and len(b.text) < 5000 and (sum(map(entry, b.text.split(BR))) * 2 > b.text.count(BR) or b.linked * 5 > len(b.text) * 4)
    out, run, away, told = [], [], False, False

    def end():
        nonlocal away
        rest = []
        while run and not matches(run[-1]):
            rest.insert(0, run.pop())
        lines = [x for b in run for x in b.text.split(BR) if x]
        found = sum(map(entry, lines))
        if len(lines) < 3 or found * 4 < len(lines) * 3 or told and not away and not all(b.linked * 5 > len(b.text) * 4 for b in run if matches(b)):
            out.extend(run)
        else:
            away = True
        out.extend(rest)
        run.clear()

    for i, b in enumerate(blocks):
        if 2000 < i < len(blocks) - 2000:  # it stands at the beginning or at the end
            end()
            out.append(b)
        elif matches(b) or run and (b.kind == "g" or b.kind == "p" and len(b.text) < 80):
            run.append(b)
        else:
            end()
            if b.kind == "h":  # what stood above the list, and a few lines that are left of it
                top = next((i for i in range(len(out) - 1, max(len(out) - 8, -1), -1) if CONTENTS.fullmatch(out[i].text.strip(" .:"))), None)
                if top is not None and all(not x.text or away and x.kind == "p" and len(x.text) < HEADING for x in out[top + 1:]):
                    del out[top:]
                away = False
            if b.text:
                told = b.kind == "p" and len(b.text) > TOLD  # a list right below that belongs to it: "These are the kinds of indexes:"
            out.append(b)
    end()
    return out


def without_name(blocks):
    """A list of links was below these. What it was called goes, too, and short lines below that"""
    for i in range(len(blocks) - 1, -1, -1):
        b = blocks[i]
        if CONTENTS.fullmatch(b.text.strip(" .:")):
            del blocks[i:]
            break
        if b.text and (b.kind != "p" or len(b.text) >= HEADING):
            break
    for b in blocks[-1:]:
        b.links_below = True


def followed(blocks, rank):
    """Without the headings that nothing follows: at the end, and above a greater one. But a long one within the book is a sentence, as
    "This is the end of the first stage of Pip's expectations". Many in a row are a list of the chapters"""
    again = Counter(letters(b.text) for b in blocks if b.kind == "h")
    out, run, begun = [], [], False
    depth = lambda b: (rank(b)[0] > 0, rank(b)[1])  # "Exercises" comes again and again, but there is something below it
    for b in [*blocks, None]:
        if b and b.kind != "p":
            run.append(b)
            continue
        heads = [x for x in run if x.kind == "h"] if b else []
        row = heads[:]
        again.subtract(letters(x.text) for x in heads)
        listed, below = [], {}  # those that come again, and not only as a smaller one in this row
        for i in range(len(heads) - 1, -1, -1):
            s, r = letters(heads[i].text), rank(heads[i])
            if len(heads) > 3 and i < len(heads) - 1 and (again[s] or below.get(s, (9,)) <= r):
                listed.append(i)
            below[s] = min(below.get(s, r), r)
        if len(heads) > 6 and not listed:
            listed = len(heads) - 2, 0
        if listed:
            del heads[listed[-1]:listed[0] + 1]
        said = {id(x) for x in heads if begun and len(x.text) > SENTENCE}
        begun |= bool(row)
        good = {id(x) for x, y in zip(heads, [*heads[1:], None]) if not y or depth(y) >= depth(x)}
        keep = False
        for x in run:
            keep = id(x) in good if x.kind == "h" else keep
            if not keep and id(x) in said:
                x.kind = "p"
            if keep or x.kind in "prg":
                out.append(x)
        out += [b] if b else []
        run.clear()
    return out


BY = words("by von par por de di door av af przez autor author written writtenby автор")
WITHIN = words("von van der den de la le du di da del dos y e af av of")  # small words in names
MINOR = WITHIN | words("a an and the in on at to for from with by or und im am zum zur dem des das die et les des en un une el los las il lo i o och og")
# What stands before the first chapter and says nothing about the story: the edition, and who has typed the text
EDITION = re.compile(r"\W*(?:[\w.'’-]+ ){0,3}(?:edition|ausgabe|auflage|édition|edición|edizione|edição|uitgave|wydanie|upplaga|udgave|издание)(?:[ ,.:]+[\w.,-]+){0,3}\W*", re.I)
TYPED = re.compile(r"(?:(?:this|the) )?(?:e-?(?:text|book) )?(?:was )?(?:(?:e-?text )?prepared|produced|transcribed|scanned|typed|digiti[sz]ed)(?: \S+){0,4}? (?:by|from) .{3,300}", re.I)


def only_by(lines):
    """Nothing but "by" or "written by\""""
    return bool(lines) and all(x[:1].isalnum() and all(letters(w) in BY for w in x.split()) for x in lines)


def its_license(b):
    """A line that says where the text of Project Gutenberg begins or ends"""
    return GUTENBERG.fullmatch(b.text.replace(BR, " ")) if b.text[:3] == "***" else None


def without_license(t):
    """The same pages are in front of and behind every book of Project Gutenberg"""
    marks = {}
    for i, b in enumerate(t.blocks):
        if m := its_license(b):
            marks.setdefault(m[1], i)
    first, last = marks.get("START", -1), marks.get("END", len(t.blocks))
    if 0 <= first < 60 and first < last:
        head = "\n".join(b.text.replace(BR, "\n") for b in t.blocks[:first])
        for key in "title", "author":
            m = re.search(rf"^{key}: *(.+)$", head, re.M | re.I)
            setattr(t, key, getattr(t, key) or (m[1] if m else ""))
        t.blocks = t.blocks[first + 1:last]


THE_END = re.compile(r"\W*(?:the end|end|ende|fin|finis|fine|einde|koniec|konec|конец|fim|slut|完|終|终|끝)\W*", re.I)


def in_calm(s):
    """THE SEA ROAD is The Sea Road on a small display"""
    if not s.isupper() or len(letters(s)) < 6:
        return s
    word = lambda m: m[1].capitalize() + (m[2].lower() if len(m[2]) < 4 else m[2][0] + m[2][1:].capitalize())  # Alice's, O'Brien
    return " ".join(x.lower() if i and letters(x) in MINOR else x if re.fullmatch(r"X{0,3}(?:IX|IV|V?I{0,3})\W*", x) else re.sub(r"([^\W\d_]+)((?:['’][^\W\d_]+)?)", word, x)
                    for i, x in enumerate(s.split()))


def by_whom(t):
    """(the author, the lines of the title) as many texts begin: a title, below it "by" and a name"""
    top = [b.text for b in t.blocks[:12] if not TYPED.fullmatch(b.text[:400].replace(BR, " "))]
    lines = [x.strip() for s in top for x in s.split(BR, 20) if x.strip()]
    for i, s in enumerate(lines):
        if letters(s) in BY:
            s += " " + "".join(lines[i + 1:i + 2])
        m = re.fullmatch(r"(?:by|von|par|por|di|door|af|av|przez)\s+(\D{5,50})", s, re.I)
        name = m[1].split("/")[0].split() if m and letters(m[0]) != letters(t.title) else []
        if 1 < len(name) < 6 and all(x[0].isupper() or x in WITHIN for x in name):
            title = lines[:i]
            if len(title) > 4 or any(len(x) >= HEADING or chapter(x) for x in title):
                title = []
            more = title and letters(title[0].split()[-1]) in MINOR  # THE STRANGE CASE OF / DR. JEKYLL AND MR. HYDE
            return in_calm(" ".join(x.title() if x.isupper() and len(x) > 2 and not s.isupper() else x for x in name)), title[:1 + bool(more)]
    return "", []


def only_title(name, author):
    """The name of a file often tells the author as well, and so do some titles: "Title - Author", "Author - Title", and his own names in any order. He stands below
    the title already"""
    names = lambda s: sorted(filter(None, map(letters, s.split())))
    who = names(author)
    for m in re.finditer(" - ", name):
        before, behind = name[:m.start()], name[m.end():]
        if who and who == names(behind):
            return before
        if who and who == names(before):
            return behind
    return name


def assembled(t, name):
    """(title, author, the text for the player)"""
    if t.done:
        return t.title, t.author, t.done
    without_license(t)
    footnotes(t)
    by_contents(t)
    by_words(t)
    whose, lines = by_whom(t)
    author = SPACES.sub(" ", legible(t.author)).strip(" ,;") or whose
    title = re.sub(r"[\s:*∗†‡§]+$", "", SPACES.sub(" ", legible(t.title or " ".join(lines)))).strip(" -–—,;")
    title = in_calm(only_title(title or name, author))
    first = letters(next((b.text for b in t.blocks if b.kind == "h" and b.level == 1), ""))
    title = next((x.strip() for x in re.split(r"\s[|·–—-]\s", title) if first and letters(x) == first), title)  # without the name of a site beside it
    person = author.split()
    of_book = {letters(title), letters(title.split(":")[0]), letters(author), letters("".join(person[:1] + person[-1:]))} - {""}
    by_line = tuple(x + letters(author) for x in BY if author)
    of_book |= {*by_line} | (set() if t.title else set(map(letters, lines)))
    idle = lambda s: letters(s) in of_book or letters(s).startswith(by_line) and len(letters(s)) < len(letters(author)) + 14 or EDITION.fullmatch(s)
    again = Counter(letters(b.text) for b in t.blocks if b.kind == "h")
    blocks, front = [], 0
    for i, b in enumerate(t.blocks):
        if i and t.blocks[i - 1].links_below:
            without_name(blocks)
        front += bool(b.text)
        if front < 12 and b.text and len(b.text) < 200:  # its own name, on the first pages..
            lines = [] if TYPED.fullmatch(b.text.replace(BR, " ")) else [x for x in b.text.split(BR) if not idle(x)]
            after = next((c for c in t.blocks[i + 1:] if c.text), None)
            by = b.kind == "p" and only_by(lines) and b.text.endswith(lines[-1])
            if not by or after and idle(after.text.split(BR)[0]):  # "by" goes only with the name below it
                if letters(b.text) in of_book or not letters("".join(lines)) or only_by(lines) or (
                        b.kind == "h" and len(letters(b.text)) > 5 and letters(b.text) in letters(title) and (front < 2 or after and after.kind == "h")):
                    continue
                b.text = BR.join(lines)
        is_ = letters(b.text) if len(b.text) < 200 else ""
        if b.kind == "h" and is_ in of_book and again[is_] > 2:  # ..or above each of them. But in a play it may be the name of who speaks
            after = next((c for c in t.blocks[i + 1:] if c.text), None)
            if not after or after.kind in "hn":
                continue
        last = blocks[-1] if blocks else None
        if b.kind in "hn" and last and last.kind in "hn" and letters(last.text) == is_ and not last.links_below:
            last.listed = last.listed or b.listed
            continue
        blocks.append(b)
    for b in [b for b in blocks if b.text][-1:]:
        if THE_END.fullmatch(b.text):
            b.kind = "p"  # headings that nothing follows go
    names(blocks)
    rank = lambda b: (0, b.listed) if b.listed else (2 if again[letters(b.text)] > 3 and not chapter(b.text) else 1, b.level)  # last: "Note", again and again
    blocks = followed(without_contents(blocks), rank)
    if not blocks:
        raise Problem("There is no text in it.")
    # which of them are chapters, and which only stand between two paragraphs
    letters_in = sum(len(b.text) for b in blocks if b.kind == "p")
    many, signs, count = Counter(rank(b) for b in blocks if b.kind == "h"), {}, 0
    for r in sorted(many):
        count += many[r]
        if signs and (r[0] == 2 or letters_in < count * CHAPTER and count - many[r] > 2 or r[1] > 5 or count > MOST_CHAPTERS):
            signs[r] = "####"
        else:
            signs[r] = "#" if count - many[r] < 2 else "##"
    gaps = sum(b.kind == "g" for b in blocks) * 3 > sum(b.kind == "p" for b in blocks)  # between all paragraphs: then they mean nothing
    out = []
    for sign, s in ("#", title), ("####", author):
        out += [f"{sign} {shortened(s)}"] * bool(s) + [s] * (len(s) > HEADING)
    for i, b in enumerate(blocks):
        s = b.text
        if b.kind in "hn":
            first, _, more = s.partition(BR)
            some = (first, more) if b.kind == "h" and more and ENOUGH.fullmatch(first) else (s,)
            for j, s in enumerate(some):
                s = s.replace(BR, " ")
                out.append(f"{'###' if j or b.kind == 'n' else signs[rank(b)]} {shortened(s)}")
                if len(s) > HEADING:
                    out.append(s)
        elif b.kind == "p":
            out.append(f"#### {s}" if i == len(blocks) - 1 and THE_END.fullmatch(s) else re.sub(r"^(#{1,6}) ", "\\1\xa0", s))  # that would be a heading
        elif 0 < i < len(blocks) - 1 and blocks[i - 1].kind == "p" and blocks[i + 1].kind in "pr" and (b.kind == "r" or not gaps and blocks[i + 1].kind == "p"):
            out.append("* * *" if b.kind == "r" else "")
        out += (n.replace("\n", " ").strip() for n in b.notes if not re.fullmatch(r"\[[^\]]*\]\s*", n))
    return title, author, "\n".join(out) + "\n"


def shortened(s):
    if len(s) <= HEADING:
        return s
    return s[:HEADING].rsplit(" ", 1)[0][:HEADING - 1].rstrip(" ,;:.-") + "…"


# ---------- files ----------

OTHERS = {
    "Kindle": "Kindle books can't be read here. The free program Calibre turns those without a lock into EPUB.",
    "doc": "This is an old Word file. Open it in Word or LibreOffice, save it as .docx, and try that one.",
    "other": "{} files can't be read here. The free program Calibre turns many books into EPUB.",
}


def read(path, text, progress, code):
    """Finds out what the file is, whatever it is called, and reads it"""
    end = path.suffix.lower()
    if path.stat().st_size > MOST:
        raise Problem("This is no book: it is far too large.")
    with open(path, "rb") as f:
        head = f.read(4096)
    if head[:4] == b"PK\x03\x04" or head[:4] == b"PK\x05\x06":
        a = Archive(path)
        if a.find("word/document.xml"):
            return docx(a, text, progress)
        if a.find("META-INF/container.xml") or any(n.lower().endswith(".opf") for n in a.names):
            return epub(a, text, progress)
        if a.find("content.xml"):
            return odt(a, text, progress)
        books = [n for n in a.names if n.lower().endswith((".fb2", ".html", ".htm", ".xhtml", ".txt", ".md", ".rtf")) and not n.startswith("__MACOSX")]
        if len(books) == 1 or books and all(n.lower().endswith((".html", ".htm", ".xhtml")) for n in books):
            for i, n in enumerate(sorted(books)):
                progress(i / len(books))
                contents(a.read(n), PurePosixPath(n).suffix.lower(), text, progress, code)
            return None
        raise Problem("There is no book in this archive." if not books else "There are several books in this archive. Unpack it first.")
    if head[:5] == b"%PDF-" or b"%PDF-" in head[:1024]:
        return pdf(path, text, progress)
    if head[60:68] in (b"BOOKMOBI", b"TEXtREAd") or head[:8] == b"\xeaDRMION\xee" or end in (".mobi", ".azw", ".azw3", ".azw4", ".kfx", ".prc", ".kpf"):
        raise Problem(OTHERS["Kindle"])
    if head[:4] == b"\xd0\xcf\x11\xe0":
        raise Problem(OTHERS["doc"])
    if end in (".lit", ".djvu", ".djv", ".chm", ".cbz", ".cbr", ".cb7", ".pdb", ".lrf", ".ibooks", ".mp3", ".m4b", ".jpg", ".png", ".rar", ".7z"):
        raise Problem(OTHERS["other"].format(end[1:].upper()))
    return contents(path.read_bytes(), end, text, progress, code)


def contents(b, end, text, progress, code):
    head = b[:4096]
    if head.lstrip()[:5] == b"{\\rtf":
        return rtf(b, text, progress)
    flat = head.replace(b"\0", b"").lower()
    if b"<fictionbook" in flat:
        s = marked_up(b)
        m = re.search(r"""(?s)<coverpage>.{,500}?href\s*=\s*["']#([^"']+)""", s[:100000])
        m = m and re.search(rf"""<binary\b[^>]*\bid\s*=\s*["']{re.escape(m[1])}["'][^>]*>([^<]*)""", s)
        text.picture = lambda: base64.b64decode(m[1] + "==") if m else b""
        return Fb2(text).read(s)
    if end in (".html", ".htm", ".xhtml", ".xht", ".mhtml") or b"<html" in flat or b"<!doctype html" in flat:
        s = decoded(b, code) if code else marked_up(b)
        Head(text).read(s[:200000])
        Html(text).read(s)
        first = next((b.text for b in text.blocks if b.kind == "h" and b.level == 1), "")
        if letters(first) and letters(first) in letters(text.title):  # that has the name of the site as well
            text.title = first.replace(BR, " ")
        return None
    if end in (".md", ".markdown", ".mkd", ".mdown"):
        return markdown(decoded(b, code), text)
    return text_file(b, text, code)


def file_name(title, author, taken):
    """A name that every card takes, and that no other file has: `taken` tells"""
    if len(title) > 60:
        title = title.split(":")[0]
    s = f"{title} - {author}" if author else title
    s = re.sub(r"\s*[:|]\s+", " - ", s)
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]+', lambda m: {'"': "'", "/": "-", "\\": "-", ":": "-", "|": "-"}.get(m[0][0], ""), s)
    s = SPACES.sub(" ", s).strip(" .")
    if len(s) > 100 or len(s.encode()) > 200:
        s = s.encode()[:200].decode("utf-8", "ignore")[:100].rpartition(" ")[0] or s[:60]
    s = s.strip(" .,;-") or "Book"
    if re.fullmatch(r"(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?", s, re.I):
        s += " book"
    for n in range(1, 1000):
        name = f"{s}{f' {n}' if n > 1 else ''}.txt"
        if not taken(name):
            return name
    raise Problem("There are too many files of this name.")


DAMAGED = (zipfile.BadZipFile, zlib.error, EOFError)  # the archive itself tells it
STRANGE = (NotImplementedError, RuntimeError, ValueError, KeyError, IndexError, ArithmeticError)  # bad contents, or a mistake in here: nobody knows


def with_cover(text, to):
    """Puts the cover beside the finished text (cover.py). A book that has none, or one that nobody can read, is as good without it"""
    beside = to.with_suffix(cover.ENDING)
    try:
        px = cover.pixels(text.picture())
        if not text.sheet or sum(min(p) > 235 for p in px) < len(px) * .85:
            beside.write_bytes(cover.beside(cover.blocks(px)))
    except (Problem, OSError, subprocess.SubprocessError, *DAMAGED, *STRANGE) as e:
        if isinstance(e, OSError) and e.errno == errno.ENOSPC:
            beside.unlink(missing_ok=True)


def convert(path, out_dir=None, progress=None, code=None):
    """Writes the book at `path` as a text into the folder `out_dir`, and returns the new file. progress: called with what is
    being done and how much of it is (0 to 1). Raises Problem with a sentence for the reader."""
    path = Path(path)
    if not path.is_file():
        raise Problem("This is a folder, not a book." if path.is_dir() else "There is no such file.")
    out = Path(out_dir) if out_dir else path.parent
    tell = lambda f: progress(path.name, min(max(f, 0), 1)) if progress else None
    text = Text()
    tell(0)
    try:
        read(path, text, lambda f: tell(f * .9), code)
        text.end()
        title, author, s = assembled(text, path.name[:-len(path.suffix) or None])
    except DAMAGED as e:
        raise Problem("This file is damaged.") from e
    except STRANGE as e:
        raise Problem("This file can't be read. If another program can open it, the fault is in Nocturne.") from e
    b = s.encode("utf-8", "ignore")
    out.mkdir(parents=True, exist_ok=True)

    def taken(name):
        f = out / name
        return f.exists() and (f.samefile(path) or f.stat().st_size != len(b) or f.read_bytes() != b)

    to = out / file_name(title, author, taken)
    if not to.exists():
        f = tempfile.NamedTemporaryFile(dir=out, prefix="book-", suffix=".tmp", delete=False)  # nobody finds half a book
        try:
            with f:
                f.write(b)
            os.chmod(f.name, 0o644)
            os.replace(f.name, to)
        except BaseException as e:
            os.unlink(f.name)
            if isinstance(e, OSError) and e.errno == errno.ENOSPC:
                raise Problem("There is no room for it. Delete something there first.") from e
            raise
    with_cover(text, to)
    tell(1)
    return to


def main():
    p = argparse.ArgumentParser(usage="book.py FILE... [-o FOLDER] [-e ENCODING]", description=__doc__.split("\n\n", 2)[0], epilog=__doc__.split("\n\n", 2)[2], formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", nargs="+", metavar="FILE")
    p.add_argument("-o", dest="out", metavar="FOLDER")
    p.add_argument("-e", dest="code", metavar="ENCODING")
    a = p.parse_args()
    if a.code:
        try:
            "".encode(a.code)
        except LookupError:
            sys.exit(f"Problem: No such encoding: {a.code}")

    def progress(what, f):
        if sys.stdout.isatty() and progress.shown != (what, int(f * 100)):
            progress.shown = what, int(f * 100)
            print(f"\r{what} {int(f * 100)}%", end="", flush=True)

    progress.shown, bad = None, 0
    clear = "\r\x1b[K" if sys.stdout.isatty() else ""
    for f in a.files:
        try:
            print(f"{clear}{convert(f, a.out, progress, a.code)}")
        except (Problem, OSError, KeyboardInterrupt) as e:
            bad += 1
            print(f"{clear}{f}: {reason(e)}", file=sys.stderr)
            if isinstance(e, KeyboardInterrupt):
                break
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
