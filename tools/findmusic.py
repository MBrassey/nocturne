#!/usr/bin/env python3
"""What the player's Find music has to know of a large collection, made by the computer: the same files that the player makes itself, byte for
byte (docs/dev/library.md, "Large collections"). For 200,000 songs that takes the player a quarter of an hour or more.

  findmusic.py CARD     the card, or a folder that is to become one"""
import errno
import os
import shutil
import struct
import sys
import unicodedata
from pathlib import Path

FORMAT = 1  # as in os/src/bigtabs.h: whoever changes one of these files counts it up
NOTES = "A02OS.SNG"
WALKS = "A02OS.WK1", "A02OS.WK2"  # they take turns: the newest one that is complete is in use
LISTS = "A02OS.LS1", "A02OS.LS2", "A02OS.LS3"
MARK = b"NOC" + bytes([FORMAT])
ALL = 0xFFFFFFFF

# ---------- names in order: name_key() in os/src/library.c ----------

# g_plain() in os/src/glyphs.c, the capital of each letter without its accents: from this letter on so many (*) become that one, or those that
# follow it (+); with : only every other one
PLAIN = """c0*6=41 c6=7f c7:+2=43 c8:*2=45 cb=45 cc*4=49 d0=8b d1+2=4e d3*4=4f d8=81 d9*4=55 dd=59 de=89 e0*6=41 e6=7f e7:+2=43 e8:*2=45 eb=45 ec*4=49 f0=8b
f1+2=4e f3*4=4f f8=81 f9*4=55 fd:*2=59 fe=89 100*6=41 106*8=43 10e*2=44 110*2=87 112*10=45 11c*6=47 123=122 124*2=48 127=126 128*9=49 133=132 134*2=4a
136*2=4b 139*6=4c 140=13f 141*2=85 143*6=4e 14b=14a 14c*6=4f 152*2=83 154*6=52 15a*8=53 162*4=54 167=166 168*12=55 174*2=57 176*3=59 179*6=5a 180=243
183:+2=182 188=187 18c=18b 192=191 195=1f6 199=198 19a=23d 19e=220 1a0*2=4f 1a3:+2=1a2 1a8=1a7 1ad=1ac 1af*2=55 1b4:+2=1b3 1b9=1b8 1bd=1bc 1bf=1f7
1c6=1c4 1c9=1c7 1cc=1ca 1cd*2=41 1cf*2=49 1d1*2=4f 1d3*10=55 1dd=18e 1df:+9=1de 1f3=1f1 1f5=1f4 1f9:+16=1f8 218*2=53 21a*2=54 21d:+2=21c 223:+9=222
23a=2c65 23c=23b 23e=2c66 242=241 247:+5=246 253=181 254=186 256+2=189 259=18f 25b=190 260=193 263=194 268=197 269=196 26b=2c62 26f=19c 272=19d
275=19f 27d=2c64 280=1a6 283=1a9 288=1ae 289=244 28a+2=1b1 28c=245 292=1b7 37b+3=3fd 386=391 388=395 389=397 38a=399 38b=81 38c=39f 38d=85 38e=3a5
38f=3a9 3aa=399 3ab=3a5 3ac=391 3ad=395 3ae=397 3af=399 3b1+17=391 3c2*2=3a3 3c4+6=3a4 3ca=399 3cb:*2=3a5 3cc=39f 3ce=3a9 3d9:+12=3d8 3f2=3f9 3f8=3f7
3fb=3fa 400*2=415 403=413 40c=41a 40d=418 40e=423 419=418 430:+16=410 431:+4=411 439=418 43b:+11=41b 450*2=415 452:+5=402 453=413 455:+4=405 45c=41a
45d=418 45e=423 45f=40f 461:+17=460 48b:+27=48a 4c2:+7=4c1 4cf=4c0 4d1:+34=4d0 561+38=531 1d7d=2c63 1e01:+75=1e00 1ea0*24=41 1eb8*16=45 1ec8*4=49
1ecc*24=4f 1ee4*14=55 1ef2*8=59 1f00+8=1f08 1f10+6=1f18 1f20+8=1f28 1f30+8=1f38 1f40+6=1f48 1f51:+4=1f59 1f60+8=1f68 1f70+2=1fba 1f72+4=1fc8
1f76+2=1fda 1f78+2=1ff8 1f7a+2=1fea 1f7c+2=1ffa 1f80+8=1f88 1f90+8=1f98 1fa0+8=1fa8 1fb0+2=1fb8 1fb3=1fbc 1fcc=1fc3 1fd0+2=1fd8 1fe0+2=1fe8 1fe5=1fec
1ff3=1ffc 214e=2132 2170+16=2160 2184=2183 24d0+26=24b6 2c30+47=2c00 2c61=2c60 2c68:+3=2c67 2c76=2c75 2c81:+50=2c80 2d00+38=10a0 ff41+26=ff21"""


def plain(text):
    letters = {}
    for item in text.split():
        first, to = item.split("=")
        up, first = "+" in first, first.replace("+", "*")
        first, _, many = first.partition("*")
        step = 1 + (first[-1] == ":")
        for i in range(0, int(many or 1) * step, step):
            letters[int(first.strip(":"), 16) + i] = int(to, 16) + i * up
    return letters


CAPITAL = {**plain(PLAIN), **{c: c - 32 for c in [*range(ord("a"), ord("z") + 1), *range(0xFF41, 0xFF5B)]}}


def next_letter(s, i):
    """g_letter(): the character at s[i], and where the next one is; 0 at the end, 0xfffd for what is none"""
    c = s[i] if i < len(s) else 0
    if c < 0x80:
        return CAPITAL.get(c, c), i + (c != 0)
    i, more = i + 1, 0x40
    while c & more:
        n = s[i] if i < len(s) else 0
        if n & 0xC0 != 0x80 or more > 0x10000:
            return (0xFFFD if n else 0), i
        c, i, more = c << 6 | n & 0x3F, i + 1, more << 5
    c &= more - 1
    if c < 0x80 or c < more >> 5 or 0xD800 <= c < 0xE000 or c > 0x10FFFF:
        c = 0xFFFD
    return CAPITAL.get(c, c), i


KEY = 80


def key(s, known={}):
    """The bytes of a name that put it in its place, and zeros"""
    if s in known:
        return known[s]
    out, i, number, gap = bytearray(), 0, -1, 0
    while len(out) < KEY - 5:
        c, i = next_letter(s, i)
        if not c:
            break
        if c in (0x27, 0x2019) or 0x300 <= c < 0x370:
            continue
        if 0x7F <= c < 0x7F + 14:
            c = b"AOOLDTD"[(c - 0x7F) // 2]
        if c == 0xDF:
            c = 0x53
        digit, far = 0x30 <= c < 0x3A, 0xC0 <= c < 0x2000 or 0x3040 <= c < 0xFD00
        if not digit:
            number = -1
            if not far and not 0x41 <= c < 0x5B:
                gap = len(out) > 0
                continue
        if number >= 0:
            out[number] += 1
        else:
            if c == 0x30 and i < len(s) and 0x30 <= s[i] < 0x3A:
                continue
            if gap:
                out.append(0x20)
            gap = 0
            if digit:
                number = len(out)
                out.append(0x22)
        if 0x390 <= c < 0x390 + 160:
            c -= 0x390 - 0x5B
        elif far:
            out += bytes((0xFF, c >> 8 & 0xFF))
        out.append(c & 0xFF)
    out = bytes(out.ljust(KEY, b"\0"))
    if out[:4] == b"THE " and out[4]:
        out = out[4:] + out[-4:]
    if not out[0]:
        out = s[:KEY - 1].ljust(KEY, b"\0")
    if len(known) > 200000:
        known.clear()
    known[s] = out
    return out


def check(b, h=FORMAT):
    """check() in os/src/bigtabs.h"""
    for c in b:
        h = (h ^ c) * 16777619 & ALL
    return h


def total(b):
    """name_sum() in os/src/library.c"""
    return check(b, 2166136261)


# ---------- what a song is called: os/src/libtags.h and os/src/tags.c ----------

ARTIST, ALBUM, GENRE, TITLE, BAND, TRACK, DISC, GENRE_NUMBER = range(8)
NAME, LONGEST = 80, 256
LATIN, UTF16, UTF16BE, UTF8 = range(4)
GENRES = """Blues,Classic Rock,Country,Dance,Disco,Funk,Grunge,Hip-Hop,Jazz,Metal,New Age,Oldies,Other,Pop,R&B,Rap,Reggae,Rock,Techno,Industrial,Alternative,
Ska,Death Metal,Pranks,Soundtrack,Euro-Techno,Ambient,Trip-Hop,Vocal,Jazz & Funk,Fusion,Trance,Classical,Instrumental,Acid,House,Game,Sound Clip,Gospel,Noise,
Alternative Rock,Bass,Soul,Punk,Space,Meditative,Instrumental Pop,Instrumental Rock,Ethnic,Gothic,Darkwave,Techno-Industrial,Electronic,Pop-Folk,Eurodance,Dream,
Southern Rock,Comedy,Cult,Gangsta,Top 40,Christian Rap,Pop & Funk,Jungle,Native American,Cabaret,New Wave,Psychedelic,Rave,Showtunes,Trailer,Lo-Fi,Tribal,
Acid Punk,Acid Jazz,Polka,Retro,Musical,Rock & Roll,Hard Rock""".replace("\n", "").encode().split(b",")
FIELDS = ((TITLE, "TIT2 TT2 INAM TITLE"), (ARTIST, "TPE1 TP1 IART ARTIST"), (ALBUM, "TALB TAL IALB IPRD ALBUM ALBUMTITLE"), (GENRE, "TCON TCO IGEN IGNR GENRE"),
          (GENRE_NUMBER, "GNRE"), (BAND, "TPE2 TP2 AART ALBUMARTIST"), (TRACK, "TRCK TRK TRKN ITRK IPRT TRACK TRACKNUMBER"), (DISC, "TPOS TPA DISK DISC DISCNUMBER PARTOFSET"))


def letters_sum(b):
    h, m = 0, 1
    for c in b:
        if c > 32:
            m = m * 0x9E3779B7 & ALL
            h += (c & 31) * m
    return (h & ALL) >> 19


FIELD = {}
for field_, names_ in FIELDS:
    for name_ in names_.split():
        FIELD.setdefault(letters_sum(name_.encode()), field_)


def field(b):
    return FIELD.get(letters_sum(b), -1)


def add_letter(out, cap, c):
    more = 0 if c < 0x80 else 1 if c < 0x800 else 2 if c < 0x10000 else 3
    if len(out) + more + 1 < cap:
        if not more:
            out.append(max(c, 32))
        else:
            out.append((0xFF00 >> (more + 1) | c >> 6 * more) & 0xFF)
            out.extend(0x80 | c >> 6 * i & 63 for i in range(more - 1, -1, -1))


def text_of(cap, how, b):
    """A text as the first byte of an ID3 text says it is written, in UTF-8"""
    out = bytearray()
    if how in (UTF16, UTF16BE):
        big = how == UTF16BE
        if b[:2] in (b"\xff\xfe", b"\xfe\xff"):
            big, b = b[0] == 0xFE, b[2:]
        first = 0
        for (c,) in struct.iter_unpack(">H" if big else "<H", b[:len(b) & ~1]):
            if not c:
                break
            if c >> 10 == 0xD800 >> 10:
                first = c
                continue
            if c >> 10 == 0xDC00 >> 10:
                c = 0x10000 + ((first & 0x3FF) << 10 | c & 0x3FF)
            add_letter(out, cap, c)
    elif how == UTF8:  # what cannot be that is Latin-1
        i, n = 0, len(b)
        while i < n and b[i]:
            c = b[i]
            k = 4 if c >= 0xF0 else 3 if c >= 0xE0 else 2 if c >= 0xC0 else 1
            if c >= 0x80 and (k == 1 or (i + 1 < n and b[i + 1] >> 6 != 2)):
                add_letter(out, cap, c)
                i += 1
                continue
            if len(out) + k >= cap or i + k > n:
                break
            out += b[i:i + k]
            i += k
    elif how == LATIN:
        for c in b:
            if not c:
                break
            add_letter(out, cap, c)
    return bytes(out).partition(b"\0")[0]


def size7(b):
    return (b[0] & 127) << 21 | (b[1] & 127) << 14 | (b[2] & 127) << 7 | b[3] & 127


class Names:
    """read_names(): what is in the file. `f` is open, and has so many bytes. It is read as the player reads it, through a window of 2 KB that is moved
    200 times at most: so a file with endless loops ends in the same place"""
    ROOM = 2048

    def __init__(self, f, size):
        self.f, self.names, self.number = f, [b""] * 5, [0, 0, 0]
        self.window, self.start, self.have, self.reads = bytearray(), 0, 0, 200
        self.size = all_ = self.page_end = min(size, ALL)
        self.pos = start = 0
        while True:
            self.pos = self.id3(start)
            if self.pos == start or self.names[TITLE]:
                break
            start = self.pos
        if self.names[TITLE]:
            return
        kind, then = self.word(), self.word()
        if kind == 0x43614C66:  # fLaC
            self.pos = start + 4
            self.flac()
        elif kind == 0x5367674F:  # OggS
            self.pos = self.page_end = start
            self.skip(1)
            self.skip(self.page_end - self.pos + 7 & ALL)
            self.vorbis()
        elif kind == 0x46464952:  # RIFF
            self.riff()
        elif then == 0x70797466:  # ftyp
            self.pos = start
            self.mpeg4()
        elif kind == 0x75B22630:
            self.asf()
        self.page_end = self.size = all_
        if not self.names[TITLE]:
            self.tail()

    def at(self, o, n):
        """excerpt_at(): where in the window they are; None = they are not there"""
        if o >= self.size or n > self.size - o:
            return None
        if o < self.start or o + n > self.start + self.have:
            self.start, self.have = o & ~1023, 0
            self.reads -= 1
            if self.reads < 0:
                return None
            try:
                self.f.seek(self.start)
                self.window = bytearray(self.f.read(self.ROOM))
            except OSError:  # a place that nobody can read: the song is called as far as that is known, and for the rest as its file is
                self.window = bytearray()
            self.have = len(self.window)
            if o + n > self.start + self.have:
                return None
        return o - self.start

    def bytes_at(self, o, n):
        p = self.at(o, n)
        return None if p is None else bytes(self.window[p:p + n])

    def put(self, f, b, how):
        if f < 0:
            return
        s = text_of(NAME, how, b).strip(b" ")
        i = begin = s[:1] == b"("
        while i < len(s) and 0x30 <= s[i] < 0x3A:
            i += 1
        v = int(s[begin:i] or b"0") & ALL
        if f >= TRACK:
            self.number[f - TRACK] = self.number[f - TRACK] or v & 0xFFFF
            return
        if f == GENRE and i > begin:
            i += s[i:i + 1] == b")"
            if s[i:i + 1] in (b"", b"("):
                self.genre(v)
                return
            if s[i - 1] == 0x29:
                s = s[i:]
        if s and not self.names[f]:
            self.names[f] = s

    def genre(self, n):
        if n < len(GENRES):
            self.put(GENRE, GENRES[n], UTF8)

    def id3(self, o):
        """id3_tag(): returns where it ends"""
        head = self.bytes_at(o, 10)
        if not head or head[:3] != b"ID3":
            return o
        whole, v, flags = self.size, head[3], head[5]
        step, at = 6 if v == 2 else 10, o + 10
        o = at + size7(head[6:]) & ALL
        self.size = 0 if v < 2 or v > 4 else min(o, whole)
        if flags & 0x80 and v < 4:
            p = self.at(at, 1)
            if p is not None:
                self.squeeze(p, self.have - p)
                self.size = min(self.size, self.start + self.have)
        if flags & 0x40 and v > 2:
            b = self.bytes_at(at, 4)
            if b:
                at = at + (size7(b) if v == 4 else int.from_bytes(b, "big") + 4) & ALL
        while True:
            b = self.bytes_at(at, step)
            if not b or not b[0]:
                break
            said = int.from_bytes(b[2:6], "big") & 0xFFFFFF if v == 2 else int.from_bytes(b[4:8], "big")
            n, bits = size7(b[4:]) if v == 4 else said, b[9] if v == 4 else 0
            at = at + step & ALL
            if said != n:
                if said & 0x80808080:
                    n = said
                else:
                    p = self.at(at + n & ALL, 1)
                    if p is not None and self.window[p] and not 0x41 <= self.window[p] <= 0x5A:
                        n = said
            if n > (self.size - at & ALL):
                break
            m = min(n, LONGEST)
            if b[0] == 0x54 and m:
                p = self.at(at, m)
                if p is not None:
                    if bits & 2:
                        m = self.squeeze(p, m, False)
                    if bits & 1 and m > 4:
                        p, m = p + 4, m - 4
                    self.put(field(b[:3 if v == 2 else 4]), bytes(self.window[p + 1:p + m]), self.window[p])
            at = at + n & ALL
        self.size = whole
        if flags & 0x80:
            self.have = 0
        if flags & 0x10:
            o = o + 10 & ALL
        return o

    def squeeze(self, p, n, shorter=True):
        """a zero behind each 0xff is taken out"""
        b = self.window[p:p + n]
        out = bytes(c for i, c in enumerate(b) if not i or c or b[i - 1] != 0xFF)
        self.window[p:p + len(out)] = out
        if shorter:
            self.have -= n - len(out)
        return len(out)

    def get(self, n):
        b = self.bytes_at(self.pos, n)
        self.pos = self.size if b is None else self.pos + n
        return b

    def word(self):
        return int.from_bytes(self.get(4) or b"", "little")

    def big(self):
        return int.from_bytes(self.get(4) or b"", "big")

    def half(self):
        return int.from_bytes(self.get(2) or b"", "little")

    def rest(self):
        return self.size - self.pos & ALL

    def skip(self, n):
        while n > (self.page_end - self.pos & ALL):
            n = n - (self.page_end - self.pos) & ALL
            self.pos = self.page_end
            b = self.get(27)
            if b is None:
                return
            sum_ = 0
            for _ in range(b[26]):
                b = self.get(1)
                if b is None:
                    break
                sum_ += b[0]
            self.page_end = self.pos + min(sum_, self.rest()) & ALL
        self.pos = self.pos + min(n, self.rest()) & ALL

    def text(self, f, n, how):
        b = self.bytes_at(self.pos, min(n, LONGEST, self.page_end - self.pos & ALL))
        if b is not None:
            self.put(f, b, how)

    def pairs(self, left, mark):
        while left and self.pos < self.size:
            left -= 1
            n, most = self.word(), 255
            if mark:
                most = min(n, most)
            else:
                self.word()
            b = self.bytes_at(self.pos, min(most, self.rest()))
            k = b.find(mark) + 1 if b is not None else 0
            if k:
                f = field(b[:k - 1])
                self.skip(k)
                n = n - k * bool(mark) & ALL
                self.text(f, n, UTF8)
            self.skip(n)

    def vorbis(self):
        self.skip(self.word())
        self.pairs(self.word(), 0x3D)

    def flac(self):
        while True:
            h = self.big()
            if h >> 24 & 127 == 4:
                self.vorbis()
            else:
                self.skip(h & 0xFFFFFF)
            if h >> 31 or self.pos >= self.size:
                break

    def mpeg4(self):
        while self.at(self.pos, 8) is not None:
            n = self.big() - 8 & ALL
            kind = self.get(4) or bytes(4)
            if n == 1 - 8 & ALL:
                self.word()
                self.skip(self.big() - 16 & ALL)
            elif kind == b"ilst":
                self.size = self.pos + min(n, self.rest()) & ALL
            elif kind == b"meta":
                if self.bytes_at(self.pos, 4) == bytes(4):
                    self.pos += 4
            elif kind not in (b"moov", b"udta"):
                f, then = field(kind), self.pos + min(n, self.rest()) & ALL
                if f >= 0:
                    self.skip(16)
                    if f < TRACK:
                        self.text(f, n - 16 & ALL, UTF8)
                    elif f == GENRE_NUMBER:
                        self.genre((self.half() >> 8) - 1 & ALL)
                    else:
                        self.number[f - TRACK] = self.big() & 0xFFFF
                self.pos = then

    def asf(self):
        self.pos = 16
        self.size = min(self.size, self.word())
        self.pos = 30
        while self.at(self.pos, 24) is not None:
            kind = self.word()
            self.skip(12)
            n = self.word() - 24 & ALL
            self.skip(4)
            then = self.pos + min(n, self.rest()) & ALL
            if kind == 0x75B22633:
                t, a = self.half(), self.half()
                self.skip(6)
                self.text(TITLE, t, UTF16)
                self.skip(t)
                self.text(ARTIST, a, UTF16)
            elif kind == 0xD2D0A440:
                left = self.half()
                while left and self.pos < then:
                    left -= 1
                    n = self.half()
                    most = min(n, 40)
                    b = self.bytes_at(self.pos, most)
                    f = field(b[6::2][:most // 2 - 3]) if b is not None and most > 6 else -1
                    self.skip(n)
                    kind, n = self.half(), self.half()
                    if not kind:
                        self.text(f, n, UTF16)
                    elif f >= TRACK:
                        b = self.bytes_at(self.pos, 2)
                        if b is not None:
                            self.number[f - TRACK] = int.from_bytes(b, "little")
                    self.skip(n)
            self.pos = then

    def riff(self):
        self.pos = 12
        while self.at(self.pos, 8) is not None:
            kind = self.get(4) or bytes(4)
            n, here = self.word(), self.pos
            if kind == b"LIST" and self.get(4) == b"INFO":
                continue
            self.pos = here
            if kind.replace(b"i", b"I").replace(b"d", b"D") == b"ID3 ":
                self.id3(self.pos)
            self.text(field(kind), n, UTF8)
            self.skip(n + (n & 1) & ALL)

    def tail(self):
        whole = end = self.size
        if self.bytes_at(whole - 128 & ALL, 3) is not None and self.bytes_at(whole - 128 & ALL, 128)[:3] == b"TAG":
            end = whole - 128
        self.pos = end - 32 & ALL
        if self.word() == 0x54455041 and self.word() == 0x58454741:  # APETAGEX
            self.word()
            self.pos = end - self.word() & ALL
            self.size = end - 32 & ALL
            self.pairs(1000, 0)
        self.size = whole
        if end < whole:
            b = self.bytes_at(end, 128)
            if b is not None:
                self.put(TITLE, b[3:33], UTF8)
                self.put(ARTIST, b[33:63], UTF8)
                self.put(ALBUM, b[63:93], UTF8)
                if not b[125] and not self.number[0]:
                    self.number[0] = b[126]
                self.genre(b[127])


def digits_first(s):
    """past_number() in os/src/library.c: "03 - " and "003 ", but "500 Miles" has none"""
    e = 0
    while e < 9 and 0x30 <= (s[e:e + 1] or b"\0")[0] < 0x3A:
        e += 1
    if not e or s[e:e + 1] != b" ":
        return s
    if s[e:e + 3] == b" - ":
        return s[e + 3:]
    return s[e + 1:] if e == 3 and s[:1] == b"0" else s


def pretty(s, cap):
    """pretty_name(): the name of a file without what is in front of it and behind it"""
    s = digits_first(s)
    n = s.rfind(b".")
    n = n if n > 0 else len(s)
    if n > cap - 1:
        n = cap - 1
        while n and s[n] & 0xC0 == 0x80:
            n -= 1
    return s[:n]


def look_into(f, size, file, folder):
    """names() in os/src/bigwalk.h: ([artist, album, genre, title, band], track, disc, whether the album has many artists)"""
    it = Names(f, size)
    folder = text_of(NAME, UTF8, folder[:NAME - 1])
    if not it.names[TITLE]:  # "07 Artist - Title.mp3" at best
        t = pretty(file, NAME)
        i = 0
        while t[:1] == b"0" and i < len(t) and t[i] < 0x41:
            i += 1
        t = t[i:] or t
        while True:  # each part in front of a " - " is offered as the artist: the first one that says something counts
            at = t.find(b" - ")
            if at < 0 or it.names[ARTIST]:
                break
            it.put(ARTIST, t[:at], UTF8)
            t = t[at + 3:]
        it.put(TITLE, t, UTF8)
    it.put(TITLE, file, UTF8)
    it.put(TRACK, file[:3], UTF8)
    if folder.upper() != b"MUSIC":
        it.put(ALBUM, folder, UTF8)
    it.put(ARTIST, it.names[BAND], UTF8)
    for f in (ARTIST, ALBUM, GENRE):
        it.put(f, b"Unknown", UTF8)
    n = it.names
    first = key(n[BAND])[:4]
    various = first in (b"VA\0\0", b"VARI")
    if n[BAND] and not various:  # whoever made the whole album stands for all of its songs, the other is the artist of this one
        n[BAND], n[ARTIST] = n[ARTIST], n[BAND]
    return n, it.number[0], it.number[1], various


# ---------- the three files: os/src/bigtabs.h ----------

ENDINGS = "MP3 WAV FLAC AAC M4A M4B MP4 OGG OGA WMA APE MP2 MP1 MPA".encode().split()  # kind_of() in os/src/player.c
ROOM = 1 << 20  # bytes that stay free
OTHERS = "PHOTOS VIDEOS BOOKS STYLE DCIM PICTURES MOVIES ANDROID LOST.DIR REC".encode().split()  # belongs() in os/src/library.c: at the top of a card
HIDDEN = (b"$RECYCLE.BIN", b"SYSTEM VOLUME INFORMATION")
DEEP = 12  # folders in folders
FEW = 2000  # songs: with no more than these the player knows all names in no time, and needs no files (LARGE_FROM in os/src/app.h)
FOLDER = 1 << 31
SECTOR = 512
TITLE_KEY, WORD = 28, 11


def same(a, b):
    """same_name(): without regard to capitals, but only of the letters from A to Z"""
    return a.upper() == b.upper()  # bytes.upper() knows no others


def is_song(path, name):
    """belongs() and entry(): does the player take this for a song?"""
    dot = name.rfind(b".")
    ending = name[dot + 1:].upper()
    inside = path[:6].upper() == b"/MUSIC" and path[6:7] in (b"", b"/")
    return dot > 0 and name[:1] != b"." and len(name) <= 255 and ending in ENDINGS and (inside or ending != b"MP4")


def is_folder(path, name):
    return (name[:1] != b"." and name.upper() not in HIDDEN and len(path) + len(name) <= 253 and
            (path != b"/" or name.upper() not in OTHERS))


def join(path, name):
    return path + name if path.endswith(b"/") else path + b"/" + name


class Folder:
    """One on this computer: what the player would see of it"""
    def __init__(self, where, path=b"/"):
        self.where, self.path = where, path

    def look(self):
        """[(name, size, when), ..] of its songs, and [Folder, ..], both in the order in which the storage has them"""
        songs, folders = [], []
        with os.scandir(self.where) as entries:
            for e in entries:
                name = os.fsencode(e.name if sys.platform != "darwin" else unicodedata.normalize("NFC", os.fsdecode(e.name)))  # as the card has it
                if e.is_dir(follow_symlinks=False):
                    if is_folder(self.path, name):
                        folders.append(Folder(e.path if isinstance(e.path, bytes) else os.fsencode(e.path), join(self.path, name)))
                elif is_song(self.path, name) and e.is_file():
                    it = e.stat()
                    songs.append((name, it.st_size, int(it.st_mtime)))
        return songs, folders

    def open(self, name):
        return open(os.path.join(os.fsencode(self.where), name), "rb")


def walk(folder, deep=0):
    """All folders with songs, in the order in which the player goes through them: first the songs of one, then what is in its folders"""
    songs, folders = folder.look()
    if songs:
        yield folder, songs
    if deep < DEEP:
        for f in folders:
            yield from walk(f, deep + 1)


def mark_of(path_sum, name, size, when):
    """What tells one song from another. Of the time only what is the same in every part of the world"""
    return check(struct.pack("<4I", total(name), path_sum, size & ALL, when // 60 % 15 << 8 | when % 60 // 2))


class Notes:
    """The notes, and the walk"""
    def __init__(self):
        self.notes, self.walk = (bytearray(MARK + struct.pack("<I", x)) for x in (1, 3))  # the first walk, * 2, and it is complete
        self.folder = self.path_sum = 0
        self.last = None  # the song before: its album and whose that is

    def note(self, mark, kind, number, folder, owner, *texts):
        text = b"".join(t + b"\0" for t in texts)
        text += bytes(-len(text) % 4)
        rest = struct.pack("<IHHI8s", mark, 24 + len(text) | kind, number, folder, owner) + text
        ref = len(self.notes) // 4
        self.notes += struct.pack("<I", check(rest)) + rest
        self.walk += struct.pack("<II", mark, ref | (kind & 2) << 30)
        return ref

    def enter(self, path):
        self.path_sum, self.last = total(path), None
        self.folder = self.note(self.path_sum, 2, 0, 0, bytes(8), path)
        self.name = path.rpartition(b"/")[2]

    def add(self, name, size, when, f):
        """A song in this folder, whose names are read from the file f"""
        names, track, disc, various = look_into(f, size, name, self.name)
        self.song(mark_of(self.path_sum, name, size, when), various, (disc & 15) << 12 | min(track, 4095),
                  [*(names[f] for f in (ARTIST, ALBUM, GENRE, TITLE, BAND)), name])

    def song(self, mark, various, number, texts):
        album = key(texts[ALBUM])
        if self.last and self.last[0] == album:  # beside the song before it an album is the same one, whoever plays it
            owner = self.last[1]
        else:
            k = key(texts[ARTIST])
            owner = bytes(8) if various else k[:4] + struct.pack(">I", check(k))
        self.last = album, owner
        self.note(mark, int(various), number, self.folder, owner, *texts)


def read_note(notes, ref):
    """(mark, kind, number, folder, owner, texts) of one, or None if there is none"""
    at = ref * 4
    if at < 8 or at + 24 > len(notes):
        return None
    sum_, mark, size, number, folder, owner = struct.unpack_from("<IIHHI8s", notes, at)
    end = at + (size & ~3)
    if size < 24 or end > len(notes) or check(notes[at + 4:end]) != sum_:
        return None
    return mark, size & 3, number, folder, owner, bytes(notes[at + 24:end]).split(b"\0")


def shared(a, words):
    """How many letters at the beginning of a word are those of another one before it: with no more than these typed, that one was found already"""
    most = 0
    for b in words:
        n = 0
        while n < WORD and a[n] == b[n]:
            n += 1
        most = max(most, n)
    return most


def words(k):
    """[(the first letters from the beginning of a word on, without what is no letter; how many are those of a word before), ..]"""
    end = k.find(0)
    k, at, found, out = k[:end] if end >= 0 else k, 0, [], []
    while at < len(k):
        w = bytes(c for c in k[at:] if c >= 0x30)[:WORD].ljust(WORD, b"\0")
        out.append((w, shared(w, found)))
        found.append(w)
        at = k.find(b" ", at) + 1 or len(k)
    return out


def groups(songs, n):
    """Songs in groups that have the same first n bytes: what the last three of these are, and the first song of each; behind them the end"""
    out, last = [], None
    for i, s in enumerate(songs):
        if s[:n] != last:
            last = s[:n]
            out.append(struct.pack(">II", int.from_bytes(s[n - 3:n], "big"), i))
    return out + [struct.pack(">II", ALL, len(songs))]


def lists(notes, walk, turn=1):
    """The tables, from the other two"""
    entries = list(struct.iter_unpack("<II", walk))[1:]
    sum_, live, paths = 0, [], []
    for i, (mark, ref) in enumerate(entries):
        sum_ = sum_ + check(struct.pack("<II", mark, ref)) & ALL
        if ref & FOLDER:
            paths.append(struct.pack(">II", mark, i + 1))
        else:
            live.append(ref)
    live.sort()
    seen = [read_note(notes, ref) for ref in live]
    spent = sum(struct.unpack_from("<H", notes, ref * 4 + 8)[0] & ~3 for ref in live)
    names, stretches = [set(), set(), set()], [[], [], []]
    titles = []
    before = [None] * 3
    for ref, (mark, kind, number, folder, owner, texts) in zip(live, seen):
        for f in (ARTIST, ALBUM, GENRE):
            k = bytes((f,)) + key(texts[f])[:KEY - 1] + (owner if f == ALBUM else bytes(8))
            if k != before[f]:
                before[f] = k
                names[f].add(k)
                stretches[f].append((ref, k))
        titles.append(key(texts[TITLE])[:TITLE_KEY] + struct.pack(">I", ref))
    tables, rank = {}, []
    tables["live"] = [struct.pack(">I", ref) for ref in live]
    tables["paths"] = sorted(paths)
    for f, name in enumerate(("artists", "albums", "genres")):
        order = sorted(names[f])
        tables[name] = [k.ljust(128, b"\0") for k in order]
        rank.append({k: i for i, k in enumerate(order)})
    titles.sort()
    tables["titles"] = titles
    title = {int.from_bytes(t[-4:], "big"): i for i, t in enumerate(titles)}
    by = [[], [], []]
    at, now = [0] * 3, [0] * 3
    for ref, note in zip(live, seen):
        for f in range(3):
            if at[f] < len(stretches[f]) and stretches[f][at[f]][0] == ref:
                now[f] = rank[f][stretches[f][at[f]][1]]
                at[f] += 1
        artist, album, genre = (n.to_bytes(3, "big") for n in now)
        end = struct.pack(">H", note[2]) + title[ref].to_bytes(3, "big")
        by[ARTIST].append(artist + album + end + bytes(5))
        by[ALBUM].append(album + end)
        by[GENRE].append(genre + artist + album + end + bytes(2))
    for b in by:
        b.sort()
    tables["by artist"], tables["by album"], tables["by genre"] = by
    tables["artist"] = groups(by[ARTIST], 3)
    tables["artist, album"] = groups(by[ARTIST], 6)
    tables["album"] = groups(by[ALBUM], 3)
    tables["genre"] = groups(by[GENRE], 3)
    tables["genre, artist"] = groups(by[GENRE], 6)
    tables["genre, artist, album"] = groups(by[GENRE], 9)
    can, found = bytearray(32), []
    for f, name in enumerate(("artists", "albums", "genres")):
        found += [bytes((f,)) + w + struct.pack(">I", i << 4 | n) for i, r in enumerate(tables[name]) for w, n in words(r[1:KEY])]
    for ref, note in zip(live, seen):
        found += [bytes((TITLE,)) + w + struct.pack(">I", ref << 4 | n) for w, n in words(key(note[5][TITLE]))]
    for w in found:
        can[w[1] >> 3] |= 1 << (w[1] & 7)
    found.sort()
    for f, name in enumerate(("in artists", "in albums", "in genres", "in titles")):
        tables[name] = [w for w in found if w[0] == f]
    # one behind the other, those that are sorted together without a gap
    out, where = bytearray(SECTOR), b""
    for name in ORDER:
        if name not in ("albums", "genres", "in albums", "in genres", "in titles"):
            out += bytes(-len(out) % SECTOR)
        where += struct.pack("<II", len(out) // 8, len(tables[name]))
        out += b"".join(tables[name])
    out += bytes(-len(out) % SECTOR)
    head = MARK + struct.pack("<7I", turn, len(live), len(paths), 1, sum_, len(notes), spent) + can + where
    out[:4 + len(head)] = struct.pack("<I", check(head)) + head
    return out


def tables_in(data):
    """The tables in a file, without what lies there from before; nothing if they are in the making"""
    size = 36 + 32 + 8 * len(ORDER)
    if len(data) < size or data[4:8] != MARK or struct.unpack_from("<I", data)[0] != check(data[4:size]):
        return b""
    at, n = struct.unpack_from("<II", data, size - 8)
    return data[:size] + bytes(SECTOR - size) + data[SECTOR:-(-(at * 8 + n * 16) // SECTOR) * SECTOR]


def walk_in(data):
    """The walk in a file, without what lies there from before; nothing if it is not complete"""
    if data[:4] != MARK or not data[4] & 1:
        return b""
    return data[:next((i for i in range(8, len(data) - 7, 8) if data[i + 4:i + 8] == bytes(4)), len(data))]


ORDER = ("live", "paths", "artists", "albums", "genres", "titles", "by artist", "artist", "artist, album", "by album", "album", "by genre", "genre", "genre, artist",
         "genre, artist, album", "in artists", "in albums", "in genres", "in titles")


# ---------- what a card has from the last time ----------

class Before:
    """What its files say about songs that need not be read again; and about those in the player itself, which cannot be seen from here"""
    def __init__(self, files):
        self.songs, self.own, self.order = {}, [], None
        notes = files.get(NOTES, b"")
        walks = sorted((w for name in WALKS if (w := files.get(name, b""))[:4] == MARK), key=lambda w: w[4:8][::-1])
        whole = [w for w in walks if w[4] & 1][-1:]
        for w in walks:
            own, order, folder, path = [], [], 0, b""
            for mark, ref in struct.iter_unpack("<II", w[8:len(w) & ~7]):
                if not ref:
                    break
                note = read_note(notes, ref & ~FOLDER)
                order.append(mark)
                if ref & FOLDER:
                    folder, path = ref & ~FOLDER, note[5][0] if note else None
                    if note and path[:3] == b"1:/":
                        own.append((path, []))
                elif note and path is not None and note[0] == mark and note[3] == folder:
                    if path[:3] == b"1:/":
                        own[-1][1].append(note)
                    else:
                        self.songs[path, mark] = note
            if [w] == whole or (not whole and w is walks[0]):  # the other one may have songs twice
                self.own = [(path, songs) for path, songs in own if songs]
            if [w] == whole:
                self.order = order
        # the tables are of this walk, and nothing is missing in them
        newest = max((tables_in(files.get(name, b"")) for name in LISTS), key=lambda x: x[8:12][::-1])
        sum_ = sum(check(w[at:at + 8]) for w in whole for at in range(8, 8 + 8 * len(self.order or ()), 8)) & ALL
        if not newest or struct.unpack_from("<2I", newest, 20) != (1, sum_) or struct.unpack_from("<I", newest, 28)[0] > len(notes):
            self.order = None


def make(card, files, told=lambda songs, of: None):
    """The files for a card. card: the Folder of all that is in it; files: {name: what is in it} of those that are there. Returns (songs, how many of
    them had to be read, the new files): {} if those are right, or if there are so few songs that the player needs none. told(): so far it is"""
    before, n, songs, read, folders = Before(files), Notes(), 0, 0, []
    of = sum(len(own) for _, own in before.own)
    for folder, there in walk(card):
        folders.append((folder, there))
        of += len(there)
        told(0, of)
    if of <= FEW:
        return of, 0, {}
    for path, own in before.own:
        n.enter(path)
        for mark, kind, number, _, _, texts in own:
            n.song(mark, kind & 1, number, texts[:6])
            songs += 1
    for folder, there in folders:
        n.enter(folder.path)
        for name, size, when in there:
            mark = mark_of(n.path_sum, name, size, when)
            note = before.songs.get((folder.path, mark))
            if note and note[5][5] == name:
                n.song(mark, note[1] & 1, note[2], note[5][:6])
            else:
                with folder.open(name) as f:
                    n.add(name, size, when, f)
                read += 1
            songs += 1
            told(songs, of)
    if [mark for mark, _ in struct.iter_unpack("<II", n.walk[8:])] == before.order:
        return songs, read, {}
    return songs, read, {NOTES: n.notes, WALKS[0]: n.walk, LISTS[0]: lists(n.notes, n.walk)}


def bring(where, told=lambda songs, of: None):
    """Writes the files for the card that this computer has there. Returns (songs, how many of them had to be read, whether anything was written)"""
    where = Path(where)
    there = {name: (where / name).read_bytes() for name in (NOTES, *WALKS, *LISTS) if (where / name).is_file()}
    songs, read, new = make(Folder(os.fsencode(where)), there, told)
    if new:
        if sum(map(len, new.values())) + ROOM > shutil.disk_usage(where).free + sum(map(len, there.values())):
            raise OSError(errno.ENOSPC, "there is no room for them on the card")
        done = False
        try:
            for name in LISTS + WALKS:  # if it is interrupted now, the player reads some songs again
                (where / name).unlink(missing_ok=True)
            for name, data in new.items():  # what one of them says is in those before it
                with open(where / name, "wb") as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
            done = True
        finally:
            if not done:
                for name in (*LISTS, *WALKS, NOTES):
                    (where / name).unlink(missing_ok=True)
    return songs, read, bool(new)


def main():
    songs, read, new = bring(sys.argv[1])
    print(f"{songs} songs, {read} of them read" + ", new lists" * new)


if __name__ == "__main__":
    main()
