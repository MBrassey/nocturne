"""How a book is divided into pages, once more: slowly, from the rules alone and with the whole text in memory. books_test.py compares
what os/src/books.c makes of the same text with this. The rules are in docs/dev/books.md."""
import bisect

SEG, BOTTOM, ROOM = 16384, 157, 118
NEARLY_EMPTY = 60  # a page that ends above this; on such a one a chapter follows
MEDIUM, LARGE, SMALL = range(3)
TEXT, CHAPTER, SECTION, PART, AUTHOR, RULE, QUIET = 0, 1, 2, 3, 4, 7, 11
END, GONE = "\n", "\ufeff"  # what ends a line; what is not to be seen
WEST = {0x80 + i: c for i, c in enumerate("€\x81‚ƒ„…†‡ˆ‰Š‹Œ\x8dŽ\x8f\x90‘’“”•–—˜™š›œ\x9džŸ")}
SURE = {"CHAP", "KAPI", "CAPI", "HOOF", "ROZD", "ГЛАВ"}  # what a chapter begins with..
MAYBE = {"PART", "BOOK", "PROL", "EPIL", "PREF", "INTR", "APPE", "TEIL", "BUCH", "VORW", "LIVR", "LIBR", "DEEL", "CAST", "ЧАСТ", "ПРОЛ", "ЭПИЛ"}  # ..or a sentence


def plain(c):
    """A character as the reader takes it: one kind of space, one end of a line"""
    if 0x80 <= ord(c) < 0xa0:
        c = WEST[ord(c)]
    if c in "\r\n\f\v\u2029":
        return END
    if c in "\t \u205f\u3000" or "\u2000" <= c <= "\u200a":
        return " "
    if c == "\u202f":
        return "\xa0"
    if c < " " or "\x7f" <= c < "\xa0" or "\u202a" <= c <= "\u202e" or "\u2060" <= c <= "\u206f" or "\ufe00" <= c <= "\ufe0f" or "\ud800" <= c <= "\udfff":
        return GONE
    return c


def decode(data, code, begin, end):
    """[(offset, character)...]; two characters that end one line are one"""
    out, o = [], begin
    while o < end:
        at = o
        if code == "utf-8":
            for n in (1, 2, 3, 4):
                try:
                    c = data[o:min(o + n, end)].decode("utf-8")
                    break
                except UnicodeDecodeError:
                    c = ""
            if len(c) == 1:
                o += n
            else:  # a letter of an older kind of text
                c, o = chr(data[o]), o + 1
        elif code in ("utf-16-le", "utf-16-be"):
            c = data[o:o + 2].decode(code, "surrogatepass")
            o += 2
            if "\ud800" <= c <= "\udbff" and o < end and "\udc00" <= data[o:o + 2].decode(code, "surrogatepass") <= "\udfff":
                c, o = data[at:at + 4].decode(code), o + 2
        else:
            c, o = data[o:o + 1].decode(code, "replace").replace("\ufffd", GONE), o + 1
        if c == "\r" and data[o:].startswith("\n".encode(code if code.startswith("utf-16") else "ascii"), 0, 2 if code.startswith("utf-16") else 1) and o < end:
            o += 2 if code.startswith("utf-16") else 1
        out.append((at, plain(c)))
    return out


def letter(c):
    return c.isascii() and c.isalpha() or "\xc0" <= c < "\u0590" and c not in "×÷" or "\u1e00" <= c < "\u2000"


def vowel(c):
    c = chr(ord(c) | 32)
    return c in "aeiouy" or "\xe0" <= c <= "\xff" and c not in "çðñþ"


def wide(c):
    return "\u2e80" <= c and not "\ufb00" <= c <= "\uff00" or "\u0e01" <= c <= "\u0e5a"


def dense(c):
    """Is it of a script without spaces between words?"""
    return wide(c) and not "\uac00" <= c <= "\ud7ff"


def never_first(c):
    return (c in "」』】〉》、。〃〄々ー" or "\u3008" <= c < "\u3016" and ord(c) & 1 or "\uff01" <= c <= "\uff0f" and c != "（" or "\uff1a" <= c <= "\uff1f"
            or "\u0e2f" <= c <= "\u0e4e" and not "\u0e40" <= c <= "\u0e44")


def never_last(c):
    return "\u3008" <= c < "\u3016" and not ord(c) & 1 or c == "（" or "\u0e40" <= c <= "\u0e44"


def leftward(c):
    return "\u0590" <= c < "\u0900" or "\ufb1d" <= c < "\ufefd"


class Book:
    def __init__(self, data, code, begin, end, wrap, spaced, marks, glyphs, size):
        """glyphs[character]: how wide it is in a text, and in a title; is it a capital, or no letter? The letter without accents; what is written for it"""
        self.at, self.c = zip(*decode(data, code, begin, end)) if end > begin else ((), ())
        self.begin, self.end, self.wrap, self.spaced, self.marks, self.glyphs, self.size = begin, end, wrap, spaced, marks, glyphs, size
        self.n = len(self.c)
        self.off = list(self.at) + [end]
        self.breaks = [i for i, c in enumerate(self.c) if c == END] + [self.n]
        self.chapters, self.known = [], {}

    def index(self, offset):
        return bisect.bisect_left(self.off, offset)

    def line_end(self, i):
        return self.breaks[bisect.bisect_left(self.breaks, i)]

    def goes_on(self, i):
        """Does the paragraph go on after the line that ends at i? Only if that was full, as the next word had no room, but not longer."""
        if not self.wrap:
            return False
        before = bisect.bisect_left(self.breaks, i)
        first = self.breaks[before - 1] + 1 if before else 0
        this, next_ = "".join(self.c[first:i]), "".join(self.c[i + 1:self.line_end(i + 1)]) if i + 1 < self.n else ""
        words = next_.split(" ")
        word = next((w for w in words if w), "")
        word = next((word[:i] for i, c in enumerate(word) if i and dense(c)), word)
        indented = lambda s: len(s) - len(s.lstrip(" "))
        if not word or indented(next_) > indented(this) or word in ("*", "-"):
            return False
        return len(this) + 1 + len(word) > self.wrap - self.wrap // 6 and len(this) < self.wrap + self.wrap // 4

    def line(self, i, limit, room, bold, heading):
        """One line, from character i on: (text, is it written to the left? the character after it, is the paragraph over?)"""
        dash = self.glyphs["-"][bold]
        seen, cuts, sounds = [], [], []  # what can be seen: (character, written, width). cuts: (kind, length, next, dash?). sounds: where each begins
        left = lambda: sum(1 if leftward(c) else -1 if letter(c) else 0 for c, _, w in seen if w) > 0
        width = lambda n: sum(w for _, _, w in seen[:n])
        over = False
        while True:
            c = self.c[i] if i < self.n else END
            last = next((x for x, _, w in reversed(seen) if w), " ")  # an accent belongs to the letter before it
            if c == END and i < self.n and not heading and self.goes_on(i):
                c = "\u200b" if last == "-" or dense(last) else " "
            if i >= self.n or c == END or self.off[i] >= limit:
                over = True
                break
            if c == "\u2028" and seen:
                break
            here, i = i, i + 1
            if c in (GONE, "\u2028"):
                continue
            if c == " ":
                if last != " ":
                    j = i
                    while j < self.n and self.c[j] == " ":
                        j += 1
                    follows, then = self.c[j] if j < self.n else "", self.c[j + 1] if j + 1 < self.n else ""
                    clings = (then < "0" or not then) and follows != "" and follows in "»–—!?:;-"
                    if last != "«" and not clings:
                        cuts.append(["good", len(seen), i, False])
                    seen.append((" ", " ", self.glyphs[" "][bold]))
                if cuts and cuts[-1][0] == "good" and cuts[-1][1] == len(seen) - 1:
                    cuts[-1][2] = i
                continue
            if c in "\xad\u200b":
                if last != " " and (c != "\xad" or width(None) + dash <= room):
                    cuts.append(["good", len(seen), i, c == "\xad"])
                continue
            after = self.c[i] if i < self.n else ""
            if c == "_" and last != "_" and after != "_" and (not letter(last) or not after or not letter(after)):
                continue
            written, w = self.glyphs[c][4], self.glyphs[c][bold]
            both = letter(c) and letter(last)
            within = c == "h" and last in "cstp" or c == "c" and last == "s"
            if w and last != " " and not within:
                if (wide(c) or wide(last)) and not never_first(c) and not never_last(last):
                    cuts.append(["good", len(seen), here, False])
                if not both or width(None) + dash <= room:
                    cuts.append(["any", len(seen), here, both])
                word = next((n for n, x in enumerate(x for x, _, w in reversed(seen) if w) if not letter(x)), len(seen))
                if both and word > 3 and vowel(c) and not vowel(last) and width(sounds[-1][0]) + dash <= room:
                    cuts.append(["part", sounds[-1][0], sounds[-1][1], True])
            if width(None) + w > room or sum(len(t.encode()) for _, t, _ in seen) + len(written.encode()) > 112:
                best = lambda kind: next((x for x in reversed(cuts) if x[0] == kind and x[1]), None)
                good, part, any_ = best("good"), best("part"), best("any")
                if good:
                    cut = part if part and not heading and part[1] > good[1] and width(good[1]) * 5 < room * 2 else good
                elif part and width(part[1]) * 2 > room:
                    cut = part
                else:
                    cut = any_ or ["any", len(seen), here, False]
                _, n, i, d = cut
                return "".join(t for _, t, _ in seen[:n]) + "-" * d, left(), i, False
            if w and not within:
                sounds.append((len(seen), here))
            seen.append((c, written, w))
            if not w:
                continue
            if after != c and (c in "–—…" and last != " " or c in "-/" and (last >= "0" or last == "-")):
                cuts.append(["good", len(seen), i, False])
        if seen and seen[-1][0] == " " and cuts and cuts[-1][1] == len(seen) - 1 and cuts[-1][0] == "good":
            seen.pop()
        if not over:
            i += 1
        return "".join(t for _, t, _ in seen), left(), i, over

    def paragraph(self, i, limit):
        """From where a line ends to the next text: (that, how many lines ended, how far it is indented)"""
        lines = spaces = 0
        while i < self.n and self.off[i] < limit and self.c[i] in (END, " ", GONE):
            if self.c[i] == END:
                lines, spaces = lines + 1, 0
            spaces += self.c[i] == " "
            i += 1
        return i, lines, spaces

    def kind(self, i, lines, after):
        """What the paragraph at i is, and where its text begins"""
        end = self.line_end(i)
        s = "".join(self.c[i:end])
        level = len(s) - len(s.lstrip("#"))
        if 0 < level < 7 and s[level:level + 1] == " ":
            return (level, i + level + 1) if 0 < len(s[level + 1:].lstrip(" ")) < 100 else (TEXT, i)
        if all(c in " *-_=~#.·•" for c in s) and len(s) <= 1000:
            return RULE, end
        if self.marks or lines < 2 and not after and s[0] != "第" or len(s) > 64:
            return TEXT, i
        if s[0] == "第" and any(c in "章回卷节" for c in s[:9]) and not never_first(s[-1]):
            return CHAPTER, i
        nexts, e = [], end
        for _ in range(2):
            b, e = min(e + 1, self.n), self.line_end(min(e + 1, self.n))
            nexts.append(len("".join(self.c[b:e]).lstrip(" ")))
        capital = lambda c: letter(c) and self.glyphs[c][2]
        if lines > 1 and (nexts[0] == 0 or nexts[0] < 64 and nexts[1] == 0):
            second = s.split(" ", 1)[1][:1] if " " in s else ""
            begins = "".join(self.glyphs[c][3] if c not in (GONE, "\u2028") else "" for c in s[:4])
            if begins in SURE or begins in MAYBE and not "a" <= second <= "z":
                return CHAPTER, i
            if any(capital(c) or c in "0123456789" for c in s) and not any(letter(c) and not capital(c) for c in s) and lines > 2:
                return CHAPTER if len(s) < 9 else SECTION, i
        if after and nexts[0] == 0 and (lines < 2 or s[-1] not in ".,;:!?"):
            return PART, i
        return TEXT, i

    def page(self, i, limit, less=0):
        """The page from character i on, `less` lines shorter than it could be: ([(kind, indented so far, y, is it written to the left?
        text)], where the next one begins, how many lines more had room when the text ended, else 0, the chapters on it, does one begin at
        its top?)"""
        met = []
        page = self.fill(i, limit, less, met)
        title = self.title(met, page[1] < self.index(limit)) if self.off[i] == self.begin else None
        return self.title_page(*title, limit, page[3]) if title else page

    def title(self, met, full):
        """Is the first page one of its own? (where that ends, and where what is on it would end) or None. It is what stands before the
        first chapter if there are no more than four lines of text in it; or else a title with its author (####), if the text right
        below them has no room there. met: the paragraphs that begin on the page, also the one that had no room: (where, its kind, y,
        how many lines of text are above it)"""
        for i, k, y, text, closing in met[1:]:
            if k in (CHAPTER, SECTION) and text < 5 and not closing:
                return i, y
        for before, (i, k, y, text, _) in zip(met, met[1:]):
            if full and before[1] == AUTHOR and k == TEXT and not text:
                return i, y

    def title_page(self, end, low, limit, chapters):
        """The first paragraph as the name of a chapter, the others less bright. Three eighths of the free room are above it"""
        chapters = [c for c in chapters if c[0] < self.off[end]]
        rows, i, y = [], 0, (BOTTOM - low) * 3 // 8
        while i < end:
            p, _, _ = self.paragraph(i, limit)
            k, p = self.kind(p, 0, False)
            bold = not rows and k != RULE
            if bold:
                chapters = chapters or [(self.off[p], CHAPTER)]
            y += (15, 19, 14)[self.size] // 2 if y > 3 else 12 if bold else 0
            over = False
            while not over:
                if y + self.height(bold) + (45 if not rows else 0) > BOTTOM:
                    return rows, i, 0, chapters, False
                s, left, i, over = self.line(p, limit, ROOM, bold, True)
                rows.append((RULE, 0, y, 0, "* * *") if k == RULE else (CHAPTER if bold else QUIET, 0, y, int(left), s))
                y, p = y + (18 if bold else 15), i
        return rows, i, 0, chapters, False

    def fill(self, i, limit, less, met):
        """page(), but for title pages"""
        big = self.size == LARGE
        rows, after, pitch, chapters, begins = [], TEXT, (15, 19, 14)[self.size], [], False
        y = 3 if self.size == MEDIUM else 1
        while i < self.n and self.off[i] < limit:
            k, step, gap, indent, below, height, bold = TEXT, pitch, 0, 0, 0, self.height(big), big
            p = i
            if self.off[i] == self.begin or self.c[i] == END:
                p, lines, spaces = self.paragraph(i, limit)
                if p >= self.n or self.off[p] >= limit:
                    break
                first = self.off[i] == self.begin
                k, p = self.kind(p, 9 if first else lines, after in (CHAPTER, SECTION))
                empty = lines > 1 + self.spaced
                gap = step // 2 if k or empty else 7 if after else 0
                if not k and not empty and not after and (spaces or lines > 1 or not self.spaced) and self.c[p] != "\u2022":
                    indent = 10
                closing = self.end - self.off[p] < 40  # "The End"
                since = next((n for n, row in enumerate(reversed(rows)) if row[0]), len(rows))
                met.append((i, k, y, since + any(row[0] == TEXT for row in rows[:len(rows) - since]), closing))
                if k:
                    step, below, bold, height = 15, 0 if closing or k in (PART, RULE) else 45, False, self.height(False)
                if k in (CHAPTER, SECTION):
                    text = any(row[0] == TEXT for row in rows)
                    alone = not text and not self.marks and lines > 2  # below a title
                    text = text and after in (TEXT, RULE)  # several in a row stay together
                    if y > NEARLY_EMPTY and (text or alone) and not closing:
                        return rows, i, 0, chapters, begins
                    if not rows:
                        y, begins = y + 12, not closing
                    gap = 16 if text else gap
                    step, bold, height = 18, True, self.height(True)
                    if self.marks or not after:
                        chapters.append((self.off[p], k))
            while True:
                since = next((n for n, row in enumerate(reversed(rows)) if row[0]), len(rows))  # lines of text below the last heading
                above = any(row[0] == TEXT for row in rows[:len(rows) - since])
                shorter = less * pitch if k == TEXT and since + above > 1 else 0  # but it keeps two of them, or one if there is text above
                if not rows:
                    gap = 0
                elif y + gap + height + below > BOTTOM - shorter:
                    return rows, i, 0, chapters, begins
                s, left, p, over = self.line(p, limit, ROOM - indent, bold, k != TEXT)
                if k == RULE:
                    s, left = "* * *", False
                rows.append((k, indent, y + gap, int(left), s))
                y += gap + step
                gap = indent = below = 0
                i = p
                if over:
                    break
            after = k
        return rows, min(self.index(limit), self.n), (BOTTOM - y) // pitch, chapters, begins

    def height(self, bold):
        return self.glyphs["height", bold]

    def anchor(self, k):
        """Where segment k begins: after the first paragraph that has more than 250 letters up to its end, counted from the mark, a # or 第
        (they make a heading) or an empty line. If there is none in 4 KB: after the one that has most; the end of a word in a long one counts as 50"""
        o = self.begin + k * SEG
        if k == 0:
            return 0
        if o + 6144 > self.end:
            return self.n
        first, ends, letters = self.index(o), [], 0
        for i in range(first, self.index(o + 4096)):
            c = self.c[i]
            if c == END and not self.goes_on(i):
                ends.append((letters, i))
            if c == " " and letters > 250:
                ends.append((50, i + 1))
            if c in "#第" or c == END and i > first and self.c[i - 1] == END:
                letters = 0
            letters += c not in (" ", END, GONE)
        enough = [i for letters, i in ends if letters > 250] or [i for letters, i in ends if letters == max(ends)[0]] or [first]
        return enough[0]

    def lay(self, begin, end, less):
        """The pages between two anchors; less: {page: so many lines are left to the next one}. Also on which one the last chapter begins,
        and how much room is left on the last one"""
        pages, i, chapter, room = [], begin, 0, 0
        while i < end:
            job = i, self.off[end], less.get(len(pages), 0)
            if job not in self.known:
                self.known[job] = self.page(*job)
            rows, to, room, chapters, begins = self.known[job]
            assert to > i
            chapter = len(pages) if begins else chapter
            self.chapters += [c for c in chapters if not self.chapters or c[0] > self.chapters[-1][0]]
            pages.append((self.off[i], self.off[to], rows))
            i = to
        return pages, chapter, room

    def segment(self, begin, end):
        """The pages between two anchors as they are shown. If the last one has room for more than two lines, those before it, back to
        the beginning of a chapter, give it some: one line each as long as there are enough of them"""
        pages, chapter, room = self.lay(begin, end, {})
        last = len(pages) - 1
        givers = list(range(chapter, last))
        if room <= 2 or not givers:
            return pages
        givers = givers[-(room - 2):]
        each = room // (len(givers) + 1)
        while True:
            pages, _, room = self.lay(begin, end, dict.fromkeys(givers, each))
            if room <= 4 or not givers:
                return pages  # full enough, or it cannot be helped
            if len(pages) - 1 > last:
                givers.pop(0)
            elif each < 4:
                each += 1
            else:
                return pages

    def pages(self):
        out, k, end = [], 1, 0
        while k == 1 or end < self.n:
            begin, end = end, self.anchor(k)
            out += self.segment(begin, end)
            k += 1
        return out
