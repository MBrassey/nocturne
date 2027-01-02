"""What can be put on the player: films, songs, photos and books, and what belongs to them. Each finds out by what is in a file what it is,
makes of it what the player can use, and knows that again when it is there."""
import hashlib
import json
import os
import re
import shutil
import sys
import zipfile
from html import unescape
from pathlib import Path
from urllib.parse import unquote

import cover
import photo
import song
import video
from storage import legal, plain, sample_of
from usb import Problem, how_to_install

VERSION = Path(__file__).resolve().parent.parent.joinpath("VERSION").read_text().strip()
PIXELS = 1.2e8          # that one processor converts in a second: a guess, until it has begun
MORE = 1.1              # films with much movement become larger than expected
WORDS = 128 << 10       # bytes: the player reads no longer lyrics
COVERS = "cover", "folder", "front", "album"  # what the player takes for the cover of an album, in this order
LARGE_COVER = 1000      # pixels: it would take the player too long
FILMS = "mp4 m4v mov mkv webm avi amv wmv asf mpg mpeg vob ts m2ts mts 3gp 3g2 flv f4v ogv ogm divx rm rmvb dv mxf".split()
SOUNDS = "mp3 m4a m4b flac ogg oga opus wma aac wav ape wv aif aiff mpc tta mka amr ac3 mp2 dsf dff".split()  # what is called so is a song, even if there are pictures in it
TEXTS = "txt text md markdown mkd mdown".split()
PAGES = "html htm xhtml xht mhtml".split()
BOOKS = "epub fb2 docx odt rtf pdf doc mobi azw azw3 azw4 kfx prc lit djvu djv chm cbz cbr lrf".split()  # also those of which tools/book.py only says what to do
PHOTOS = "jpg jpeg jpe jfif png webp heic heif avif tif tiff gif bmp jxl jp2 psd cr2 cr3 nef arw dng orf rw2 pef raf".split()
MEANT = {*FILMS, *SOUNDS, *BOOKS, *PHOTOS}  # who has a file called so in a folder will miss it
LISTS = "m3u m3u8 pls xspf wpl".split()
PACKS = "zip rar 7z tar gz tgz bz2 xz".split()  # other files begin as these do, too
ARCHIVES = b"PK\3\4", b"Rar!", b"7z\xbc\xaf", b"\x1f\x8b", b"BZh", b"\xfd7zXZ"
PROGRAMS = b"MZ", b"\x7fELF", b"SQLite format 3\0", b"\xca\xfe\xba\xbe"  # and what belongs to them


def fingerprint(path, *more, places=2, each=1 << 15):
    """16 bytes that stand for what is in a file and for what is to be made of it. Only some places of it are read: all of a film would
    take minutes, and all of a thousand photos as well."""
    size = path.stat().st_size
    h = hashlib.blake2b(repr((size, more)).encode(), digest_size=16)
    with open(path, "rb") as f:
        for i in range(places + 1):
            f.seek(max(0, size - each) * i // places)
            h.update(f.read(each))
    return h.digest()


def without_number(name):
    """"Heidi (2)" and "heidi" as the same name"""
    return re.sub(r" \(\d+\)$", "", plain(name))


class Missing(Problem):
    """A program that is needed for more than one file"""


class Packed(Problem):
    """An archive. Nobody knows what is in it"""


class Thing:
    """One file that is to get onto the player, and what is made of it"""
    one, top, cost = "", "", 1  # what it is called, the folder of the player for it, and how many of the processors it keeps busy
    anywhere = False            # is it looked for in all of that, or only in its own folder?

    def __init__(self, path, folders=()):
        self.path, self.folders, self.shown = path, folders, re.sub(r"[\x00-\x1f\x7f-\x9f]", "?", path.name)
        self.name, self.ending = legal(path.stem) or self.one.capitalize(), path.suffix.lower()
        self.size = path.stat().st_size  # of what will be on the player; until it is made, a guess
        self.key = None                 # of what has to be made: sixteen bytes. What the player can use as it is has none
        self.making = 0                 # seconds that this takes
        self.files, self.count = [path], 1
        self.twins = []                 # paths of others with the same in them that would get into the same folder
        self.beside = []                # files that belong to it, and get into it
        self.there = {}                 # those that are on the player: {number: path}
        self.notes, self.problem, self.place = [], None, None  # .. and where that is
        self.made = False               # has it been made in this run, and not in an earlier one?
        self.converted = self.copied = 0  # how much of it is done, from 0 to 1

    def make(self, folder, progress):
        """Makes the files for the player in this folder. Returns them, and what the person should know about them"""

    def waits(self, cache):
        """The folder of the cache for what is made of it. The same photo in two folders has two of them, because both may be made and
        copied at the same time. And another version of Nocturne makes it anew: it may do that better."""
        return cache / hashlib.blake2b(self.key + repr((VERSION, () if self.anywhere else self.folders)).encode(), digest_size=16).hexdigest()

    def convert(self, cache, progress):
        """The same in its folder of the cache, or takes those that are there since the last time"""
        place = self.waits(cache)
        if not whole(place):
            shutil.rmtree(place, ignore_errors=True)
            new = place.with_suffix(".part")
            shutil.rmtree(new, ignore_errors=True)
            new.mkdir()
            try:
                files, notes = self.make(new, progress)
                was = self.path.stat()
                for f in files:
                    os.utime(f, ns=(was.st_mtime_ns, was.st_mtime_ns))
                (new / "list").write_text(json.dumps([notes, [[f.name, f.stat().st_size, summed(f)] for f in files]]), "utf-8")
                new.rename(place)
                self.made = True
            except BaseException:
                shutil.rmtree(new, ignore_errors=True)
                raise
        notes, files = json.loads((place / "list").read_text("utf-8"))
        self.notes += notes
        self.files[:1] = [place / name for name, _, _ in files]
        self.size, self.count = sum(f.stat().st_size for f in self.files), len(self.files)

    def to_make(self):
        """Is there something to be made yet?"""
        return bool(self.key) and 0 not in self.there

    def called(self, i):
        """What its file number i is called on the player"""
        return self.name + self.ending

    def copy(self, there, cache, progress):
        """Gets those of its files onto the player that are not there"""
        for i, f in enumerate(self.files):
            if i not in self.there:
                self.there[i] = there.storage.put(f, there.folder(self.top, self.folders), self.called(i), self.part(i), lambda done: progress((i + done) / len(self.files)))

    def part(self, i):
        """What stands in the name of a file on the player until it is whole"""
        was = self.path.stat()
        key = self.key or hashlib.blake2b(repr((self.path.name, was.st_size, was.st_mtime_ns)).encode(), digest_size=16).digest()
        return f"{key.hex()}-{i + 1}"

    def find(self, there):
        """Which of its files are on the player already"""
        folder = there.folder(self.top, self.folders)
        if self.key:
            path = there.marked(folder, self.name, self.mark).get(self.key)
        else:
            several = there.alike(None if self.anywhere else folder, self.size)
            path = several.get(sample_of(self.path)) if several else None
        return {0: path} if path else {}

    def mark(self, storage, path):
        """The key of the thing that a file on the player was made from"""


def summed(path):
    h = hashlib.blake2b(digest_size=16)
    with open(path, "rb") as f:
        for data in iter(lambda: f.read(1 << 20), b""):
            h.update(data)
    return h.hexdigest()


def whole(place):
    """Is everything there that was made in this folder of the cache? The computer may have gone off before all of it was on its disk."""
    try:
        return all((place / name).stat().st_size == size and summed(place / name) == h for name, size, h in json.loads((place / "list").read_text("utf-8"))[1])
    except (OSError, ValueError):
        return False


class Film(Thing):
    one, top, cost, anywhere = "film", "Videos", 4, True

    def __init__(self, path, folders, film, how, sound):
        super().__init__(path, folders)
        self.film, self.how, size = film, how, film["size"]
        self.ending = ".avi"
        self.beside = [film["text"]["from"]] if film["text"] and isinstance(film["text"]["from"], Path) else []
        if max(size) <= video.LONG and not sound and not film["text"] and video.ready(path):
            self.ending = ".amv" if video.head_of(path, 12)[8:] == b"AMV " else ".avi"
            return
        text = [hashlib.blake2b(self.beside[0].read_bytes()).hexdigest() if self.beside else film["text"]["from"]] if film["text"] else []
        self.key = fingerprint(path, how, film["sound"] and film["sound"]["index"], *text, places=16, each=1 << 16)
        self.size, self.count = int(video.room(film, how=how) * MORE), video.parts(film, video.fitting(film, how))
        self.making = 1 + film["seconds"] * (size[0] * size[1] * float(video.fraction(film["video"].get("avg_frame_rate")) or 25) / PIXELS / self.cost + 0.01)

    def make(self, folder, progress):
        return video.make(self.film, folder, progress, self.how, self.key)

    def called(self, i):
        return self.name + (f" part {i + 1}" if len(self.files) > 1 else "") + self.ending

    def find(self, there):  # whatever it is called by now
        if not self.key:
            return super().find(there)
        parts, last = there.films.get(self.key, ({}, 0))
        self.count = last or max(self.count, len(parts) + 1)
        return dict(parts)

    def to_make(self):
        return bool(self.key) and len(self.there) < self.count


class Song(Thing):
    one, top = "song", "Music"

    def __init__(self, path, folders, found=None):
        super().__init__(path, folders)
        self.song = it = song.look(path, found)
        self.anywhere = not folders
        if not folders:  # on the player every song is in a folder
            tags = song.tags(it)
            self.folders = (tags.get("album") or tags.get("album_artist") or tags.get("artist") or "Songs",)
        self.ending = it["ending"] or it["new"]
        if not it["ending"]:
            self.key, self.size = fingerprint(path), song.size(it)
            self.making = .5 + (0 if "copy" in it["how"] else it["seconds"] / 60)
        self.files += [f for f in (path.with_suffix(".lrc"), path.with_suffix(".LRC")) if f.is_file() and f.stat().st_size < WORDS][:1]
        self.count = len(self.files)

    def make(self, folder, progress):
        to, notes = song.make(self.song, folder, self.key)
        return [to], notes

    def called(self, i):
        return self.there[0].stem + ".lrc" if i else super().called(i)

    def mark(self, storage, path):
        return song.mark_of(storage.piece(path, 4096), storage.piece(path, 28, max(0, storage.size(path) - 28)))

    def find(self, there):
        found = super().find(there)
        if self.count > 1 and found:
            words = found[0].with_suffix(".lrc")
            if plain(words.name) in there.storage.listing(words.parent):
                found[1] = words
        return found


class Photo(Thing):
    one, top = "photo", "Photos"

    def __init__(self, path, folders):
        super().__init__(path, folders)
        self.photo = it = photo.look(path)
        self.ending = ".gif" if it["moves"] else ".jpg"
        self.name += " photo" * (plain(self.name) in ("cover", "folder"))  # the player leaves out what is called so
        if it["moves"] and max(it["size"]) <= photo.MOVES:
            return
        w, h = photo.fitted(it["size"], photo.LONG, photo.SHORT, photo.LONGEST)
        self.key, self.size = fingerprint(path), self.size if it["moves"] else int(w * h * .36) + 6000
        self.making = .3 + it["size"][0] * it["size"][1] / PIXELS

    def make(self, folder, progress):
        return [photo.make(self.photo, folder, self.key)], []

    def mark(self, storage, path):
        return photo.mark_of(storage.piece(path, 1024))


class Cover(Thing):
    """The picture of an album. There is one in a folder at most: who has put another one there wants that one."""
    one, top = "cover", "Music"

    def __init__(self, it):
        super().__init__(it.path, it.folders)
        kind, size = it.photo["kind"], it.photo["size"]
        with photo.opened(self.path) as b:
            fine = kind == "PNG" or kind == "JPEG" and (photo.jpeg(b) or (0, 0, 0, 4))[3] < 4
        if fine and max(size) <= LARGE_COVER and self.size < 1 << 20 and plain(self.name) in COVERS:
            self.ending = ".png" if kind == "PNG" else ".jpg"
        else:
            self.name, self.ending = "cover", ".jpg"
            self.key, self.size, self.making = fingerprint(self.path, "cover"), 60000, it.making

    def make(self, folder, progress):
        return [song.small(self.path, folder)], []

    def find(self, there):
        folder = there.folder(self.top, self.folders)
        return next(({0: p} for name in COVERS for p in there.names.get((folder, name), []) if plain(p.stem) == name and p.suffix.lower() in (".bmp", ".jpg", ".jpeg", ".png")), {})


KNOWN_BOOKS = "books2"  # in the cache. What was converted before books had covers stands in a list of another name: added again, those get theirs


class Book(Thing):
    """A text, and beside it the cover, if there is one (book.py)"""
    one, top = "book", "Books"
    known = {}  # what became of the books that have been converted on this computer: {key: (length of the text, number of files, name)}

    def __init__(self, path, folders):
        super().__init__(path, folders)
        self.ending, self.key = ".txt", fingerprint(path)
        self.size, self.making = min(self.size, 3 << 20), 1 + self.size / 3e6

    def make(self, folder, progress):
        r = video.run(sys.executable, Path(__file__).with_name("book.py"), self.path.resolve(), "-o", folder)
        files = [*folder.glob("*.txt"), *folder.glob("*" + cover.ENDING)]
        if r.returncode or not files:
            said = (r.stderr.strip().splitlines() or ["It can't be read."])[-1]
            raise Problem(f"{self.shown}: {said.split(f'{self.path.resolve()}: ', 1)[-1]}")
        return files, []

    def convert(self, cache, progress):
        super().convert(cache, progress)
        self.name = legal(self.files[0].stem)
        if self.key.hex() not in self.known:
            with open(cache / KNOWN_BOOKS, "a", encoding="utf-8") as f:
                f.write(f"{self.key.hex()} {self.files[0].stat().st_size} {self.count} {self.name}\n")

    def to_make(self):  # it may have been ended between the text and its cover
        return bool(self.key) and len(self.there) < self.count

    def called(self, i):
        return self.there[0].stem + cover.ENDING if i else super().called(i)

    def with_cover(self, there, path):
        """{number: path} of the text that is there, and of the cover if that is beside it"""
        beside = path.with_suffix(cover.ENDING)
        return {0: path, 1: beside} if plain(beside.name) in there.storage.listing(path.parent) else {0: path}

    def copy(self, there, cache, progress):
        same = there.alike(there.folder(self.top, self.folders), self.files[0].stat().st_size).get(sample_of(self.files[0]))
        if same:
            self.there = self.with_cover(there, same)
            self.notes += ["It was there already."] * (len(self.there) == len(self.files))
        super().copy(there, cache, progress)

    def find(self, there):
        size, self.count, name = self.known.get(self.key.hex(), (0, 1, ""))
        self.size = size or self.size
        return next((self.with_cover(there, p) for p in there.names.get((there.folder(self.top, self.folders), without_number(name)), []) if there.length[p] == size), {})


# ---------- what a file is ----------

def seen(path, folders, asked_for, how=None, sound=None, subtitles=None):
    """Looks at a file, and gives it back as what it is. Raises Problem if it is nothing for the player"""
    if path.is_dir() or not path.is_file():
        raise Problem(f"There is no file {path}.")
    b, end = video.head_of(path, 4096), path.suffix.lower()[1:]
    if not b:
        raise Problem(f"{path.name} is empty.")
    lacks, named = not (shutil.which("ffmpeg") and shutil.which("ffprobe")), asked_for or end in MEANT
    if photo.kind_of(b) and not lacks:
        return Photo(path, folders)
    if is_book(path, b, end, asked_for):
        return Book(path, folders)
    if b.startswith(ARCHIVES) or b[257:262] == b"ustar":
        raise (Packed if asked_for or end in PACKS else Problem)(f"{path.name} is an archive. Unpack it, and add the folder that comes out of it.")
    if song.at_sight(path):
        return Song(path, folders)
    if not named and (lacks or is_text(b) or b.startswith(PROGRAMS)):  # nobody will miss it; and to ask ffprobe about thousands of them takes minutes
        raise Problem(f"{path.name} is nothing for the player.")
    if lacks:
        raise Missing(how_to_install("ffmpeg"))
    try:
        if end in SOUNDS:
            found = song.asked(path)
            if any(s.get("codec_type") == "audio" and s.get("channels") for s in found[0]):
                return Song(path, folders, found)
        return Film(path, folders, video.look(path, sound, subtitles), how, sound)
    except video.NoFilm as e:
        if any(s.get("codec_type") == "audio" and s.get("channels") for s in e.found[0]):
            return Song(path, folders, e.found)
        if "its end is missing" in str(e):
            raise
        raise Problem(f"{path.name} is no film, song, photo or book, or it is damaged.")


def is_text(b):
    return b[:2] in (b"\xff\xfe", b"\xfe\xff") or not re.search(rb"[\0-\x08\x0e-\x19\x7f]", b)


def is_book(path, b, end, asked_for):
    if b[:4] == b"PK\3\4":
        try:
            with zipfile.ZipFile(path) as z:
                names = [n.lower() for n in z.namelist() if not n.startswith("__MACOSX")]
        except (zipfile.BadZipFile, ValueError, OSError):
            return end in BOOKS
        if any(n.endswith(".opf") or n in ("meta-inf/container.xml", "word/document.xml") for n in names) or b"opendocument.text" in b[:100]:
            return True
        return sum(n.endswith((".fb2", ".html", ".htm", ".xhtml", ".txt", ".md", ".rtf")) for n in names) == 1 and len(names) < 4  # a book that was packed
    flat = b.replace(b"\0", b"").lower()
    if end in BOOKS or b"%PDF-" in b[:1024] or b[60:68] in (b"BOOKMOBI", b"TEXtREAd") or b.lstrip()[:5] == b"{\\rtf" or b"<fictionbook" in flat:
        return True
    return is_text(b) and (end in TEXTS or end in PAGES or not end and asked_for)


# ---------- playlists ----------

def listed(path):
    """The songs of a playlist, as it has them: [(what it says, the file on this computer, or None)]"""
    b = path.read_bytes()[:4 << 20]
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = b.decode("utf-16", "replace")
    else:
        try:
            text = b.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = b.decode("cp1252", "replace")
    if "#EXT-X-" in text:  # the pieces of a film in the web
        return []
    if re.match(r"\s*\[playlist\]", text, re.I):
        songs = re.findall(r"(?im)^[ \t]*file\d+[ \t]*=[ \t]*(.+?)[ \t\r]*$", text)
    elif re.match(r"\s*<", text):
        songs = [unescape(a or b) for a, b in re.findall(r"<location>\s*(.+?)\s*</location>|<media\b[^>]*?\bsrc=\"(.+?)\"", text)]
    else:
        songs = [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    return [(s, meant(s, path.parent)) for s in songs]


def meant(name, folder):
    """The file that a playlist in this folder means. If it was made on another computer, the end of the name has to do."""
    if re.match(r"(?i)(?!file:)[a-z][a-z0-9+.-]+://", name):  # radio
        return None
    for text in (name, unquote(name), name.replace("\\", "/"), unquote(name).replace("\\", "/")):
        text = re.sub("^/(?=[A-Za-z]:/)", "", re.sub("(?i)^file:(//(localhost)?)?", "", text))
        try:
            if (folder / text).is_file():
                return folder / text
            parts = [x for x in text.split("/") if x]
            for i in range(1, min(12, len(parts))):
                for at in folder, folder.parent:
                    if at.joinpath(*parts[i:]).is_file():
                        return at.joinpath(*parts[i:])
        except (OSError, ValueError):  # no file can be called so
            pass
    return None
