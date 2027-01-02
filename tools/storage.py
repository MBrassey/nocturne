"""A storage of the player as the computer sees it: a drive, or a folder that stands for one. Files get there whole or not at all."""
import errno
import hashlib
import mmap
import os
import re
import shutil
import sys
import unicodedata
from contextlib import contextmanager, suppress
from pathlib import Path

from usb import Problem

BLOCK = 1 << 20    # bytes that are written and compared at a time
SETTLE = 8 << 20   # after so many everything is sent to the storage: otherwise it would wait in the computer's memory, and nobody knew how far it is
SPARE = 8 << 20    # bytes that stay free: tables and folders grow, too
TRIES = 3
LEVELS = 10         # so many folders in each other, within the one for songs or photos: the player looks at twelve at most
PLACES, PLACE = 16, 1 << 12  # of a large file so many places are compared, each of so many bytes, and of a small one three
PART = ".nocturne-{}.part"  # what a file is called until it is whole. The player does not show names that begin with a dot


class Full(Problem):
    """There is no room for this one, but there may be for a smaller one."""


class Lost(Problem):
    """The storage does not answer any more, or not as it should."""


def plain(name):
    """What two names have in common that count as the same on a storage of the player"""
    return unicodedata.normalize("NFC", name).casefold()


def shorter(name, most):
    """A name with so many bytes at most. What goes is before its last letters: "CD 1" there may be all that tells it from the next one"""
    if len(name.encode()) <= most:
        return name
    n = max(0, len(name) - 12)
    while n < len(name) and (len(name[n:].encode()) > most // 3 or unicodedata.category(name[n])[0] in "MZ"):  # no mark without its letter, and no space
        n += 1
    front, end = name[:n], ".." + name[n:]
    while len((front + end).encode()) > most:
        front = front[:-1].rstrip(" .")
    return (front + end).strip(" .")


def legal(name, most=110):
    """The name as every storage takes it and the player can show it; may be empty. (The player has room for 255 bytes, and for as many of all its folders.)"""
    name = unicodedata.normalize("NFC", name.encode("utf-8", "replace").decode())
    name = shorter(re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*]', "_", name).strip(" ."), most)
    return re.sub(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)(?=\.|$)", r"\1_", name)  # Windows could not open those


def legal_folders(names, most=150):
    """The same for folders, one inside the other. All of them together have to be short enough. Of too many the last ones stay, which tell most, and the first"""
    names = [legal(n) or "_" for n in [*names[:1], *names[1:][1 - LEVELS:]]]
    return next(those for those in ([shorter(n, each) for n in names] for each in range(110, 0, -1)) if sum(len(n.encode()) + 1 for n in those) <= most)


def numbered(name, end, taken):
    """The name with this end, or if there is one like it, the same with a number behind the name"""
    names = (f"{name}{f' ({n})' if n > 1 else ''}{end}" for n in range(1, 1 << 30))
    return next(n for n in names if plain(n) not in taken)


def sample(size, piece):
    """Some places of a file, as 16 bytes: they tell whether another one of this length is the same. piece(n, at) reads n bytes of it"""
    n = PLACES if size > 64 << 20 else 2
    return hashlib.blake2b(b"".join(piece(PLACE, max(0, size - PLACE) * i // n) for i in range(n + 1)), digest_size=16).digest()


def sample_of(path):
    """The same of a file on this computer"""
    def piece(n, at):
        f.seek(at)
        return f.read(n)
    with open(path, "rb") as f:
        return sample(path.stat().st_size, piece)


class Storage:
    """All that is done to the storage goes through the functions of the first part, so that tests can have one that is slow or
    full, goes away, or forgets."""

    def __init__(self, root, name=None):
        self.root, self.name = Path(root), name or str(root)
        self.seen, self.made = {}, set()  # what was in the folders that have been looked at, and those that are certainly there


    @contextmanager
    def trouble(self):
        """What went wrong there, in words"""
        try:
            yield
        except OSError as e:
            if e.errno in (errno.ENOSPC, errno.EDQUOT):
                raise Full("There is no more room for it.")
            if e.errno in (errno.EACCES, errno.EPERM):
                raise Lost(f"This computer does not let you write to {self.name}.")
            if e.errno == errno.EROFS:
                raise Lost(f"This computer can only read {self.name} now, not write to it. Unplug it, plug it in again, and run the same command once more.")
            raise Lost(f"This computer has lost {self.name} ({e.strerror or e}). Connect it again and run the same command: it goes on from there.")

    def room(self):
        """Free bytes"""
        with self.trouble():
            return shutil.disk_usage(self.root).free

    def names(self, folder):
        """What is in a folder: {name: its size, or None if it is a folder}. Nothing, if there is no such folder"""
        with self.trouble():
            try:
                with os.scandir(self.root / folder) as inside:
                    return {e.name: None if e.is_dir() else e.stat(follow_symlinks=False).st_size for e in inside}
            except (FileNotFoundError, NotADirectoryError):
                self.root.stat()  # or is all of it gone?
                return {}

    def size(self, path):
        """Of a file; None if it is not there"""
        with self.trouble():
            try:
                return (self.root / path).stat().st_size
            except (FileNotFoundError, NotADirectoryError):
                self.root.stat()
                return None

    def piece(self, path, n, at=0):
        """So many bytes of a file"""
        with self.trouble(), open(self.root / path, "rb", buffering=0) as f:
            f.seek(at)
            return f.read(n)

    def make(self, folder):
        with self.trouble():
            (self.root / folder).mkdir(parents=True, exist_ok=True)

    def begin(self, path, at):
        """The file, opened to be written from this place on"""
        with self.trouble():
            f = open(self.root / path, "r+b" if at else "wb", buffering=0)
            f.truncate(at)
            f.seek(at)
            return f

    def write(self, f, data):
        with self.trouble():
            while data:
                data = data[f.write(data):]

    def settle(self, f):
        """All that was written goes to the storage now."""
        with self.trouble():
            if sys.platform == "darwin":  # there fsync() is content with less
                import fcntl
                fcntl.fcntl(f, fcntl.F_FULLFSYNC)
            else:
                os.fsync(f.fileno())

    def read(self, path, at):
        """What the storage has from this place on, a block at a time: not what the computer still remembers of writing it."""
        with self.trouble():
            path, direct, room = self.root / path, getattr(os, "O_DIRECT", 0), mmap.mmap(-1, BLOCK)  # that begins at an even address
            try:
                f = os.open(path, os.O_RDONLY | direct)
            except OSError as e:
                if e.errno != errno.EINVAL:
                    raise
                f, direct = os.open(path, os.O_RDONLY), 0  # a file system without that
            try:
                if sys.platform == "darwin":
                    import fcntl
                    fcntl.fcntl(f, fcntl.F_NOCACHE, 1)
                while True:
                    if direct:
                        try:
                            data = room[:os.preadv(f, [room], at)]
                        except OSError as e:
                            if e.errno != errno.EINVAL:
                                raise
                            os.close(f)
                            f, direct = os.open(path, os.O_RDONLY), 0
                            continue
                    else:
                        if hasattr(os, "posix_fadvise"):
                            os.posix_fadvise(f, at, BLOCK, os.POSIX_FADV_DONTNEED)
                        data = os.pread(f, BLOCK, at)
                    yield data
                    at += len(data)
                    if len(data) < BLOCK:
                        return
            finally:
                os.close(f)

    def rename(self, path, to):
        """False: there is something of that name."""
        with self.trouble():
            to = self.root / to
            if os.path.lexists(to):
                return False
            os.rename(self.root / path, to)
            for what in to, to.parent:  # the name, too, goes to the storage now, and with FAT the length, which is written beside it
                f = os.open(what, os.O_RDONLY)
                try:
                    os.fsync(f)
                except OSError as e:
                    if e.errno not in (errno.EINVAL, errno.ENOTSUP):  # not every file system can do that with a folder
                        raise
                finally:
                    os.close(f)
            return True

    def remove(self, path):
        with self.trouble():
            (self.root / path).unlink()

    # ---- and what is made of these

    def listing(self, folder):
        """What is in a folder, as it was when it was first looked at, and what has been put there since: {plain name: (name, size)}. With
        thousands of files it would take too long to look again for each."""
        if folder not in self.seen:
            self.seen[folder] = {plain(name): (name, size) for name, size in self.names(folder).items()}
        return self.seen[folder]

    def folder(self, *names):
        """The path of a folder, inside the storage. One that is there already keeps the letters it has: "VIDEOS" is "Videos", too. If a
        file has the name, the folder gets a number."""
        path = Path()
        for name in names:
            there = self.listing(path)
            name = numbered(name, "", {n for n, (_, size) in there.items() if size is not None})
            path /= there.get(plain(name), (name,))[0]
        return path

    def files(self, folder, deep=16):
        """Every file in the folder and in those inside it, with its size"""
        for name, size in list(self.listing(folder).values()):
            if size is not None:
                yield Path(folder, name), size
            elif deep:
                yield from self.files(Path(folder, name), deep - 1)

    def sample(self, path, size):
        """sample() of a file there, which has this length"""
        return sample(size, lambda n, at: self.piece(path, n, at))

    def same(self, path, source, at, progress):
        """How far the file there is like that one on the computer, from this place on, which begins a block"""
        with open(source, "rb") as f:
            f.seek(at)
            for there in self.read(path, at):
                if there != f.read(len(there)):
                    break
                at += len(there)
                progress(at)
        return at

    def put(self, source, folder, name, key, progress):
        """Copies a file into the folder. While it is written it is called after the key, so that the next one who comes with the same
        key goes on where this one was broken off. Only when all of it has been read back from the storage, and is right, it gets its
        name: this one, or with a number behind it, and its date. progress(done) is told how far it is, from 0 to 1. Returns its path."""
        part, name = folder / PART.format(key), Path(name)
        if folder not in self.made:
            self.make(folder)
            self.made.add(folder)
        try:
            self.fill(part, source, progress)
        except Full:  # there may be room for a smaller one
            if self.size(part) is not None:
                self.remove(part)
            raise
        was = source.stat()
        with suppress(OSError):  # not everybody may do that everywhere, and it is not worth more
            os.utime(self.root / part, ns=(was.st_mtime_ns, was.st_mtime_ns))
        while True:
            there = self.listing(folder)
            to = folder / numbered(name.stem, name.suffix, there)
            if self.rename(part, to):
                there[plain(to.name)] = to.name, was.st_size
                progress(1)
                return to
            del self.seen[folder]  # somebody else has put something there

    def fill(self, part, source, progress):
        was, at = source.stat(), 0
        total = was.st_size
        for left in range(TRIES, -1, -1):
            size = self.size(part)
            if size is not None:  # once something was wrong, all of it is looked at again
                at = self.same(part, source, at if left == TRIES - 1 else 0, lambda n: progress((3 * max(n, size) + n) / total / 4))  # reading is faster
            if at == total == size:
                return
            now = source.stat()
            if (now.st_size, now.st_mtime_ns) != (total, was.st_mtime_ns):
                raise Problem(f"{source.name} changed while it was copied. Add it again when it is finished.")
            if not left:
                raise Lost(f"What is written to {self.name} does not stay as it was: this storage is worn out or damaged.")
            at -= at % BLOCK
            if self.room() + (size or 0) < total + SPARE:
                raise Full(f"It needs {total / 1e6:.0f} MB, and that much is not free any more.")
            self.write_on(part, source, at, lambda n: progress((3 * n + at) / total / 4))

    def write_on(self, part, source, at, progress):
        waiting = 0
        with open(source, "rb") as f, self.begin(part, at) as to:
            f.seek(at)
            for data in iter(lambda: f.read(BLOCK), b""):
                self.write(to, data)
                at, waiting = at + len(data), waiting + len(data)
                if waiting >= SETTLE:
                    self.settle(to)
                    waiting = 0
                progress(at)
            self.settle(to)

    def begun(self, folder):
        """What put() has begun and not finished, in this folder and those inside it: [(path, key, size)]"""
        before, after = PART.split("{}")
        return [(path, path.name[len(before):-len(after)], size) for path, size in self.files(folder) if path.name.startswith(before) and path.name.endswith(after)]
