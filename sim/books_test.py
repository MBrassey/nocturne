#!/usr/bin/env python3
"""Books: os/src/books.c with the real fonts (pages.c) against pages made slowly from the same rules (reader.py), for many texts in all
encodings and sizes, and is there no page with next to nothing on it? huge, damaged and hostile files; the places it remembers and the loss of power; then in the whole system.
books_test.py [seed [texts]]
ONLY=whole books_test.py [seed | FILE...]    long books, or these, from the first page to the last and back, in all sizes: some minutes. PAGES=program: another build of
                                             pages.c, as without -fsanitize it is three times as fast"""
import io, os, random, re, struct, subprocess, sys, tempfile, textwrap, unicodedata, zipfile
from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise, takewhile
from pathlib import Path
from typing import NamedTuple
import reader
import tape_test
from rows import APP, ENTRY, ROW

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import cover, image, kept
JOBS = min(int(os.environ.get("JOBS", 4)), 8)
given = [Path(x).resolve() for x in sys.argv[1:] if not x.isdigit()]
seed, texts = int(sys.argv[1]) if len(sys.argv) > 1 and not given else int(os.environ.get("SEED", 1)), int(sys.argv[2]) if len(sys.argv) > 2 and not given else 60
subprocess.run(["make", "-s", "-C", HERE, "pages", "sim"], check=True)
ENV = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0"}
failed = 0


def report(name, bad):
    global failed
    failed += bool(bad)
    print(("FAIL " if bad else "ok   ") + name + (f": {bad}" if bad else ""), flush=True)


def pages(*args):
    r = subprocess.run([os.environ.get("PAGES", HERE / "pages"), *map(str, args)], env=ENV, capture_output=True)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


# ---------- texts ----------

WORDS = {
    "en": "the a of and to in was he she it his her with as had not at on for that But “Well,” said Alice; perhaps something considering afterwards "
          "daisy-chain waistcoat-pocket rabbit-hole nevertheless incomprehensibilities I’m don’t (as well) end. why? no! Mr. 1865 1,000 and/or — – … so—then",
    "de": "der die das und ich nicht ein große Straße Vögel für über schließlich Donaudampfschifffahrtsgesellschaft Rechtsschutzversicherungsgesellschaften "
          "„Ja“, »nein« sagte Müller ging Schloß. Ende! warum? Kopf-an-Kopf-Rennen",
    "fr": "le la les un et à où été garçon naïf cœur « Bonjour » dit-il ! Pourquoi ? oui ; non : c’est l’œuvre aujourd’hui peut-être",
    "pl": "się że jest nie być może Łódź źdźbło żółć ćma ęą Rozdział pierwszy „tak”",
    "ru": "и в не он на я что тот быть с весь это как она по но они к у ты из мы за вы так же от сказать — «да»",
    "uk": "і в не на я що з він це як до але ти вони ми її його є за від ґанок їжак зв’язок об'єкт Їй Єва Ґудзик Україна — «так» № ў ђак љубав њега ћерка џеп ѓ ќ ѕ ј",
    "zh": "我 是 中国人。 这是一个很长的句子, 没有空格; 「真的吗?」 他说。 (也许) 《书》 【一】 〔二〕 『三』 〈四〉 、五 〖六〗 ー七 :八 !",
    "ko": "나는 학생입니다. 그녀는 책을 읽었다; 아주긴단어가여기에있습니다그렇지요 “네” 하고 말했다. e\u1112\u1161\u11ab",
    "el": "και το να του η ο Κεφάλαιο ΚΕΦΑΛΑΙΟ αὐτοῦ ἐν ἀρχῇ ἦν ὁ λόγος, «ναι» είπε; Υπερκαταναλωτισμός",
    "he": "של את על לא הוא היא זה שָׁלוֹם עולם, (ספר) Google 2024 אמר: «כן» בית־ספר ארוךמאודמאודמאודבליהפסקהבכלל — סוף.",
    "ar": "في من على إلى الكتاب هذا مَرْحَبًا العالم، (نعم) Google ٢٠٢٤ 12 لا الله، لأن می\u200cخواهم کتاب؟ «نعم» — والاستقلاليةوالاستقلاليةوالاستقلالية",
    "th": "สวัสดีครับ นี่คือหนังสือที่ดีมากและยาวมากๆ เขาไปโรงเรียน ภาษาไทยไม่มีช่องว่างระหว่างคำ แต่มีวรรค ฯลฯ น้ำ เก่า",
    "hi": "यह एक किताब है। नमस्ते, दुनिया! कृपया पढ़िए क्योंकि",
    "mac": unicodedata.normalize("NFD", "Čeština říká žluťoučký kůň; Việt Nam những người đẹp Ångström naïveté Übermütigkeitsäußerung"),
    "odd": "ﬁn ﬂat aﬀair Ǆ ș ț Ẁ ẽ ữ ơ ₤ ™ № • ★ → ≤ ≠ ½ ¼ ° § ¿que? ¡si! _so_ snake_case __init__ _a_—b http://example.com/a/very/long/address/without-any-space?q=1&r=22222222222 "
           "😀 a\u0301e\u0301 Z\u0301\u0302\u0303\u0304\u0305\u0306\u0307\u0308\u0309\u030a\u030b soft\xadhy\xadphen\xadated zero\u200bwidth no\xa0break -- --- ---- a--b ...",
}
CODES = {"utf-8": 0, "cp1252": 1, "cp1251": 2, "utf-16-le": 3, "utf-16-be": 4}


def sentence(r, words, n):
    return " ".join(r.choice(words) for _ in range(n))


def edges(r, words, width, kind):
    """What lies just at a limit of the rules"""
    long = lambda n: (sentence(r, words, n) + " " + "x" * n)[:n].rstrip() or "x"
    line = lambda n: textwrap.wrap(sentence(r, words, 60) + " and so on" * 9, n, break_long_words=False, break_on_hyphens=False)[0]
    return r.choice([
        lambda: ["# " + "x" * 10 + " " + "y" * (r.randint(97, 101) - 11)],
        lambda: ["", "", "", "Chapter 7", line(r.randint(58, 68)), "", "", "", "XII", "", line(r.randint(60, 66)), ""],
        lambda: ["", ""] + [line(r.randint(18, width + 2)) for _ in range(30)] + [""],  # verses
        lambda: [""] + [x for _ in range(8) for x in textwrap.wrap(sentence(r, words, 60), width, initial_indent=" " * r.randint(1, 5), break_long_words=False)] + [""],
        lambda: [""] + [" " * r.randint(0, 3) + line(width - 6) for _ in range(20)] + [""],
        lambda: ["a\u2028b", "\u2028a", "\u2028\u2028\u2028 b\u2028", "ab\u2028 "],
        lambda: ["", "", "", "Глава i", "", "", "", "Глава вторая", "", "", "Teil eins", "", "", "Part One", "", "", ""],
        lambda: ["Z" + "\u0301" * r.randint(20, 70) + " a" * r.randint(1, 40) + "\u0302" * 30],
        lambda: ["第" + r.choice(["一", "二十", "123", "一百二十三万四"]) + r.choice("章回节卷天") + r.choice(["", " 中国", "，中国", "。", "（上）", " 你是谁？", "(2)", "　" + "国" * r.randint(50, 64)]) for _ in range(3)] + ["中国。" * 40],
        lambda: ["ÉPILOGUE", "", "", "Část první", "", "", "", "ΚΕΦΑΛΑΙΟ", "", "", "", "Przedmowa", "", "", "", "Żółć", ""],
        lambda: ["a" + "\u200c\u200d\u200e" * r.randint(1, 60) + "\u0301 \u0301 b", "\u0301", " \u0301 "],
        lambda: ["😀" * r.randint(1, 60), "é" * 90, long(70)],
        lambda: [sentence(r, words, 12000 if r.random() < .3 else 900)],
        lambda: [("a" * 30 + r.choice(["", " ", "-"])) * 3000 if r.random() < .3 else "b" * 700],
        lambda: ["-" * r.randint(995, 1005), "", "." * r.randint(62, 66)],
    ])()


def text(r):
    """A text of some kind; also how it is to be understood: (text, language, wrapped at, are its headings marked?, is that all true?)"""
    lang = r.choice(list(WORDS))
    words = WORDS[lang].split(" ")
    kind = r.choice(["marked", "wrapped", "plain", "spaced", "mess"])
    out, pure = [], True
    width = r.choice([60, 65, 70, 72, 75, 78] if lang != "zh" else [32, 36, 40])
    if kind == "marked":
        out.append("# " + sentence(r, words, r.randint(1, 6)).strip(" -–—"))
        out.append("Somebody")
    for c in range(r.randint(1, 12)):
        name = sentence(r, words, r.choice([1, 2, 3, 4, 5, 9, 15]) if kind == "marked" else r.randint(1, 5))
        if kind == "marked":
            out += ["#" * r.choice([1, 1, 1, 2, 2, 3]) + " " + name.replace("\u200b", "")]
        elif kind in ("wrapped", "spaced"):
            out += [""] * r.randint(1, 4) + [r.choice([f"CHAPTER {c}.", f"Chapter {c}", "IV.", str(c), "THE END", "Kapitel " + str(c), "Глава " + str(c), "Part of it"])]
            out += r.choice([[], [""]]) + r.choice([[], [name], [name + "."]]) + [""] * r.randint(1, 3)
        for _ in range(r.randint(1, 14)):
            p = sentence(r, words, r.choice([1, 3, 8, 30, 80, 200]))
            if kind == "wrapped" and lang == "zh" and r.random() < .9:  # without spaces, and often without empty lines
                p = "　　" + p.replace(" ", "")
                out += [p[i:i + width] for i in range(0, len(p), width)] + r.choice([[], [], [""]])
            elif kind == "wrapped":
                out += textwrap.wrap(p, width, break_long_words=False, break_on_hyphens=r.random() < .5, initial_indent=r.choice(["", "", "", "  "])) or ["x"]
                out.append("")
            else:
                out += [p] + ([""] if kind == "spaced" else [])
            if r.random() < .05:
                out += r.choice([["", "* * *", ""], ["***"], ["-" * r.choice([3, 70, 200])], ["", "", ""], ["one\u2028two\u2028three"], ["    " + p[:20], "      " + p[:9]], ["- item", "- item 2", "* more"], ["• item", "• " + p, "  • more"], ["\f"], ["\t" + p]])
            if r.random() < .06:
                out += edges(r, words, width, kind)
                pure = False  # it may be of more than one kind now
            if kind == "mess":
                out += [""] * r.choice([0, 0, 0, 1, 1, 2, 5]) + ([r.choice(["# no", "#", "##", "a" * 300, "x y " * 200, " ", "_", "-", "–", "\xad", "\u200b\u200b", "word" * 50, "«", "« a", "I"])] if r.random() < .3 else [])
    s = "\n".join(out)
    return s, lang, width if kind == "wrapped" else 0, kind == "marked", pure



def tongues(d, r):
    """A text of each language, in all ways of writing it, for the fuzzer"""
    texts = {}
    while len(texts) < len(WORDS):
        s, lang, *_ = text(r)
        if 5000 < len(s) < 200000:
            texts.setdefault(lang, s)
    for lang, s in texts.items():
        code = {"ru": "cp1251", "fr": "cp1252", "zh": "utf-16-le", "odd": "utf-16-be"}.get(lang, "utf-8")
        (d / f"{lang}.book").write_bytes((("\ufeff" if lang in ("zh", "odd", "th") else "") + s).encode(code, "replace"))
    return [d / f"{lang}.book" for lang in texts]


class Letter(NamedTuple):
    wide: tuple    # in each of the three fonts of a size
    high: bool     # a capital, or no letter at all
    plain: str     # without accents
    beside: int    # where the text begins beside it, if it is a large first letter; 0 = it never is
    written: str   # what stands for it on a page


class Letters(dict):
    """Those of one size. How high the fonts are, and from line to line"""
    height = line = ()


def letters(d, more=""):
    """What is written for every character, and how wide it is, in each size: asked of the real fonts"""
    chars = sorted({ord(reader.plain(c)) for c in "".join(chr(i) for i in range(32, 0x600)) + "".join(WORDS.values()) + "".join(chr(i) for i in range(0x1e00, 0x2700)) + "".join(sum(reader.LOOKS.values(), [])) + Path(__file__).read_text() + more} - {ord(reader.END), ord(reader.GONE)})
    f = d / f"letters{len(more)}"
    f.write_text("\n".join(map(str, chars)))
    sizes = []
    for size in range(6):
        status, out, err = pages("letters", size, f)
        assert not status, err
        first, *lines = out.split("\n")
        g, n = Letters(), [int(x) for x in first.split()]
        g.height, g.line = n[::2], n[1::2]
        for w in (line.split(" ", 7) for line in lines if line):  # Russian letters are known by the last byte
            c = chr(int(w[0]))
            g[c] = Letter(tuple(map(int, w[1:4])), w[4] != "0", chr(int(w[5]) + (0x400 if "\u0400" <= c < "\u0500" else 0)), int(w[6]), w[7])
        sizes.append(g)
    return sizes


def parse(out):
    """What pages.c shows: ({text line}, [(from, to, [(kind, indented, y, to the left, text)])], [(chapter, level)])"""
    head, found, chapters = None, [], []
    for line in out.split("\n"):
        w = line.split(" ")
        if w[0] == "text":
            head = list(map(int, w[1:]))
        elif w[0] == "page":
            found.append((int(w[1]), int(w[2]), []))
        elif w[0] == "chapter":
            chapters.append((int(w[1]), int(w[2])))
        elif found and w[0].isdigit():
            found[-1][2].append((*map(int, w[:4]), " ".join(w[4:])))
    return head, found, chapters


def nearly_empty(found, line):
    """Pages with three lines or less on them; the first one may be a title. The last one, too, if it is all there is of a chapter, or if
    the page before has nothing to give: that keeps two lines of text below its last heading, and gives no more lines than make a page nearly empty. And one behind a heading that is a single
    word of more than a page, or that fills its page to the last line and has only a word below it. Elsewhere the next heading follows on the
    same page then, but not if it is a chapter, or has no room there, nor where a segment ends; and that ends there only if it finds no paragraph of
    250 letters in 4 KB"""
    bad, headings = [], (reader.CHAPTER, reader.SECTION, reader.NUMBER)
    step = lambda kind: line[reader.HEAD if kind in (reader.CHAPTER, reader.SECTION) else reader.BODY]  # so high is a line of it
    most = ((reader.BOTTOM - reader.NEARLY_EMPTY) // line[reader.BODY] - 1) * line[reader.BODY]  # so much of a page is given to the last one
    for i, (_, _, rows) in enumerate(found):
        if i and (not rows or rows[-1][2] + step(rows[-1][0]) <= reader.NEARLY_EMPTY):
            alone = rows and rows[0][0] in headings
            headed = any(row[0] for row in found[i - 1][2][-3:])
            given = found[i - 1][2] and reader.BOTTOM - found[i - 1][2][-1][2] - step(found[i - 1][2][-1][0]) >= most
            endless = found[i - 1][2] and found[i - 1][2][-1][0] == reader.CHAPTER and found[i - 1][2][-1][4].endswith("-")
            filled = found[i - 1][2] and found[i - 1][2][-1][2] > reader.BOTTOM - 2 * line[reader.HEAD] and all(row[0] in headings for row in found[i - 1][2])
            after = list(takewhile(lambda row: row[0] in headings or reader.PART <= row[0] < reader.RULE, found[i + 1][2])) if i < len(found) - 1 else []
            high = after[-1][2] + step(after[-1][0]) + (45 if after[-1][0] != reader.NUMBER else 0) - after[0][2] if after else 0  # the heading on the next page, and two lines below it
            tall = rows and rows[-1][2] + step(rows[-1][0]) + 8 + high > reader.BOTTOM
            if not endless and not filled and not tall and not (after and after[0][0] in (reader.CHAPTER, reader.NUMBER)) and (i < len(found) - 1 or not (alone or headed or given)):
                bad.append(i)
    return bad


def front(r, marks):
    """What may stand before the first chapter: a title, an author, some lines"""
    line = lambda n: " ".join(r.choices(["The", "Sea", "Road", "a", "story", "of", "Whales", "Somebody", "Müller", "1904"], k=n))
    out = [f"# {line(r.randint(1, 9))}"] + [f"#### {line(r.randint(1, 6))}"] * (r.random() < .7) if marks else [line(r.randint(1, 9))]
    out += [line(r.choice([1, 2, 5, 12])) for _ in range(r.choice([0, 0, 1, 2, 3, 5]))] + ["* * *"] * (r.random() < .1)
    return out + r.choice([["# Chapter 1"], ["## 1"], []] if marks else [["", "", "", "CHAPTER 1", ""], ["", "", "Kapitel 1", ""], [""]])


def by_hand(s, width, lang):
    """How many of the lines, of 1, end only because the next word had no room any more. One that is further in than the one before begins a paragraph.
    The Chinese break between any two letters: a text of theirs that has spaces and ends its lines there is not one of those"""
    pairs = [(a, b.split()[0]) for a, b in pairwise(s.split("\n")) if a.strip() and b.strip() and len(b) - len(b.lstrip()) <= len(a) - len(a.lstrip())]
    return sum(len(a) <= width < len(a) + 1 + (1 if lang == "zh" else len(b)) for a, b in pairs) / max(1, len(pairs))


titled = []  # texts that begin with a title page


def compare(job):
    d, n, g = job
    r = random.Random(seed * 100000 + n)
    s, lang, width, marks, pure = text(r)
    if n % 12 == 0:  # more than one segment
        s = "\n".join([s] * (1 + 50000 // (len(s) + 1)))
    elif n >= texts:  # a few pages, which end anywhere
        lines = s.split("\n")
        at = r.randrange(len(lines))
        s, pure = "\n".join((front(r, marks) if r.random() < .5 else ["# A chapter"] * marks) + lines[at:at + r.randint(2, 25)] + ["", "", "", "THE END"] * (r.random() < .1)), False
        s = s if s.strip() else "nothing"
    codes = [c for c in CODES if c in ("utf-8", "utf-16-le", "utf-16-be") or c == "cp1252" and lang in ("en", "de", "fr") or c == "cp1251" and lang in ("ru", "uk")]
    code, end, size = r.choice(codes), r.choice(["\n", "\r\n", "\n", "\r"]), r.randrange(6)  # from number 3 on they are in the letters of the player
    data = s.replace("\n", end).encode(code, "ignore")
    bom = code.startswith("utf") and (r.random() < .5 or n >= texts)
    if bom:
        data = "\ufeff".encode(code) + data
    f = d / f"{n}.txt"
    f.write_bytes(data)
    what = f"text {n} ({lang}, {code}, {len(data)} bytes, size {size})"
    status, out, err = pages("show", size, f)
    if status:
        return f"{what}: {out[-400:]} {err[:600]}"
    head, found, chapters = parse(out)
    if head is None:
        if code.startswith("utf-16") and not bom and (s.count(" ") + s.count("\n")) * 100 < len(s):
            return None  # hardly anything but one endless word: only spaces and ends of lines tell such a file from one that is no text
        return f"{what}: refused"
    if head[0] != CODES[code] and (bom or pure and not data.isascii() and len(data) > 3000):
        return f"{what}: taken for {list(CODES)[head[0]]}"
    if marks and not head[3]:
        return f"{what}: headings not seen"
    # else it has only short lines. Thai has spaces only between its sentences: broken there, the lines are of any length and stay paragraphs
    if pure and width and lang != "th" and len(s) > 6000 and by_hand(s, width, lang) > .7 and not width - 8 <= head[1] <= width + 3:
        return f"{what}: its lines are {width} long, not {head[1]}"
    if pure and not width and head[1] and len(s) > 6000:
        return f"{what}: its lines are no longer paragraphs ({head[1]})"
    code = list(CODES)[head[0]]
    book = reader.Book(data, code, head[4], head[5], head[1], head[2], head[3], g[size])
    want = book.pages()
    for i, (a, b) in enumerate(zip(want, found)):
        if a[0] != b[0] or a[1] != b[1] or a[2] != b[2]:
            return f"{what}, page {i}:\n  should be {a}\n  is        {b}"
    if len(want) != len(found):
        return f"{what}: {len(found)} pages, not {len(want)}"
    if len(book.chapters) <= 512 and book.chapters != chapters:
        return f"{what}: chapters {chapters}, not {book.chapters}"
    if any(row[0] == reader.QUIET for row in found[0][2]):
        titled.append(n)
    if thin := nearly_empty(found, g[size].line):
        return f"{what}: nearly empty is page {thin[0]} of {len(found)}: {found[thin[0]]}, after {found[thin[0] - 1]}"
    return None


def whole(f, code, g, status, out):
    """Is everything in the text also on the pages, and nothing twice?"""
    kept = lambda t: "".join(c for c in t if c.isalnum())
    begin, end = parse(out)[0][4:6]
    want = kept("".join(g[0][c].written for _, c in reader.decode(f.read_bytes(), code, begin, end) if c not in (reader.END, reader.GONE, "\u2028", "\xad", "\u200b")))
    got = kept("".join(r[4] for p in parse(out)[1] for r in p[2] if r[0] != reader.RULE))
    if status or want != got:
        n = next((i for i, (a, b) in enumerate(zip(want, got)) if a != b), min(len(want), len(got)))
        return f"{f.name}: of {len(want)} letters {len(got)} are there; from {n} on: {want[n:n + 40]!r}, not {got[n:n + 40]!r} {out[-200:] if status else ''}"


def verses(d):
    """A poem, or who says what in a play: a few words in each line and an empty one after it, and no longer paragraph for many pages. A word
    is divided only where its line would be nearly empty else, and then it has a hyphen"""
    r, f, bad = random.Random(seed), d / "verses.txt", []
    known = {"utf-8": "the sea was calm and a light wind came from the west", "cp1251": "белеет парус одинокий в тумане моря голубом",
             "utf-16-le": "der Mond ist auf die Sterne stehen am Himmel hell und klar"}
    for code, words in known.items():
        unit, text = len("a".encode(code)), "\n\n".join(" ".join(r.choices(words.split(), k=r.randint(1, 5))) for _ in range(4000))
        f.write_bytes(text.encode(code))
        for size in range(3):
            ends = [(to // unit, rows[-1][4]) for _, to, rows in parse(pages("show", size, f)[1])[1][:-1]]
            torn = [text[i - 9:i] + "|" + text[i:i + 9] for i, last in ends if text[i - 1].isalnum() and text[i].isalnum() and last[-1:] != "-"]
            if torn or len(ends) < 200:
                bad.append(f"{code}, size {size}, {len(ends) + 1} pages: {torn}")
    return "; ".join(bad)


def each_a_line(d):
    """Verses are about as long as each other, as if somebody had broken them at some width. In a book that tools/book.py or the player has made they stay lines, and
    no chapter is lost. In a text of somebody else's, with an empty line below its title, they do so if nearly all of them begin with a capital letter. Of lines that
    somebody has broken less than half begin like that, also in German, or all letters are capitals"""
    r, f, bad = random.Random(seed), d / "lines.txt", []
    lines = textwrap.wrap(sentence(r, [w for w in WORDS["en"].split(" ") if w.isalpha()], 3000), 60)

    def chapter(i, stanza, how):
        return f"# {i + 1}\n" + "".join(how(k, x) + "\n" * (1 + (k % stanza == stanza - 1)) for k, x in enumerate(lines[i * 20:i * 20 + 20]))
    made, other = "# A book\n#### Somebody\n", "# A book\n\n"
    for what, title, stanza, how, joined in [
            ("without a gap", made, 99, lambda k, x: x, False),
            ("with stanzas", made, 4, lambda k, x: x, False),
            ("without an author", "# A book\n", 4, lambda k, x: x, False),
            ("of somebody else's", other, 20, lambda k, x: x, True),
            ("German", other, 20, lambda k, x: x.capitalize() if k % 2 else x, True),
            ("in capitals", other, 20, lambda k, x: x.upper(), True),
            ("a poem of somebody else's", other, 4, lambda k, x: x.capitalize() if k % 10 else x, False),
            ("a poem in which people talk", other, 4, lambda k, x: "“" * (k % 3 == 0) + x.capitalize(), False)]:
        f.write_text(title + "".join(chapter(i, stanza, how) for i in range(9)))
        head, _, chapters = parse(pages("show", 0, f)[1])
        if bool(head[1]) != joined or (not joined and len(chapters) != 10):
            bad.append(f"{what}: taken for broken at {head[1]}, {len(chapters)} chapters")
    return "; ".join(bad)


def spaced(d):
    """Words set with spaces between their letters, as on old title pages: their lines are as full as others"""
    f, bad = d / "spaced.txt", []
    f.write_text(" ".join("THESEAROAD" * 400))
    for size in range(3):
        n = len(parse(pages("show", size, f)[1])[1])
        if not 20 < n < 4000 // 45:
            bad.append(f"size {size}: 4000 letters on {n} pages")
    return "; ".join(bad)


def open_ends(d):
    """Paragraphs that end with a word of one letter and a space: that space is no part of their last line, which would be too wide with it (pages.c looks at each line)"""
    f, r, few = d / "ends.txt", random.Random(seed), [w for w in WORDS["en"].split(" ") if w.isalpha() and len(w) < 13]
    f.write_text("".join(sentence(r, few, r.randint(3, 6)).rstrip(".") + f" {r.choice('aIyeo')} \n" for _ in range(3000)))
    return "; ".join(out[-200:] for size in range(3) for status, out, _ in [pages("show", size, f)] if status)


def ends_of_lines(d):
    """What closes a word stays on its line, also behind a dash or three points, and beside letters that have no space between them; what opens one stays
    with what follows. Small words with a hyphen and years are not divided, and no word is before an "ed" or "es" at its end"""
    divided = "remembered exclaimed interrupted adventures circumstances unharnessed discouraged verschiedenes".split()
    whole = ["e-mail", "1914/18", "(1914–1918)", "“—and then", "I—I"] + [f"mad{dash}{sign}" for dash in "—…–" for sign in ("”", '"', "’”", "?”", ")", "\xa0»")]
    dense = ("나", "학생입니다. (책), “네?” 하고!"), ("国", "，“你好。”他说（好）！‘好？’"), ("の", "、「はい。」と（彼）は"), ("ก", "ไป (ข้อ)ก! “ครับ”นะ")
    lines = [f"{'i' * n} {w} and so on" for n in range(1, 30) for w in divided + whole] + [sign * n + rest for n in range(1, 30) for sign, rest in dense]
    f = d / "ends.txt"
    f.write_text("# Ends\n" + "\n".join(lines) + "\n")
    first, last, parted = set('”’"?)»\xa0.,!。、，！？）」'), set("(“‘（「"), re.compile("\\be-$|14.$|“—$|\\bI—$|[^aeiouy]-\n[^aeiouy]e[ds]\\b")
    bad, n = [], 0
    for size in range(6):
        rows = [t for _, _, page in parse(pages("show", size, f)[1])[1] for *_, t in page]
        bad += [f"{a} / {b}" for a, b in zip(rows, rows[1:]) if b[:1] in first or a[-1:] in last or parted.search(a) or parted.search(f"{a}\n{b}")]
        n += sum(a.endswith("-") for a in rows)
    return "; ".join(bad[:5]) or ("" if n > 100 else f"only {n} words are divided")


def odd_files(d, g):
    """Files that are no usual texts: what becomes of them"""
    r = random.Random(seed)
    en = " ".join(r.choice(WORDS["en"].split()) for _ in range(9000))
    ru = " ".join(r.choice("привет мир это очень хорошая книга о том как жить".split()) for _ in range(300))
    noise = r.randbytes(60000)
    halves = lambda t: ("\ufeff" + t).encode("utf-16-le")[:-1]
    high = b" ".join(bytes([i]) for i in range(0x80, 0x100))
    files = {  # name: contents, code (None: it is no text)
        "nothing": (b"", 0), "one": (b"a", 0), "end": (b"\n", 0), "ends": (b"\r\n" * 5000, 0), "spaces": (b" " * 70000, 0), "mark": (b"\xef\xbb\xbf", 0),
        "mark16": (b"\xff\xfe", 3), "mark16b": (b"\xfe\xff", 4), "half16": (b"\xff\xfea\0b\0c", 3), "odd16": (halves(en), 3),
        "bare16": (en.encode("utf-16-le"), 3), "bare16b": (en.encode("utf-16-be"), 4), "old ends": ("\r".join(en.split()).encode("utf-16-le"), 3),
        "old ends, b": ("\r".join(en.split()).encode("utf-16-be"), 4), "ascii": (en.encode("ascii", "ignore"), 0), "utf8": (en.encode(), 0),
        "west": ("Größe – „schön“ und Übermut … ".encode("cp1252") * 40, 1), "west short": ("Käse".encode("cp1252"), 1), "russian": (ru.encode("cp1251"), 2), "russian short": ("Привет".encode("cp1251"), 2),
        "west, all letters": ("Größe und Übermut ".encode("cp1252") * 200 + high, 1), "russian, all letters": (ru.encode("cp1251") + b" " + high, 2),
        "utf8 cut": (("жук " * 9000).encode()[1:-2], 0), "one bad letter": (("Straße " * 3000).encode() + b"\xe4 " + ("Straße " * 3000).encode(), 0),
        "zeros": (bytes(5000), None), "noise": (noise, None), "picture": (b"\x89PNG\r\n\x1a\n" + noise, None), "archive": (b"PK\x03\x04" + bytes(20) + noise, None), "program": (b"\x7fELF" + bytes(600) + noise, None),
    }
    bad = []
    for name, (data, code) in files.items():
        f = d / f"{name}.txt"
        f.write_bytes(data)
        status, out, err = pages("show", 0, f)
        head = parse(out)[0]
        if status:
            bad.append(f"{name}: {out[-200:]} {err[:300]}")
        elif (head and head[0]) != code:
            bad.append(f"{name}: taken for {head and head[0]}, not {code}")
        elif code is not None and (w := whole(f, list(CODES)[code], g, status, out)):
            bad.append(w)
    return "; ".join(bad)


def nothing_lost(job):
    """In texts of every language each letter is on exactly one page"""
    d, n, g = job
    r = random.Random(seed * 7 + n)
    lang = list(WORDS)[n % len(WORDS)]
    s = "\n\n".join(textwrap.fill(p, 70, break_on_hyphens=False) if n % 2 else p for p in (sentence(r, [w for w in WORDS[lang].split(" ") if "_" not in w], r.randint(1, 200)) for _ in range(90)))
    code = r.choice(["utf-8", "utf-16-le", "utf-16-be"])
    f = d / f"all{n}.txt"
    f.write_bytes(("\ufeff" + s).encode(code))
    status, out, _ = pages("show", n % 3, f)
    return whole(f, code, g, status, out)


HEADINGS = {  # as they stand in a book (its # and ### are left out in a text without marks): how the list of chapters shows them
    "# CHAPTER I.\n### Down the Rabbit-Hole": "1 Down the Rabbit-Hole", "# CHAPTER II": "CHAPTER II", "# Chapter 3: The Boy": "3 The Boy", "# CHAPTER XLIX. The Storm": "49 The Storm",
    "# Chapter 50 – Flood": "50 Flood", "# Kapitel 7\n### Das Ende": "7 Das Ende", "# Глава VIII\n### Буря": "8 Буря",
    "# Глава девятая\n### Буря": "Буря · Глава девятая", "# CHAPTER TEN\n### The Boy": "The Boy · CHAPTER TEN", "# Capitolo XI.\n### «La casa»": "11 «La casa»", "# Chapter 12A": "Chapter 12A",
}
MARKED = {  # only # tells that these are headings
    "# 6. Kapitel\n### Der Anfang": "6 Der Anfang", "# XIII.\n### The Sea": "13 The Sea", "# 1984\n### Winston": "1984 Winston", "# I. A SCANDAL": "I. A SCANDAL", "# PART ONE—The Old Buccaneer": "PART ONE—The Old Buccaneer", "## CHAPTER XIV\n### A Talk": "14 A Talk",
    "# MILD\n### Weather": "Weather · MILD", "# Chapter Mild weather": "Chapter Mild weather", "# Chapter 123456789\n### Many": "Many · Chapter 123456789", "# 第1章 开始": "第1章 开始", "# Chapter": "Chapter",
}


def headings(d):
    """All of a heading is on one page, its number above it and two lines of text below it. Only one that is longer than a page goes on, and as a heading"""
    r, f, divided = random.Random(seed), d / "headings.txt", 0
    words = [w for w in WORDS["en"].split(" ") if w.isalpha()]
    name = lambda: " ".join(r.choices(words, k=r.choice([1, 3, 5, 9, 15, 30])))[:98].strip()
    kinds = lambda: r.choice([f"# CHAPTER {r.randint(1, 50)}\n### {name()}", f"# {name()}", f"## {name()}", f"#### {name()}"])
    s = "# A book\n#### Somebody\n" + "".join(f"{kinds()}\n" + "".join(" ".join(r.choices(words, k=r.randint(3, 40))) + "\n" for _ in range(r.randint(1, 4))) for _ in range(400))
    f.write_text(s)
    for size in range(3):
        status, out, _ = pages("show", size, f)
        found = parse(out)[1]
        for i, ((_, to, rows), (_, _, next_)) in enumerate(pairwise(found)):
            inside, text = s[to] != "\n" and s[s.rfind("\n", 0, to) + 1] == "#", any(not row[0] for row in rows)
            divided += inside
            if inside and (text or not next_[0][0]) or rows[-1][0] not in (reader.TEXT, reader.QUIET) and text:
                return f"size {size}, page {i + 1}: {rows}, and then {next_}"
    return "" if not status and divided > 9 else f"{divided} of them are longer than a page; {out[-200:] if status else ''}"


def orders(job):
    """Two headings right after another, in every order of their ranks and with first ones of every length, against the slow reader. The first one may take
    smaller letters, and be longer than a page: then the other one is below what is left of it on the next page"""
    d, size, g = job
    r, f = random.Random(seed * 10 + size), d / f"orders{size}.txt"
    words = [w for w in WORDS["en"].split(" ") if w.isalpha()] + ["incomprehensibilities"]
    name = lambda n: " ".join(r.choices(words, k=n))[:n].strip()
    pairs = [(1, 3, n) for n in range(1, 99)] + [(a, b, n) for a in range(1, 7) for b in range(1, 7) for n in r.sample(range(1, 99), 3)]
    s = "# A book\n#### Somebody\n" + "".join(f"{'#' * a} {name(n)}\n{'#' * b} {name(r.choice([5, 20, 50, 98]))}\n{name(r.randint(5, 300))}\n" for a, b, n in r.sample(pairs, len(pairs)))
    f.write_text(s)
    status, out, err = pages("show", size, f)
    if status:
        return f"size {size}: {out[-300:]} {err[:600]}"
    head, found, _ = parse(out)
    want = reader.Book(s.encode(), list(CODES)[head[0]], head[4], head[5], head[1], head[2], head[3], g[size]).pages()
    for i, (a, b) in enumerate(zip(want, found)):
        if a[:3] != b[:3]:
            return f"size {size}, page {i}:\n  should be {a}\n  is        {b}"
    small = sum([row[0] for row in rows].count(reader.NUMBER) > 5 for _, _, rows in found)
    rest = sum(s[a] != "\n" and s[s.rfind("\n", 0, a) + 1] == "#" and rows[0][0] == reader.NUMBER for a, _, rows in found[1:])
    return "" if len(want) == len(found) and small > 3 and (rest or size != 1) else f"size {size}: {len(found)} pages, not {len(want)}; {small} long ones above a name, {rest} of them from the page before"


def names(d):
    """What the lists of chapters and bookmarks say: a number first, and nothing is cut that tells one chapter from the other"""
    text = "Nothing much happened here. " * 5 + "The end of it."
    plain = lambda s: re.sub("(?m)^#+ ", "", s)
    bad = []
    for what, all_, form in ("marked", {**HEADINGS, **MARKED}, lambda h: f"{h}\n{text}\n* * *\n{text}\n"), ("not marked", HEADINGS, lambda h: f"\n\n\n{plain(h)}\n\n{text}\n\n{text}\n"):
        f = d / "names.txt"
        f.write_text(("# A book\n#### Somebody\n" if what == "marked" else "A book\n\nby Somebody\n") + "".join(map(form, all_)))
        status, out, err = pages("names", f)
        lines = [re.sub("[\u034f\u0591]", "", line) for line in out.split("\n")]
        got, marks = ([line.split(" ", 1)[1] for line in lines if line.startswith(kind + " ")] for kind in ("chapter", "mark"))
        want = ["A book", *all_.values()]
        if status or got != want:
            bad.append(f"{what}: {got} for {want} {err[-300:]}")
        elif [m for m in marks if m in want] != want or not any("Nothing much happened here. Nothing" in m for m in marks) or any(not m or m[0] in "#*" for m in marks):
            bad.append(f"{what}, bookmarks: {marks}")
    return "; ".join(bad)


def large(d):
    """Books of 50 MB, a line of 10 MB, and what nobody writes"""
    r = random.Random(seed)
    paragraph = lambda: sentence(r, WORDS["en"].split(" "), r.randint(3, 150))
    some = [paragraph() for _ in range(2000)]
    part = "\n".join(("" if i % 300 else f"\n\n\nChapter {i // 300}\n\n") + r.choice(some) for i in range(12000)).encode()
    make = {"book": part * (50_000_000 // len(part) + 1), "line": b"abcdefghij" * 1_000_000, "ends": b"\n" * 5_000_000, "marks": b"# a\n" * 500_000, "accents": "e\u0301".encode() + "\u0301".encode() * 3_000_000,
            "wide": "中".encode("utf-16-le") * 4_000_000, "wrapped": b"\n".join(textwrap.fill(p, 72).encode() for p in some) * 8}
    for name, data in make.items():
        (d / f"{name}.big").write_bytes((b"\xff\xfe" if name == "wide" else b"") + data)
    status, out, err = pages("big", *(d / f"{name}.big" for name in make))
    reads = [int(x) for x in re.findall(r"read (\d+) times to open", out)]
    for name in make:
        (d / f"{name}.big").unlink()
    return out[-300:] + err[:500] if status or len(reads) != len(make) else f"{max(reads)} pieces of 4 KB are read before the first page" if max(reads) > 100 else ""


def slow(d, *books):
    """How long it does not answer a button, by the clock of turns.h, also in what nobody writes: a million times the same"""
    n = 1_500_000
    text = ("It was a dark and stormy night; the rain fell in torrents. " * 40 + "\n").encode() * 60
    files = {"spaces": b"once" + b" " * n + b"upon a time\n" + text, "spaces at the end": text + b"a " + b" " * n, "marks": b"#" * n + b"\n" + text, "marks at the end": text + b"\n\n" + b"#" * n,
             "tabs": b"a\t\t\t\t\t\t\t\t\t" * (n // 10), "soft hyphens": b"a" + "\xad".encode() * (n // 2), "ends": b"\n" * n, "accents": "e\u0301".encode() + "\u0301".encode() * (n // 2)}
    for name, data in files.items():
        (d / f"{name}.slow").write_bytes(data)
    status, out, err = pages("slow", *(d / f"{name}.slow" for name in files), *books)
    for name in files:
        (d / f"{name}.slow").unlink()
    times = [tuple(map(int, t)) for t in re.findall(r"opened: (\d+) ms, (\d+) ms, (\d+) ms, (\d+) ms", out)]
    if status or len(times) != len(files) + len(books):
        return out[-300:] + err[:500]
    bad = [f"{name}: {t} ms" for name, t in zip([*files, *books], times) if t[0] > 600 or t[1] > 400 or t[2] > 1200 or t[3] > 200]
    return "opened, a key, ten pages at once, in between: " + "; ".join(bad) if bad else ""


def long_books(d):
    """As long as novels, of the kinds that people have, and one of 10 MB"""
    r = random.Random(seed)

    def chapters(lang, kb):  # their names and paragraphs, from one page to a hundred
        words, size = [w for w in WORDS[lang].split(" ") if "_" not in w], 0
        while size < kb << 10:
            some = [sentence(r, words, int(r.lognormvariate(3.3, .8)) + 1) for _ in range(r.choice([2, 5, 20, 60, 150]))]
            size += sum(len(p.encode()) for p in some)
            yield sentence(r, words, r.randint(1, 6)), some

    def marked(lang, kb, word):
        return "# A Book\n#### Somebody\n" + "\n".join(f"# {word} {i + 1}\n### {name}\n" + "\n".join(("* * *\n" if r.random() < .03 else "") + p for p in some) for i, (name, some) in enumerate(chapters(lang, kb))) + "\n"

    def bare(lang, kb, word, form):
        return "A Book\n\nby Somebody\n" + "".join(f"\n\n\n{word} {i + 1}\n\n{name}\n\n" + "\n\n".join(map(form, some)) + "\n" for i, (name, some) in enumerate(chapters(lang, kb)))

    parts = [f"<html xmlns='http://www.w3.org/1999/xhtml'><head><title>x</title></head><body><h1>Chapter {i + 1}</h1><h2>{name}</h2>" + "".join(f"<p>{p}</p>" for p in some) + "</body></html>" for i, (name, some) in enumerate(chapters("en", 500))]
    with zipfile.ZipFile(d / "book.epub", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="b.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("b.opf", '<package xmlns="http://www.idpf.org/2007/opf"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>EPUB</dc:title></metadata><manifest>'
                   + "".join(f'<item id="c{i}" href="{i}.xhtml" media-type="application/xhtml+xml"/>' for i in range(len(parts))) + "</manifest><spine>" + "".join(f'<itemref idref="c{i}"/>' for i in range(len(parts))) + "</spine></package>")
        for i, part in enumerate(parts):
            z.writestr(f"{i}.xhtml", part)
    subprocess.run([sys.executable, HERE.parent / "tools/book.py", d / "book.epub", "-o", d], check=True, stdout=subprocess.DEVNULL)
    make = {"Broken lines": bare("en", 600, "CHAPTER", lambda p: textwrap.fill(p, 72)).encode(), "German, Windows": bare("de", 500, "Kapitel", str).encode("cp1252"), "Russian, Windows": bare("ru", 500, "Глава", str).encode("cp1251"),
            "Chinese, UTF-16": ("\ufeff" + marked("zh", 300, "Chapter")).encode("utf-16-le"), "10 MB": marked("en", 10 << 10, "Chapter").encode()}
    for name, data in make.items():
        (d / f"{name}.txt").write_bytes(data)
    return [d / "EPUB.txt", *(d / f"{name}.txt" for name in make)]


def read_whole(job):
    """All pages of a book: pages.c looks at the edges of each, and whether it is the same backwards and from anywhere. How many there are, and what is wrong"""
    f, size, g, want = job
    status, out, err = pages("show", size, f)
    if status or "\npages " not in out:
        return 0, out[-300:] + err[:600] or "refused"
    found, said = [], []
    for line in io.StringIO(out):
        w = line.rstrip("\n").split(" ", 4)
        if w[0] == "page":
            found.append((int(w[1]), int(w[2]), []))
        elif found and w[0].isdigit():
            rows = found[-1][2]
            rows.append((int(w[0]), 0, int(w[2]), 0, ""))
            del rows[1:-3]  # the first and the last three say how full it is
            if rows[-1][0] != reader.RULE:
                said.append(w[4])
    if thin := nearly_empty(found, g[size].line):
        return len(found), f"nearly empty is page {thin[0] + 1}, and {len(thin) - 1} others"
    got = re.sub(r"[\W_]+", "", "".join(said))
    if got != want:
        n = next((i for i, (a, b) in enumerate(zip(want, got)) if a != b), min(len(want), len(got)))
        return len(found), f"of {len(want)} letters {len(got)} are there; from {n} on: {want[n:n + 40]!r}, not {got[n:n + 40]!r}"
    return len(found), ""


def whole_books(d, pool):
    """Every page of each, in all sizes"""
    files, jobs = given or long_books(d), []
    for f in files:
        data = f.read_bytes()
        head = next((line.split(" ") for line in pages("show", 0, f)[1].split("\n", 2) if line.startswith("text ")), None) if len(data) < 1 << 20 else None
        code = list(CODES)[int(head[1])] if head else "utf-8"
        s = data.decode(code, "replace")[data.startswith((b"\xff\xfe", b"\xfe\xff", b"\xef\xbb\xbf")):]
        g = letters(d, "".join(sorted(set(s))))
        seen = {c: reader.plain(c) for c in set(s)}
        want = re.sub(r"[\W_]+", "", s.translate({ord(c): "" if p in (reader.END, reader.GONE, "\u2028", "\xad", "\u200b") else g[0][p].written for c, p in seen.items()}))
        jobs += [(f, size, g, want) for size in range(3)]
    done = list(pool.map(read_whole, jobs))
    for i, f in enumerate(files):
        three = done[3 * i:3 * i + 3]
        report(f"{f.stem}, {f.stat().st_size >> 10} KB: {', '.join(f'{n:,}' for n, _ in three)} pages, medium, large and small", "; ".join(f"size {k}: {bad}" for k, (_, bad) in enumerate(three) if bad))


def contrast(a, b):
    """How clearly one colour stands out from the other, as in WCAG: 1 to 21"""
    def light(c):
        r, g, b = [x / 255 / 12.92 if x <= 10 else ((x / 255 + .055) / 1.055) ** 2.4 for x in c]
        return .2126 * r + .7152 * g + .0722 * b + .05
    a, b = sorted((light(a), light(b)))
    return b / a


def readable():
    """How clearly texts stand out from the paper in each look"""
    source = (HERE.parent / "os/src/books.c").read_text()
    pale = int(re.findall(r"BLEND\((\d+), paper, ink\)", source)[3])
    looks = re.findall(r'COLOURS\("(\w+)", RGB3\((.*?)\), RGB3\((.*?)\), RGB\((.*?)\), RGB\((.*?)\)\)', source)
    bad = [] if len(looks) == 6 else [f"{len(looks)} looks"]
    for name, *colours in looks:
        paper, ink, shade, red = ([int(v, 16) for v in c.split(",")] for c in colours)
        mixed = lambda k: [p + (q - p) * k / 16 for p, q in zip(paper, ink)]
        for what, a, b, least in ("text", ink, paper, 7), ("text on a panel", ink, mixed(2), 7), ("pale text", mixed(pale), paper, 4.5), ("what is chosen", ink, shade, 7), ("the first letter", red, paper, 4.5), \
                ("the number of the page", mixed(9), paper, 3):
            if (is_ := contrast(a, b)) < least:
                bad.append(f"{name}: {what} {is_:.1f}")
    return ", ".join(bad)


def driver(*args):
    status, out, err = pages(*args)
    if status or "PASS" not in out:
        return out[-300:] + err[:600]
    print("ok   " + out.split("PASS ")[1].strip(), flush=True)


# ---------- in the whole system ----------

def do(key, n=1, wait=200):
    return f"{key},wait:{wait}," * n


def way(ms):
    """From Home over More to the shelf of books"""
    return do("down", 2, ms) + f"play,wait:{3 * ms},expect:screen=11," + do("next", ENTRY["books"], ms) + f"play,wait:{6 * ms},expect:screen=12,"


LIST = "wait:3500," + way(120)
# A song, then Home and a book
SONG = "wait:3500,play,wait:500,play,wait:500,play,wait:3000,expect:speaker," + do("back", 3, 900) + "wait:1500,expect:screen=0," + way(400) + "play,wait:600,"
ROWS = ["Go to", "Chapters", "Bookmarks", "Font", "Size", "Colors", "Auto turn", "Brightness", "Delete"]


class Menu:
    """The steps to an entry of the reader's menu, which opens at the one that was chosen last"""
    at = 0

    def __call__(self, name):
        n, self.at = ROWS.index(name) - self.at, ROWS.index(name)
        return "play,wait:300," + do("down" if n > 0 else "m", abs(n)) + f"expect:text={name}$,play,wait:300,"


def sim(image, steps, **env):
    r = subprocess.run(["nice", HERE / "sim", image, steps + "wait:60"], env={**ENV, **{k: str(v) for k, v in env.items()}}, capture_output=True, cwd=HERE)
    out, err = r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    if "GAPLOG" in env and (gap := re.search(r"^.* at \d+ ms, screen 12.*", err, re.M)):  # in the reader itself
        return gap[0]
    return "" if not r.returncode and "done:" in out else (out[-300:] + err[:700] or f"it ended with {r.returncode}")


def card(d, name, files, mb=60, cluster=1, fat=32):
    img = d / f"{name}.img"
    with open(img, "wb") as f:
        f.truncate(mb << 20)
    subprocess.run(["mkfs.fat", "-F", str(fat), "-s", str(cluster), img], check=True, stdout=subprocess.DEVNULL)
    subprocess.run([HERE / "sim", img, "put", *(str(x) for pair in files for x in pair)], check=True, stdout=subprocess.DEVNULL, env=ENV)
    return img


MTOOLS = {**os.environ, "MTOOLS_SKIP_CHECK": "1"}


def builtin(d, name, *files):
    """The player's own storage, formatted as its maker does it"""
    img = d / f"{name}.own"
    with open(img, "wb") as f:
        f.truncate(100 << 20)
    subprocess.run(["mkfs.fat", "-S", "1024", "-F", "32", img], check=True, stdout=subprocess.DEVNULL)
    for folder in sorted({to.split("/")[0] for _, to in files}):
        subprocess.run(["mmd", "-i", img, "::" + folder], check=True, env=MTOOLS)
    for f, to in files:
        subprocess.run(["mcopy", "-i", img, f, "::" + to], check=True, env=MTOOLS)
    return img


def font(f):
    """A font file as the original system has it (os/src/glyphs.c): each letter is a box, as wide as it may be"""
    letter = lambda c: (b"\0\0" * 3 + b"\x7f\xf0" * 9 + b"\0\0" * 4 + b"\x0e" if 0x3041 <= c < 0xd7a4 else bytes(4) + b"\x7c" * 9 + bytes(19) + bytes([6 + c % 3]))
    f.write_bytes(bytes(512) + struct.pack("<11s5xII8x", b"UNICODE FON", 16, 33 << 16).ljust(15 * 512, b"\0") + b"".join(map(letter, range(1 << 16))) + bytes(512))
    return f


def our_letters(f):
    """An image of the system with our own letters, as pages.c has them, and nothing else: without them those of headings are boxes, and some take another line"""
    art = (HERE.parent / "os/art/letters.art").read_bytes()
    f.write_bytes(bytes(512) + struct.pack("<11s5xII8x", b"NOCLETTRART", 16, len(art)).ljust(15 * 512, b"\0") + art + bytes(512 + -len(art) % 512))
    return f


def places(img):
    """The records that are whole: [(sector, name, turn, place, bookmarks)], and how long their file is"""
    b = subprocess.run(["mcopy", "-i", img, "::A02BOOKS.CFG", "-"] if img.suffix == ".own" else [HERE / "sim", img, "get", "/A02BOOKS.CFG"], capture_output=True, env={**ENV, **MTOOLS}).stdout
    got = []
    for i in range(0, len(b) - 511, 512):
        w = [int.from_bytes(b[i + k:i + k + 4], "little") for k in range(0, 512, 4)]
        h = 0x31423241
        for x in w[:127]:
            h = (h ^ x) * 16777619 & 0xffffffff
        if h == w[127] and w[3]:
            got.append((i // 512, w[0], w[3], w[5], w[4] >> 24))
    return got, len(b)


def power_cut(d, book):
    """The card as it was after every single sector written: nothing else on it suffers, and the place is the last one or the one before"""
    base, run, log = card(d, "cut", [(book, "/Books/A book.txt"), (book, "/Other/keep.dat")], 40), d / "cutrun.img", d / "cut.log"
    subprocess.run(["cp", base, run], check=True)
    bad = sim(run, LIST + "play,wait:2500," + "".join(do("next", 1 + k % 3) + "wait:2200," for k in range(7)) + Menu()("Bookmarks") + "play,wait:2500,back,wait:600,", WLOG=log)
    if bad:
        return bad
    want, _ = places(run)
    w, before = log.read_bytes(), None
    with open(base, "r+b") as f:
        for i in range(len(w) // 516):
            f.seek(int.from_bytes(w[i * 516:i * 516 + 4], "little") * 512)
            f.write(w[i * 516 + 4:i * 516 + 516])
            f.flush()
            if i % 29 and 12 < i < len(w) // 516 - 40:  # the file is made: the middle of that is all alike
                continue
            ls = subprocess.run([HERE / "sim", base, "ls"], capture_output=True, text=True, env=ENV)
            size = book.stat().st_size
            if ls.returncode or f"/Books/A book.txt {size}" not in ls.stdout or f"/Other/keep.dat {size}" not in ls.stdout:
                return f"after write {i + 1} of {len(w) // 516}: {ls.stdout[-300:]}"
            now, length = places(base)
            newest = max((x[2] for x in now), default=0)
            if before is not None and newest not in (before, before + 1) or length not in (0, 256 * 512):
                return f"after write {i + 1} of {len(w) // 516}: record {newest} after {before}, {length} bytes"
            before = newest
    if before != max(x[2] for x in want) or before < 7:
        return f"the last record is {before}, not {want}"
    if (bad := subprocess.run(["fsck.fat", "-n", base], capture_output=True, text=True)).returncode:
        return bad.stdout
    return sim(base, LIST + "play,wait:1500,play,wait:300,expect:text=1$,")  # the bookmark


def in_itself(d, book):
    """Without a card the player keeps the place in itself. If saving fails for good at any moment, nothing else there suffers"""
    base = builtin(d, "itself", (book, "Books/A book.txt"), (book, "Other/keep.dat"))
    read = LIST + "play,wait:2500," + "".join(do("next", 1 + k % 3) + "wait:2200," for k in range(5)) + Menu()("Bookmarks") + "play,wait:2500,"
    # the page has said that its place is kept until the player is switched off. So then that does not start anew by itself, and the place is known
    later = "back,wait:900,wait:90000,expect:dark,play,wait:500,play,wait:1500,play,wait:300,expect:text=10$"
    run, before = d / "itselfrun.own", -1
    for n in [*range(1, 30), 0]:  # with which write the storage closes, 0: never
        subprocess.run(["cp", "--sparse=always", base, run], check=True)
        r = subprocess.run(["nice", HERE / "sim", "none", read + ("" if n else "expect:notext=Your page is kept$,") + later], env={**ENV, "BUILTIN": str(run), "BUILTIN_WRITE": str(n)}, capture_output=True, text=True, cwd=HERE)
        closed = "RESTART" in r.stdout.upper() or "storage is closed" in r.stdout
        if r.returncode or not (closed or "done:" in r.stdout):
            return f"write {n}: {r.stdout[-300:]} {r.stderr[:500]}"
        now, length = places(run)
        newest = max((x[2] for x in now), default=0)
        if n and before >= 0 and newest not in (before, before + 1) or length not in (0, 256 * 512):
            return f"write {n}: record {newest} after {before}, {length} bytes"
        for f in "Books/A book.txt", "Other/keep.dat":
            if subprocess.run(["mcopy", "-i", run, "::" + f, "-"], capture_output=True, env=MTOOLS).stdout != book.read_bytes():
                return f"write {n}: {f} has suffered"
        if n and not closed:  # there are no more
            break
        before = newest if n else -1
    if newest < 6 or subprocess.run(["fsck.fat", "-n", run], capture_output=True).returncode:
        return f"{newest} records, or the storage is damaged"
    now = max(now, key=lambda x: x[2])
    bad = sim("none", LIST + "play,wait:1500,play,wait:300,expect:text=1$,back,wait:300,next,wait:2200,back,wait:600,", BUILTIN=run, BUILTIN_WRITE=0)
    later = max(places(run)[0], key=lambda x: x[2])
    return bad or ("" if later[2] == now[2] + 1 and now[3] < later[3] < now[3] + 1500 and later[4] == now[4] == 1 else f"{now}, and after the next start {later}")


def busy(d, book):
    """A song from the player's own storage, which from then on has to put something in order before it can save: that is not to be heard,
    neither while reading nor for the brightness. But the place is known again after switching off in the middle of the song."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"anoisesrc=seed={seed}:d=100:a=0.4:r=44100", "-ac", "2", "-b:a", "192k", d / "own.mp3"], check=True)
    img = builtin(d, "busy", (d / "own.mp3", "Music/Song.mp3"), (book, "Books/A book.txt"))
    env = {"BUILTIN": img, "BUILTIN_WRITE": 0}
    read = SONG + "due:1," + do("next", 9, 2500) + Menu()("Brightness") + "back,wait:900," + do("next", 2, 2500) + "expect:screen=12,expect:speaker,gaps:0,"
    bad = sim("none", read + "power,wait:900,play,wait:3000,", **env)
    if "POWER OFF" not in bad:
        return bad or "it is not switched off"
    now, _ = places(img)
    want = pages("show", 0, book)[1].split("page ")[12].split()[0]
    return "" if len(now) == 1 and str(now[0][3]) == want else f"the place is {now}, not {want}"


def held(d, book):
    """A button that is held down in a list is one press, and does not turn the pages of what it leads to. On a page it does"""
    at = []
    for ms, last in (120, 120), (1500, 120), (120, 3500):
        hold = lambda v, ms: f"ladder:{v},wait:{ms},ladder:837,wait:400,"  # what is read from the wire of the buttons: 40 Next, 200 Prev
        img = card(d, f"held{len(at)}", [(book, "/Books/A book.txt")])
        bad = sim(img, LIST + "play,wait:600,play,wait:300,down,wait:200," + hold(40, ms) + "wait:3000," + do("down", 3) + hold(40, ms) + "play,wait:300," + hold(200, ms) + hold(40, last) + "wait:2500,expect:screen=12,")
        if bad:
            return bad
        at.append(max(places(img)[0], key=lambda r: r[2])[3])  # the newest record
    return "" if 0 < at[0] == at[1] < at[2] - 2000 else f"the places are {at}"


def filed(w):
    """A record of 127 numbers, whole again"""
    h = 0x31423241
    for x in w[:127]:
        h = (h ^ x) * 16777619 & 0xffffffff
    return struct.pack("<128I", *w[:127], h)


def shown(image, steps, **env):
    """The texts on the display after these steps"""
    r = subprocess.run(["nice", HERE / "sim", image, steps + "expect:text=what stands there"], env={**ENV, **{k: str(v) for k, v in env.items()}}, capture_output=True, cwd=HERE)
    return r.stdout.decode("utf-8", "replace").partition("FAILED at")[0].splitlines()[-1].split("|")


FULL = 9, 7, 10  # lines on a page with letters of each size


def takes(lines, pace, begun=True):
    """How the shelf says how long that takes, at so many ms for a line"""
    m, left = int(lines * pace / 60000 + .99), " left" * begun
    return f"{m} min{left}" if m < 60 else f"{(m + 30) // 60} h{left}" if m >= 600 and begun else f"{m // 60} h {m % 60} min{left}"


def on_shelf(d, book, other):
    """The shelf tells how long a book still takes: a new one at a usual pace, and one that has been begun by the pages that are left, at the pace of who reads it.
    It begins with the one that was read last, or with what follows if that is over"""
    part = 12
    page = lambda found, at: next(i + 1 for i, (a, b, _) in enumerate(found) if a <= at < b)
    medium, large, others = (parse(pages("show", n, f)[1])[1] for n, f in ((0, book), (1, book), (1, other)))
    size = book.stat().st_size
    n = page(medium, size // 100 * part + size % 100 * part // 100)
    m = page(large, medium[n - 1][0])
    told = lambda s: f"expect:text={s}$,"
    (card_, new), own, menu = (card(d, k, [(book, "/Books/A.txt"), (other, "/Books/B.txt")]) for k in ("few", "new")), builtin(d, "few"), Menu()
    for steps, found in ("", medium), ("down,wait:900,", parse(pages("show", 0, other)[1])[1]):  # a new one: about as long as its lines take
        hours, least = next((re.fullmatch(r"(?:(\d+) h )?(\d+) min", x) for x in shown(new, LIST + "wait:900," + steps) if re.fullmatch(r"(?:\d+ h )?\d+ min", x))).groups()
        says, true = int(hours or 0) * 60 + int(least), sum(len(p[2]) for p in found) * 1100 / 60000
        if not .88 * true < says < 1.12 * true + 1:
            return f"a book of {true:.0f} minutes is said to take {says}"
    # who only looks into a book leaves nothing behind
    fresh = "expect:notext=* left$,expect:notext=* read$,"
    # each page is turned at once: that is no reading, so the pace stays the usual one
    first, second, again = (takes((len(f) - k) * FULL[kind] + 1, 1100) for f, k, kind in ((medium, n, 0), (others, 6, 1), (large, m, 1)))
    bad = sim(card_, LIST + "wait:1200," + fresh + "play,wait:4000,back,wait:900," + fresh
              + "play,wait:900," + menu("Go to") + do("down", part, 90) + "wait:5000," + told(f"Page {n} of {len(medium)}") + "play,wait:2500,back,wait:900," + told(first)
              + "down,wait:900," + fresh + "play,wait:900," + Menu()("Size") + "back,wait:300," + do("next", 5) + "wait:5000,back,wait:900," + told(second)
              + "m,wait:900," + told(first)  # the pages of the first were counted with other letters
              + "play,wait:6000,back,wait:900," + told(again), REDRAW=1)
    if bad:
        return bad
    file = subprocess.run([HERE / "sim", card_, "get", "/A02BOOKS.CFG"], capture_output=True, env=ENV).stdout
    mine = [struct.unpack_from("<128I", file, i * 512) for i in range(4)]
    if any(file[4 * 512:]) or len(file) != 256 * 512:
        return "there are records of other books"
    # 126 other books before these two, which is as far as it can be; and one of the records is damaged
    all_ = [filed([1000 + i // 2, 7, 5000, i + 1, 0, 30] + [0] * 100 + [2, 90, 1] + [0] * 18) for i in range(252)] + [filed([*w[:3], w[3] and w[3] + 1000, *w[4:]]) for w in mine]
    all_[100] = bytes(512)
    (d / "few.cfg").write_bytes(b"".join(all_))
    full, changed = (d / f"few{k}.img" for k in ("full", "changed"))
    for img, files in (full, [d / "few.cfg", "/A02BOOKS.CFG"]), (changed, [other, "/Books/A.txt"]):
        subprocess.run(["cp", "--sparse=always", card_, img], check=True)
        subprocess.run([HERE / "sim", img, "put", *map(str, files)], check=True, stdout=subprocess.DEVNULL, env=ENV)
    both = told(again) + "down,wait:1000," + told(second)
    slow = {"DRAW": 14000, "SECTOR": 4000}
    end = "play,wait:900," + Menu()("Go to") + do("down", 100, 90) + "play,wait:900,next,wait:2500,back,wait:1500,"  # not as long as somebody would read it
    one_on = takes((len(large) - m - 1) * FULL[1] + 1, 1100)
    for img, steps, env in (
            (full, "wait:900," + both, {}), (full, "wait:4000," + both.replace("1000", "2500"), slow),
            (changed, f"wait:900,expect:notext={again},expect:text=* left$,", {}),  # it has other pages now
            (new, f"wait:900,{fresh}card:{card_},wait:4000,{both}card:{new},wait:4000,forget,m,wait:900,{fresh}forget,down,wait:900,{fresh}", {}),  # each card knows its own
            # the player keeps places in itself; those on the card are known as long as there are no others
            (card_, "wait:900," + both + "m,wait:900,play,wait:900,next,wait:6000,back,wait:900," + told(one_on), {"BUILTIN": own, "BUILTIN_WRITE": 0}),
            (new, "wait:900," + fresh + "play,wait:900,next,wait:6000,back,wait:900," + told(takes((len(medium) - 2) * FULL[0] + 1, 1100)), {"BUILTIN": own, "BUILTIN_WRITE": 0}),
            (card_, "wait:900," + told(takes((len(medium) - 2) * FULL[0] + 1, 1100)), {"BUILTIN": own, "BUILTIN_WRITE": 0}),
            (card_, "wait:900," + told(one_on), {"BUILTIN": own}),  # it cannot write there, so those on the card count
            (card_, "readonly:2,cardout,wait:900,cardin,wait:4000," + told(one_on), {}),  # also if it is locked
            (new, "readonly:1,wait:900," + "play,wait:900," + menu("Go to") + do("down", 9, 90) + "play,wait:2500,back,wait:900,expect:text=* left$," + "down,wait:900," + fresh, {}),  # only in memory
            (card_, end + told("100% read") + "back,wait:900,play,wait:1500,expect:text=B$," + told(second) + "m,wait:900," + told("100% read"), {}),  # it is over: the next one
            (card_, "wait:900,expect:text=B$," + end + told("100% read") + "back,wait:900,play,wait:1500,expect:text=B$," + told("100% read"), {}),  # there is none
            *((full, f"down,wait:{ms},cardout,wait:900,cardin,wait:4000,expect:light,", slow) for ms in range(40, 1500, 160))):
        if bad := sim(img, LIST + steps, REDRAW=1, **env):
            return f"{img.name} {env}: {bad}"
    return "" if {x[1] for x in places(own)[0]} == {mine[1][0]} and not places(new)[1] else f"the player keeps {places(own)} in itself and {places(new)} on the card"


def authors(d, book):
    """The shelf tells who has written a book, as the beginning of its file says it; or of a folder, how much is in it. Damaged files show nothing worse"""
    r = random.Random(seed)
    tale = sentence(r, WORDS["en"].split(" ")[:30], 60) + "\n" + sentence(r, WORDS["en"].split(" ")[:30], 40) + "\n"
    gutenberg = ("The Project Gutenberg eBook of The Sea Road\n    \nThis ebook is for the use of anyone anywhere in the United States and\nmost other parts of the world at no cost and with almost no restrictions\n"
                 "whatsoever.\n\nTitle: The Sea Road\n\n\nAuthor: Lewis Carroll\n\nRelease date: June 27, 2008\n\nLanguage: English\n\n\n*** START ***\n")
    shelves = [
        # (who, what the player must not take for a name; the text, how it is written)
        [("Anna Lindqvist", "", "# The Sea Road\n#### Anna Lindqvist\n# CHAPTER I\n" + tale, "utf-8"), ("Lewis Carroll", "", gutenberg.replace("\n", "\r\n") + tale, "utf-8-sig"),
         ("Franz Kafka", "", "DIE VERWANDLUNG\n\nVON\n\nFRANZ KAFKA\n\nI.\n\n" + tale, "utf-16"), ("Лев Толстой", "", "ВОЙНА И МИР\n\nАвтор: ЛЕВ ТОЛСТОЙ\n\n" + sentence(r, WORDS["ru"].split(" "), 90), "cp1251")],
        [("Victor Hugo", "", "Les Misérables\n\npar Victor Hugo (1802-1885),\n\nLivre premier\n" + tale, "cp1252"), ("O. Henry", "", "The Gift\n\nby O. Henry\n\n" + tale, "utf-16-be"),
         ("J. Müller-Lüdenscheidt", "", "DER WEG\nVON JÖRG MÜLLER-LÜDENSCHEIDT\n" + tale, "cp1252"), ("鲁迅", "", "呐喊\n作者：鲁迅\n" + "我是中国人。这是一个很长的句子" * 30, "utf-8")],
        # without a word before it: below the title, and then the text begins
        [("Bram Stoker", "", "Dracula\n\nBram Stoker\n\n1897\n\nCHAPTER I\n\n" + tale, "utf-8"), ("Charles IV", "", "1348\nCHARLES IV\n" + tale, "utf-8"),
         ("New", "Table", "The Sea Road\nTable of Contents\nChapter 1\nChapter 2\n" + tale, "utf-8"), ("New", "York", "Notes\nYork Office\n- one\n- two\n- three\n- four\n" + tale, "utf-8")],
        [("New", "The Storm", "The Sea Road\nIII. The Storm\n" + tale, "utf-8"), ("New", "Wind", "By the Sea\nBy the Wind\nBy the sea wall she waited, by Tuesday Morning\n" + tale, "utf-8"),
         ("New", "Gothic", "CHAPTER ONE\nGothic Tales\n" + tale, "utf-8"), ("New", "Author", "The Sea Road\nAuthor:", "utf-8")],
        [("Gabriel García Márquez y Mercedes Barcha Pardo de la Concordia", "", "# Letters\n#### Gabriel García Márquez y Mercedes Barcha Pardo de la Concordia, con un prólogo de otros autores\n" + tale, "utf-8"),
         ("New", "a", "a", "utf-8"), ("New", "PNG", "\x89PNG\r\n" + "\x00\x01\x02\x03" * 200, "latin-1"), ("New", "Genre", "The Sea Road\nGenre: Sea Novel\n" + tale, "utf-8")],
        # nothing behind "Author:". What follows may be the name, or the next thing that is told of the book
        [("New", "Release", gutenberg.replace(" Lewis Carroll\n", "") + tale, "utf-8"), ("New", "Год", "Море\nАвтор:\nГод: 1890\n" + sentence(r, WORDS["ru"].split(" "), 90), "cp1251"),
         ("鲁迅", "", "呐喊\n作者：\n鲁迅\n" + "我是中国人。这是一个很长的句子" * 30, "utf-8"), ("New", "出版", "呐喊\n作者：\n出版社：人民文学\n" + "我是中国人。这是一个很长的句子" * 30, "utf-8")]]
    files, steps, told = [], LIST, lambda s: f"expect:text={s}$," if s else ""
    def put(name, data):
        f = d / f"who{len(files)}.txt"
        f.write_bytes(data)
        files.append((f, "/Books/" + name))
    for i, shelf in enumerate(shelves):
        steps += do("down", i > 0) + "wait:900," + told(f"{len(shelf)} books") + "play,wait:1500,"
        for k, (who, not_so, text, code) in enumerate(shelf):
            put(f"{i}/{k}.txt", text.encode(code))
            title = text[2:].split("\n")[0] if text.startswith("# ") else str(k)
            steps += do("down", k > 0, 900) + told(title) + (told(who) if len(who) <= 40 and who != "New" else "") + ("expect:text=Gabriel Garc,wait:5000," if len(who) > 40 else "")
            steps += f"expect:notext={not_so}," if not_so and not_so not in title else ""
        steps += "back,wait:300,"
    for name in "A/1", "A/2", "B/C/1", "B/D/1", "C/1", "D":  # folders beside a book, but not at the top
        put(f"8/{name}.txt", tale.encode())
    steps += do("down") + "play,wait:1500," + "down,wait:900,".join(("expect:text=D$,expect:text=1 min$,", "expect:text=A$," + told("2 books"), "expect:text=B$,expect:notext=book,", "expect:text=C$," + told("1 book"))) + "back,wait:300,"
    if bad := sim(card(d, "who", files), steps, REDRAW=1):
        return bad
    if bad := sim(card(d, "who", files), steps.replace("wait:900,", "wait:2500,").replace("wait:1500,", "wait:4000,"), DRAW=9000, SECTOR=2500):
        return "slowly: " + bad
    whole, files, steps = [t.encode(c) for shelf in shelves for _, _, t, c in shelf], [], LIST
    for i in range(24):
        for k in range(4):
            b = bytearray(r.choice(whole)[:r.choice((3, 40, 200, 2047, 2048, 2049, 9000))])
            for _ in range(r.choice((0, 1, 5, 60))):
                at = r.randrange(len(b))
                b[at:at + r.choice((0, 1, 1, 1, 30))] = r.choice((b"\n", b"\0", b" ", bytes([r.randrange(256)]), b"\r\n", b"by ", "é".encode(), b"\xf0\x9f"))
            put(f"{i:02}/{k}.txt", bytes(b))
        steps += do("down", i > 0) + "play,wait:900," + do("down", 3, 600) + "back,wait:300,"
    return sim(card(d, "damaged", files), steps, REDRAW=1)


def covered(d, book):
    """What stands over a cover can be read whatever that is like, in every theme: each row of the letters of a title has 7 to 1 at least against what is behind it, smaller ones 4.5.
    A long title has smaller letters too, and then the name below it has another color"""
    files, themes, worst = [], 9, []
    titles = {"Night": "Night", "Night2": "Night falls on the narrow old harbor", "Snow": "Snow", "Snow2": "Snow falls on the narrow old harbor"}
    for name, title in titles.items():
        (d / f"{name}.cvr").write_bytes(cover.beside(cover.blocks([(255 * (title[0] == "S"),) * 3] * (cover.ACROSS * cover.MOST))))
        (d / f"{name}.txt").write_text(f"# {title}\n#### Ida Moor\n# 1\n" + sentence(random.Random(seed), WORDS["en"].split(" "), 900))
        files += [(d / f"{name}.{end}", f"/Books/{name}.{end}") for end in ("txt", "cvr")]
    steps = "wait:3500," + do("next", 5, 120) + "play,wait:300,expect:screen=6,"
    for i in range(themes):
        steps += "down,wait:120," * ROW["style"] + "play,wait:300,expect:screen=5,down,wait:120,play,wait:900," + do("back", 3, 300) + "expect:screen=0," + do("prev", 2, 300) + "play,wait:600,expect:screen=11,"
        steps += (do("next", ENTRY["books"], 120) if not i else "") + "play,wait:2500," + "".join(f"expect:text={title[:11]}{'$' * name.isalpha()},shot:{d}/{name}{i}.ppm,down,wait:2500," for name, title in titles.items())
        steps += do("back", 2, 300) + "expect:screen=0," + do("next", 2, 300) + "play,wait:300,expect:screen=6,"
    if bad := sim(card(d, "covered", files), steps):
        return bad
    for i in range(themes):
        for name in titles:
            p = (d / f"{name}{i}.ppm").read_bytes()[-128 * 160 * 3:]
            at = lambda x, y: tuple(p[(y * 128 + x) * 3:][:3])
            title = [("the title", 103, 120, 7)] if name.isalpha() else [("its first line", 87, 103, 4.5), ("its second one", 104, 120, 4.5)]
            for what, y0, y1, least in ("what the page is called", 2, 18, 4.5), *title, ("who has written it", 121, 137, 4.5), ("how long it takes", 138, 154, 4.5):
                rows = [[at(x, y) for x in range(100)] for y in range(y0, y1)]  # behind that are the sign of Play and the bar
                behind = [max(set(row), key=row.count) for row in rows]
                ink = max((c for row in rows for c in row), key=lambda c: contrast(c, behind[8]))
                worst.append((min(contrast(ink, b) for b, row in zip(behind, rows) if len(set(row)) > 1) / least, f"{what} on {name}, theme {i}"))
    return "" if min(worst)[0] >= 1 else f"{min(worst)[0]:.2f} of what it needs: {min(worst)[1]}"


def long_names(d, book):
    """A title has two lines at most, whatever it is, and only the end of the second one may fade out. An author who is too wide gets initials and keeps the surname:
    but not several people, an office, letters without capitals, and nobody in Hungarian, where the surname comes first"""
    who = {"Robert Louis Stevenson": "R. Louis Stevenson", "Gabriel García Márquez": "G. García Márquez", "Antoine de Saint-Exupéry": "A. de Saint-Exupéry", "Jean-Jacques Rousseau": "J.-J. Rousseau",
           "Johann Wolfgang von Goethe": "J. W. von Goethe", "Miguel de Cervantes Saavedra": "M. de Cervantes Saavedra", "Hans Jakob Christoffel von Grimmelshausen": "H. J. C. von Grimmelshausen",
           "Фёдор Михайлович Достоевский": "Ф. М. Достоевский", "Theodora O Quincannon-Whitlock": "T. O Quincannon-Whitlock",
           **dict.fromkeys(["Ursula K. Le Guin", "J. R. R. Tolkien", "Thich Nhat Hanh", "Terry Pratchett & Neil Gaiman", "Jean-Baptiste Alphonse Karr, Ida Moor", "Jacob und Wilhelm Grimm aus Hanau",
                            "Department of Agriculture and Fisheries", "نجيب محفوظ عبد العزيز إبراهيم أحمد الباشا", "ガブリエル・ガルシア＝マルケスと 仲間たちの長い名前", "Wolfeschlegelsteinhausenbergerdorff", ""])}
    titles = ["Le Petit Prince", "Alice's Adventures in Wonderland", "The Strange Case of Dr. Jekyll and Mr. Hyde", "The Importance of Being Earnest: A Trivial Comedy for Serious People", "Der abenteuerliche Simplicissimus",
              "Ο Χριστός ξανασταυρώνεται", "銀河鉄道の夜と風の又三郎と注文の多い料理店", "Dế Mèn phiêu lưu ký"]
    files, r = [], random.Random(seed)
    books = [(r.choice(titles), name) for name in who]
    for i, (title, name) in enumerate(books):
        f = d / f"named{i}.txt"
        f.write_text(f"# {title}\n" + f"#### {name}\n" * bool(name) + "# 1\n" + sentence(r, WORDS["en"].split(" "), 2000) + "\n")
        files.append((f, f"/Books/{i:02}.txt"))
    img, steps, bare = card(d, "named", files), LIST + "wait:3000," + "".join("texts,forget,down,wait:3000," for _ in books), lambda lines: "".join(lines).replace(" ", "")
    for code in "en", "hu":
        (d / "speaks").write_bytes(struct.pack("<4I", *kept.pack({"language": image.LANGUAGES.index(code)}, kept.NEWEST)))
        out = subprocess.run(["nice", HERE / "sim", img, steps], env={**ENV, "KEPT": str(d / "speaks")}, capture_output=True, text=True, errors="replace", cwd=HERE).stdout
        pages = [[x for x in line[6:].split("|") if x] for line in out.split("\n") if line.startswith("texts ")]
        if len(pages) != len(books):
            return f"{len(pages)} pages instead of {len(books)}: {out[-300:]}"
        for texts, (title, name) in zip(pages, books):
            short, lines = code == "en" and who[name] or name, texts[:len(texts) - 1 - bool(name)]
            if not texts[-1].endswith(" min") or name and texts[-2] != short or bare([title]) not in (bare(lines[-1:]), bare(lines[-2:])):
                return f"{title!r} of {name!r} in {code}: {texts[-5:]}"
    return ""


def file_names(d, book):
    """Most books are copied as they are. Then the name of the file says title and author, whichever comes first, if only one of them can be somebody's name: else that is the last one, as `nocturne add` has it"""
    said = {"Jane Austen - Emma": ("Emma", "Jane Austen"), "Jane Austen - Pride and Prejudice": ("Pride and Prejudice", "Jane Austen"), "Sanditon - Jane Austen": ("Sanditon", "Jane Austen"), "J. R. R. Tolkien - The Hobbit": ("The Hobbit", "J. R. R. Tolkien"),
            "J. K. Rowling - Harry Potter 01 - The Philosopher's Stone": ("Harry Potter 01 - The Philosopher's Stone", "J. K. Rowling"), "Good Omens - Terry Pratchett & Neil Gaiman": ("Good Omens", "Terry Pratchett & Neil Gaiman"),
            "Moby Dick - Herman Melville (1819-1891)": ("Moby Dick", "Herman Melville"), "George Orwell - 1984": ("1984", "George Orwell"), "Лев Толстой - Война и мир": ("Война и мир", "Лев Толстой"), "Annette von Droste-Hülshoff - Gedichte": ("Gedichte", "A. von Droste-Hülshoff"),
            "Candide - Voltaire": ("Candide - Voltaire", ""), "村上春樹 - ノルウェイの森": ("村上春樹 - ノルウェイの森", ""), "War and Peace - Part One": ("War and Peace - Part One", ""), "a - b": ("a - b", ""), "Das Kapital": ("Das Kapital", ""),
            # four digits are a title, or belong to it; all else is the number of a song
            "2666 - Roberto Bolaño": ("2666", "Roberto Bolaño"), "1793 - Der Roman": ("1793 - Der Roman", ""), "2001 - A Space Odyssey - Arthur C. Clarke": ("2001 - A Space Odyssey", "Arthur C. Clarke"),
            "03 - Hamlet": ("Hamlet", ""), "12345 - Macbeth": ("Macbeth", "")}
    f = d / "nameless.txt"
    f.write_text("It was a long way to the sea and back again. " * 300 + "\n")
    steps = LIST + "wait:3000," + "".join("forget,down,wait:3000,texts," for _ in said)  # before them comes " - "
    out = subprocess.run(["nice", HERE / "sim", card(d, "called", [(f, f"/Books/{name}.txt") for name in [" - ", *said]]), steps], env=ENV, capture_output=True, text=True, errors="replace", cwd=HERE).stdout
    bare = lambda lines: "".join(lines).replace(" ", "")
    pages = {bare([x for x in line[6:].split("|") if x][-4:-1]) for line in out.split("\n") if line.startswith("texts ")}
    missing = [name for name, (title, who) in said.items() if not any(page.endswith(bare([title, who])) and (who or bare(["Books", title]) in "Books" + page) for page in pages)]
    if missing or len(pages) != len(said):
        return f"{missing}: {sorted(pages)}"
    return sim(card(d, "year", [(f, "/Books/1984 - George Orwell.txt")]), LIST + "wait:900,expect:text=1984$,expect:text=George Orwell$,play,wait:900,play,wait:300,expect:text=1984 - George Orwell$,")


def fails_once(d, book):
    """A single reading that fails, as it may happen with any card: in the end everything is shown as without that, and nobody is told. The card has clusters of 32 KB, as others have"""
    r, files = random.Random(seed), [(book, "/Books/A.txt"), (book, "/Books/C/D.txt"), (book, "/Books/C/E.txt")]
    for name in "A", "C/D":
        f = d / f"once-{name[-1]}.cvr"
        f.write_bytes(cover.beside(cover.blocks([(x * 2, y, 200 - 12 * len(name)) for y in range(cover.MOST) for x in range(cover.ACROSS)])))
        files.append((f, f"/Books/{name}.cvr"))
    img, begun = card(d, "once", files, 200, 64, 16), LIST + "down,wait:900,play,wait:900,next,wait:900,next,wait:3000,back,wait:900,"
    ways = {"the shelf opens": (begun + "back,wait:900,", "play,wait:6000,expect:text=A book$,"), "a folder is chosen": (begun, "m,wait:6000,expect:text=C$,expect:text=2 books$,"),
            "another book is chosen": (begun + "m,wait:3000,", "down,wait:6000,expect:text=A book$,"), "a book opens where somebody was": (begun + "wait:3000,", "play,wait:3000,"),
            "pages are turned": (begun + "play,wait:3000,", do("next", 9, 600) + "wait:3000,")}
    for what, (before, then) in ways.items():
        shots = set()
        for k in range(60) if os.environ.get("EVERY", "") and os.environ["EVERY"] in what else [0, *r.sample(range(1, 40), 6)]:
            now = d / "once-now.img"
            subprocess.run(["cp", "--sparse=always", img, now], check=True)
            if bad := sim(now, before + (f"once:{k}," if k else "") + then + f"expect:notext=Can't,expect:notext=Insert,shot:{d}/once.ppm,", SECTOR=300):
                return f"{what}, the {k}th: {bad}"
            shots.add((d / "once.ppm").read_bytes())
        if len(shots) > 1:
            return f"{what}: {len(shots)} different pictures"
    return ""


def on_air(d, book):
    """What the radio plays is recorded onto the card, which takes its time, while somebody reads from it: no sample may be missing.
    The places are kept on the same card, or in the player"""
    menu = Menu()
    steps = (tape_test.REC + "back,wait:400,expect:screen=0,expect:sel=2," + way(120).replace(do("down", 2, 120), do("next"), 1) + "play,wait:1500,expect:screen=12," + do("next", 12, 300)
             + menu("Chapters") + "wait:3500," + do("down", 5, 90) + do("play") + menu("Go to") + do("down", 12, 90) + do("play") + do("next", 30, 90) + "wait:2500," + menu("Size") + do("play", 2, 700)
             + "back,wait:300," + do("prev", 9) + do("next", 3, 2500) + do("back", 3, 900) + "expect:screen=0," + do("prev") + "play,wait:500,expect:screen=10," + tape_test.END)
    for more in {}, tape_test.OWN:
        _, bad = tape_test.run(("", steps, [tape_test.tape(short=(-1.7, .5))], 300, 0, [("/Books/a.txt", book.read_bytes())], {**tape_test.SLOW, **more}))
        if bad:
            return "; ".join(map(str, bad))[-700:]
    return ""


def foot(n):
    """This is the number at the foot of the page, in small figures"""
    return "expect:text=" + "".join(chr(0xe010 + int(x)) for x in str(n)) + "$,"


def system(d, book, wrapped):
    """name: (card, steps, environment)"""
    long = "x" * 230
    odd = "Müßiggang – ein Büchlein ﬁ 日本 " * 3
    one = card(d, "one", [(book, "/Books/A book.txt"), (wrapped, "/Books/B wrapped.txt"), (wrapped, f"/Books/{long}.txt"), (book, f"/Books/{odd}.txt")])
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"anoisesrc=seed={seed}:d=240:a=0.4:r=48000", "-ac", "2", "-b:a", "320k", d / "a.mp3"], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"anoisesrc=seed={seed}:d=240:a=0.004:r=96000:c=white", "-ac", "2", "-sample_fmt", "s32", "-bits_per_raw_sample", "24", d / "a.flac"], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"anoisesrc=seed={seed}:d=240:a=0.4:r=48000", "-ac", "2", "-c:a", "libvorbis", "-q:a", "10", d / "a.ogg"], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", d / "a.flac", "-t", "9", d / "short.flac"], check=True)
    music = {k: card(d, k, [(d / f"a.{k}", f"/Music/a.{k}"), (book, "/Books/A book.txt")], 300, 8) for k in ("mp3", "flac", "ogg")}
    music["short"] = card(d, "short", [(d / "short.flac", f"/Music/{i}.flac") for i in range(9)] + [(book, "/Books/A book.txt")], 300, 8)
    for img in music.values():  # the next free cluster is one of the last in its sector of the table: the new file for the places would go over two of them
        with open(img, "rb") as f:
            f.seek(512 + 492)
            (d / "fill.bin").write_bytes(bytes((100 - int.from_bytes(f.read(4), "little")) % 128 * 4096))
        subprocess.run([HERE / "sim", img, "put", d / "fill.bin", "/fill.bin"], check=True, stdout=subprocess.DEVNULL, env=ENV)
    subprocess.run(["cp", "--sparse=always", music["flac"], d / "two.img"], check=True)
    (d / "full.cfg").write_bytes(b"".join(filed([i // 2, 7, 5000, i + 1] + [0] * 123) for i in range(256)))  # the longest way through the places
    subprocess.run([HERE / "sim", d / "two.img", "put", wrapped, "/Books/B wrapped.txt", d / "full.cfg", "/A02BOOKS.CFG"], check=True, stdout=subprocess.DEVNULL, env=ENV)
    (d / "script.txt").write_text("\n".join(sentence(random.Random(seed), WORDS[x].split(" "), 700) for x in ("zh", "ar", "th", "ru")))
    own = builtin(d, "system", (book, "Books/A book.txt"), (wrapped, "Books/B wrapped.txt"), (d / "script.txt", "Books/C script.txt"))
    itself = {"BUILTIN": own, "BUILTIN_WRITE": 0}  # what the player remembers is in there, and nothing on the card
    subprocess.run(["cp", music["mp3"], d / "script.img"], check=True)
    subprocess.run([HERE / "sim", d / "script.img", "put", d / "script.txt", "/Books/A book.txt"], check=True, stdout=subprocess.DEVNULL, env=ENV)
    subprocess.run(["cp", music["mp3"], d / "used.img"], check=True)
    (d / "none.cfg").write_bytes(bytes(256 * 512))
    subprocess.run([HERE / "sim", d / "used.img", "put", d / "none.cfg", "/A02BOOKS.CFG"], check=True, stdout=subprocess.DEVNULL, env=ENV)
    (d / "quiet.mp3").write_bytes(bytes(9))
    beside = card(d, "beside", [(d / "quiet.mp3", f"/Artist {i:02}/Album {j}/1.mp3") for i in range(30) for j in range(3)] + [(book, "/Books/A book.txt")], 300, 8)
    menu = Menu()
    fly = do("next", 30, 90) + "wait:1500," + do("prev", 30, 90) + "wait:1500,"
    tour = "".join((do("next", 8, 150), menu("Chapters"), "wait:3500,", do("down", 9, 90), do("play", wait=300), menu("Colors"), do("play", 7, 300), "back,wait:300,", menu("Size"), do("play", 3, 700), "back,wait:300,", menu("Font"), "back,wait:300,",
        menu("Bookmarks"), do("play", wait=300), menu("Go to"), do("down", 12, 90), do("next", 9, 90), do("m", 5, 90), do("play", wait=300), fly, do("next", 5, 2000), menu("Bookmarks"), do("down", 2, 1500), do("play", wait=300),
        menu("Brightness"), do("play", 3), "back,wait:800,", menu("Auto turn"), "back,wait:9000,", menu("Auto turn"), do("play", 6), "back,wait:300,", menu("Delete"), "back,wait:300,back,wait:300,", do("next", 3)))
    found = parse(pages("show", 0, book)[1])[1]
    far, last = next((i, "\u034f" + p[2][-1][4]) for i, p in enumerate(found) if i > 1 and len(p[2]) == FULL[0] and re.fullmatch("[A-Za-z ]+", p[2][-1][4]))  # that sign tells the direction of a line
    slow, late = {"DRAW": 14000, "SECTOR": 4000, "WRITE": 60000, "GAPLOG": 1}, re.sub("expect:text=[^,]*,", "", tour)  # what is to be seen comes later then
    looks = Menu()
    other, later = Menu(), Menu()  # it begins at the top again when the book is opened the next time
    jobs = {
        "the letters of the player for a book: in all sizes, and the next time, too": (one, LIST + "play,wait:600," + other("Font") + "expect:text=Sans$,back,wait:300," + do("next", 3) + other("Size") + "expect:text=Large$,back,wait:300,"
            + do("next", 3) + "wait:2500,back,wait:900,play,wait:1500," + do("prev", 2) + later("Size") + "expect:text=Small$,expect:text=Sans$,back,wait:300," + do("next", 3) + later("Font") + "expect:text=Serif$,expect:text=Small$,", {"REDRAW": 1}),
        "every screen, drawn in parts as in one": (one, LIST + "play,wait:600," + tour, {"REDRAW": 1}),
        "the same without a card": ("none", LIST + "play,wait:600," + tour, {"REDRAW": 1, **itself}),
        "the same with a book of broken lines": (one, LIST + "down,wait:200,play,wait:600," + tour, {"REDRAW": 1}),
        "which button opens the menu: told on the title page, and nowhere else": (one, LIST + "play,wait:600,expect:text=\u034fSomebody$,expect:text=Menu$,wait:2500,next,wait:300,expect:notext=Menu$,prev,wait:300,"
                                                + "expect:text=Menu$," + do("next", far, 400) + f"wait:2500,back,wait:900,play,wait:900,expect:notext=Menu$,expect:text={last}$,", {"REDRAW": 1}),
        "a leaf is turned, and nobody waits for it: five quick presses are five pages": (one, LIST + "play,wait:600,next,wait:600," + foot(2) + do("next", 5, 60) + "wait:600," + foot(7) + do("prev", 3, 60)
                                                + "wait:600," + foot(4) + "next,wait:40,play,wait:300,expect:text=Go to$,back,wait:600," + foot(5), {"DRAW": 700}),
        "names of 230 letters and of other scripts": (one, LIST + do("down", 2) + "play,wait:600,expect:screen=12,play,wait:300,expect:text=Go to$,back,wait:300,back,wait:500,down,wait:200,play,wait:600,expect:screen=12,play,wait:300,expect:text=Go to$,", {"REDRAW": 1}),
        "no place to keep anything, and it says so once": ("none", LIST + "play,wait:600,next,wait:2500,expect:text=Insert an SD card$,wait:7000,next,wait:2500,expect:notext=Insert an SD card$,"
                                                + "back,wait:500,play,wait:700,next,wait:2500,expect:notext=Insert an SD card$,", {"BUILTIN": own, "REDRAW": 1}),
        "..once it stood long enough to be read": ("none", LIST + "play,wait:600,next,wait:1700,expect:text=Insert an SD card$,forget,next,wait:300,expect:notext=Insert an SD card$,wait:1700,expect:text=Insert an SD card$,"
                                                  "wait:2500,forget,next,wait:2500,expect:notext=Insert an SD card$,", {"BUILTIN": own}),
        "..or when the book is left, and never again": ("none", LIST + "play,wait:600,next,wait:300,forget,back,wait:300,expect:text=Insert an SD card$,wait:2500,forget,play,wait:600,next,wait:2500,back,wait:600,expect:notext=Insert an SD card$,",
                                                        {"BUILTIN": own}),
        "..but not to somebody who only looks around": ("none", LIST + "play,wait:600," + looks("Go to") + "back,wait:300," + looks("Chapters") + "back,wait:300,back,wait:300," + looks("Bookmarks")
                                                        + "back,wait:300,back,wait:2500,back,wait:600,expect:notext=Insert an SD card$,", {"BUILTIN": own}),
        "the card is pulled out while reading from it": (one, LIST + "play,wait:600,next,wait:300,cardout,wait:300," + do("next", 30, 300) + "wait:3000,cardin,wait:4000,expect:light,", {}),
        "the card comes and goes, the book is the player's own": ("none", LIST + "play,wait:600,next,wait:2500,cardout,wait:1500,next,wait:2500,expect:screen=12,cardin,wait:2500,next,wait:2500,expect:screen=12,expect:notext=Insert an SD card$,", itself),
        "a card that comes while the book asks something: the light stays on": (one, "wait:3500,cardout,wait:4000," + way(120) + "play,wait:600," + Menu()("Delete") + "expect:screen=9,cardin,until:text=Card ready$,wait:2000,expect:light,", itself),
        "a card that fails now and then": (one, LIST + "play,wait:600,err:9," + do("next", 40, 300) + "err:0,wait:500,next,wait:900,", {}),
        "deleting a book": (one, LIST + do("down", 2) + "play,wait:600," + Menu()("Delete") + "expect:text=Are you sure?$,play,wait:300,expect:text=Delete$,play,wait:300,down,wait:200,play,wait:3500,expect:text=xx," + "down,wait:900,expect:notext=xx," * 2 + "down,wait:900,expect:text=xx,", {}),
        "one that can only be read has no Delete": ("none", LIST + "play,wait:600,play,wait:300,m,wait:300,expect:text=Brightness$,expect:notext=Delete,", {"BUILTIN": own}),
        "deleting one of the player's own": ("none", LIST + "play,wait:600," + Menu()("Delete") + "down,wait:200,play,wait:1500,expect:text=B wrapped$,down,wait:900,expect:text=C script$,down,wait:900,expect:text=B wrapped$,", itself),
        "the screen stays on for a page, not for the night": (one, LIST + "play,wait:600,wait:70000,expect:light,next,wait:60000,expect:light,wait:120000,expect:dark,next,wait:300,expect:light,", {}),
        "pages turn by themselves, and stop at night": (one, LIST + "play,wait:600," + Menu()("Auto turn") + "expect:text=6 s$,back,wait:900000,expect:light,wait:900000,expect:dark,", {}),
        "holding the power button and changing one's mind": (one, LIST + "play,wait:600,power,wait:900,back,wait:600,next,wait:300,expect:screen=12,", {"REDRAW": 1}),
        "up and down in the options, slowly and fast": (one, LIST + "play,wait:600,play,wait:600,rand:150,wait:2500,", {"REDRAW": 1, "CARD": 0, "KEYS": "3,4", "SEED": seed}),
        "a song goes on": (music["mp3"], SONG + tour + "expect:speaker,gaps:0,", {}),
        "a song goes on, with letters from the font file": (d / "script.img", SONG + do("next", 40, 400) + do("prev", 12, 90) + "wait:900,play,wait:500,down,wait:300,down,wait:300,play,wait:300,play,wait:900,play,wait:500,play,wait:900,back,wait:300,back,wait:300,"
                                                             + do("next", 9, 700) + "expect:screen=12,expect:speaker,gaps:0,", {"SYSTEM": font(d / "font.img")}),
        "a song goes on, slow card and screen": (music["mp3"], SONG + late, slow),
        "Now playing over the shelf, and back: its title is still there": (music["mp3"], SONG + "back,wait:900,playflag:1300,wait:2400,back,wait:900,expect:text=Books$,wait:4000,", {"REDRAW": 1}),
        "a FLAC song goes on": (music["flac"], SONG + tour + "expect:speaker,gaps:0,", {}),
        "a FLAC song goes on, slow card and screen": (music["flac"], SONG + late, slow),
        "an Ogg song goes on, slow card and screen": (music["ogg"], SONG + late, slow),
        "short FLAC songs one after the other, slow card and screen": (music["short"], SONG + do("next", 9, 4000) + "expect:speaker,gaps:0,", slow),
        "a FLAC song goes on while the shelf looks into the books": (d / "two.img", SONG + do("next", 3, 900) + "back,wait:900," + do("down", 25, 900) + do("m", 9, 610) + "expect:speaker,gaps:0,", {}),
        "the card stops for a fifth of a second": (d / "used.img", SONG + late, {"STALL": 200, "GAPLOG": 1}),
        "the card stops for a while when the file for the places is made": (music["mp3"], SONG + late, {"STALL": 150, "GAPLOG": 1}),
    }
    for ms in 20, 200, 500, 900:
        jobs[f"Play {ms} ms after Books was chosen counts, though thirty folders beside are still read"] = (
            beside, LIST.removesuffix("wait:720,expect:screen=12,") + f"wait:{ms},play,wait:6000,expect:app={APP['books']},", {"SECTOR": 3000})
    for i in range(4):
        jobs[f"any key at any time {i}"] = (one, LIST + do("down", i) + "play,wait:600,rand:500,wait:3000,", {"REDRAW": 1, "EVENTS": 1, "SEED": seed * 10 + i, **itself, "BUILTIN_WRITE": i * 7 % 21})
        jobs[f"any key in the reader {i}"] = (one, LIST + do("down", i) + "play,wait:600,rand:500,wait:3000,", {"REDRAW": 1, "CARD": 0, "SEED": seed * 10 + i, "KEYS": "1,1,2,4,4,3,6,6,1,5"})
    return jobs


def one_system(job):
    d, n, (name, (img, steps, env)) = job
    if only and only not in name:
        return name, None
    copies = {}
    for store in {img, env.get("BUILTIN", "none")} - {"none"}:
        copies[store] = d / f"run{n}{store.suffix}"
        subprocess.run(["cp", "--sparse=always", store, copies[store]], check=True)
    bad = sim(copies.get(img, img), steps, **{**env, **({"BUILTIN": copies[env["BUILTIN"]]} if "BUILTIN" in env else {})})
    for f in copies.values():
        f.unlink()
    # switched off by the keys or by the empty battery: that is a clean end, too
    return name, "" if "EVENTS" in env and re.search(r"^(POWER OFF|REBOOT STOCK|RESTART)$", bad, re.M) else bad


only = os.environ.get("ONLY", "")
with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as d, ThreadPoolExecutor(JOBS) as pool:
    d = Path(d)
    if only == "whole":
        whole_books(d, pool)
        sys.exit(failed > 0)
    ENV["SYSTEM"] = str(our_letters(d / "system.img"))
    g = letters(d)
    books = d / "book.txt", d / "wrapped.txt"
    r = random.Random(seed)
    para = lambda lang="en": sentence(r, WORDS[lang].split(" "), r.randint(5, 120))
    books[0].write_text("# A book\nSomebody\n" + "\n".join((f"# {i // 40 + 1}. {sentence(r, WORDS['en'].split(' ')[:30], 4)}\n" if i % 40 == 0 else "") + para() for i in range(1600)))
    books[1].write_text("\n\n".join((f"\n\nCHAPTER {i // 30 + 1}.\n\nThe name of it\n\n" if i % 30 == 0 else "") + textwrap.fill(para(), 70) for i in range(300)))
    (d / "crowded").write_text("# All of it\n\n" + "\n".join(f"{'##' if i % 5 else '#'} {i + 1}. {sentence(r, WORDS['en'].split(' ')[:30], 3)}\n{sentence(r, WORDS['en'].split(' '), 6)}\n" for i in range(1700)))
    first = [pool.submit(readable), pool.submit(large, d), pool.submit(driver, "fuzz", "150x", seed, *books, *tongues(d, r)), pool.submit(driver, "crowded", d / "crowded"), pool.submit(driver, "trouble", books[1]), pool.submit(slow, d, *books), pool.submit(driver, "power", seed), pool.submit(driver, "places"), pool.submit(odd_files, d, g), pool.submit(names, d), pool.submit(power_cut, d, books[1]), pool.submit(in_itself, d, books[1]), pool.submit(busy, d, books[0]), pool.submit(on_air, d, books[0]), pool.submit(held, d, books[0]), pool.submit(on_shelf, d, *books), pool.submit(authors, d, books[0]), pool.submit(covered, d, books[0]), pool.submit(long_names, d, books[0]), pool.submit(file_names, d, books[0]), pool.submit(fails_once, d, books[0])] if not only else []
    jobs = [] if only == "pages" else [pool.submit(one_system, (d, n, j)) for n, j in enumerate(system(d, *books).items())]
    if not only or only == "pages":
        bad = [x for x in pool.map(compare, [(d, n, g) for n in range(3 * texts)]) if x]
        report(f"{texts} texts and {2 * texts} short ones that end anywhere: every page as it should be, none nearly empty, in both directions and from anywhere", f"{len(bad)} are wrong; the first: " + "\n".join(bad[:int(os.environ.get("SHOW", 1))]) if bad else "")
        report("title pages are among them", "" if len(titled) > texts // 8 else f"only {len(titled)}")
        bad = [x for x in pool.map(nothing_lost, [(d, n, g) for n in range(len(WORDS))]) if x]
        report("every letter is on one page, in all scripts", "; ".join(bad))
        report("verses with an empty line after each: no word is torn between two pages", verses(d))
        report("verses of one length in a book that was made for the player stay lines", each_a_line(d))
        report("w o r d s  set with spaces fill their lines", spaced(d))
        report("a space at the end of a paragraph is no part of its last line", open_ends(d))
        report("no line begins with what closes a word, and none with a syllable that is not spoken", ends_of_lines(d))
        report("a heading is on one page as a whole, with what belongs to it", headings(d))
        report("two headings in any order, the first one as long as it likes", "; ".join(x for x in pool.map(orders, [(d, size, g) for size in range(6)]) if x))
    for f, what in zip(first, ("all colours are easy to read", "books of 50 MB, a line of 10 MB", "", "", "", "it answers soon, also in a million spaces", "", "", "empty files, old encodings, files that are no text", "the names of chapters, their numbers first", "the card after every sector written", "the player keeps the place in itself, whenever a write fails",
                              "a song goes on while saving would take long, and the place is known after switching off", "the radio is recorded while somebody reads",
                              "a button held down is one press in a list, and turns many pages", "the shelf tells how long a book still takes, and begins with the one that was read last", "and who has written it", "over any cover, and in every theme, that can be read", "a title has two lines at most, and an author keeps the surname", "the name of a file says both", "one reading that fails changes nothing")):
        if what or f.result():
            report(what or "driver", f.result())
    for f in jobs:
        name, bad = f.result()
        if bad is not None:
            report(name, bad)
print("all passed" if not failed else f"{failed} FAILED")
sys.exit(failed > 0)
