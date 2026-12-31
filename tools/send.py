#!/usr/bin/env python3
"""Puts films, songs, photos and books on the player. Whatever they are, they become files that the player shows and plays at its best.

  nocturne add FILE-OR-FOLDER...

They go to the player that is connected, or to its memory card in this computer; with --to into any folder that you name. What is in a
folder keeps its folder. Each file is read back from the player and compared before it gets its name. What is there already is left out, so
the same command goes on where it was stopped. Nothing there is overwritten or deleted, and your own files stay as they are."""
import argparse
import os
import re
import shutil
import signal
import sys
import threading
import time
import unicodedata
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import places
import things
import video
from storage import SPARE, Full, Lost, legal, legal_folders, plain, sample_of
from usb import Problem, reason
from video import time_of

CORES = os.cpu_count() or 1
AT_ONCE = min(16, CORES)  # so many processors work for it; a film takes several of them
WAITING, FEW = 7, 500e6  # so many things that are converted may wait for being copied, or more, if they have not so many bytes together
CLUSTER = 1 << 15       # bytes: a file takes up so much more than it has, at most
EACH = 0.2              # seconds that every file takes, however small it is
LINES, FULL = 3, 60     # of so many that go into one folder each gets a line, of more all together; and if there are so many in all, a folder has one line
KEEP = 7 * 86400        # seconds that what is converted waits on this computer for the next time
ORDER = "film", "song", "photo", "book"
NOT_MEANT = {"thumbs.db", "desktop.ini", "$recycle.bin", "system volume information", "__macosx", "lost+found", "@eadir", "#recycle"}
POSTERS = re.compile(r"(.*-)?(poster|fanart|backdrop|banner|thumb|landscape|clearart|clearlogo|logo|disc|cover|folder)\d*", re.I)  # that programs put beside films
SCANS = re.compile(r"scans?|covers?|artworks?|booklets?|art|inlays?", re.I)  # folders with pictures that belong to an album


ASKED, LISTED = "the person", "a playlist"


class Stopped(Exception):
    """Somebody wants it to end now."""


def many(n, what):
    return f"{n} {what}" + "s" * (n != 1)


def size_of(n):
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{round(n / 1e6)} MB" if n >= 1e6 else f"{max(1, round(n / 1e3))} KB"


def counted(several):
    """3 films, 12 songs and 1 photo"""
    n = Counter(t.one for t in several)
    texts = [many(n[one], one) for one in ORDER if n[one]] or [many(len(several), "file")]
    return " and ".join([", ".join(texts[:-1])] * (len(texts) > 1) + texts[-1:])


# ---------- what is meant, and what is there ----------

def natural(name):
    """Sorts "Part 2" before "Part 10", as the player does"""
    return [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.split(r"([0-9]+)", plain(name)) if x]


def inside(path, seen):
    """The files in a folder and in those inside it, with the names of the folders. A folder that leads back to one of those is left out."""
    here = path.stat()
    if (here.st_dev, here.st_ino) in seen:
        return
    seen.add((here.st_dev, here.st_ino))
    for name in sorted(os.listdir(path), key=natural):
        if name.startswith(".") or name.lower() in NOT_MEANT:
            continue
        if (path / name).is_dir():
            for f, folders in inside(path / name, seen):
                yield f, (name, *folders)
        elif (path / name).is_file():
            yield path / name, ()


def found(names):
    """All the files that are meant: [(path, its folders, who has named it)]: ASKED, a playlist, or the folder that was named instead; the
    playlists: [(path, its folders, its songs)]; and why others are not"""
    files, lists, problems, seen = [], [], [], set()
    for path in map(Path, names):
        try:
            if path.is_dir():
                own = path.resolve().name
                own = (own,) if own and plain(own) not in places.OURS else ()
                files += [(f, own + folders, path) for f, folders in inside(path, seen)]
            else:
                files.append((path, (), ASKED))
        except OSError as e:
            problems.append(f"{path} can't be read: {e.strerror or e}.")
    for f in [f for f in files if f[0].suffix.lower()[1:] in things.LISTS and f[0].is_file()]:
        try:
            lists.append((f[0], f[1], things.listed(f[0])))
            files.remove(f)
        except OSError as e:
            problems.append(f"{f[0]} can't be read: {e.strerror or e}.")
    real = {f[0]: os.path.realpath(f[0]) for f in files}
    asked, those, once = {real[path] for path, _, who in files if who == ASKED}, {real[path] for path, folders, _ in files if folders}, {}
    for f in [f for f in files if not f[1]] + [(path, (), LISTED) for _, _, songs in lists for _, path in songs if path]:
        once.setdefault(os.path.realpath(f[0]), f)
    return ([(path, folders, ASKED if real[path] in asked else who) for path, folders, who in files if folders]
            + [f for name, f in once.items() if name not in those], lists, problems)  # what is in one of the folders need not be there a second time


class There:
    """One of the player's storages, and what is in those of its folders that something is to go into"""

    def __init__(self, place, tops):
        self.place, self.storage, self.paths, self.films, self.length = place, place.storage, {}, {}, {}
        self.sizes, self.names, self.groups = {}, {}, {}
        for top in tops:
            for path, size in self.storage.files(self.folder(top).parts[0]):
                if not path.name.startswith("."):
                    self.length[path] = size
                    for folder in path.parent, None:
                        self.sizes.setdefault((folder, size), []).append(path)
                    self.names.setdefault((path.parent, things.without_number(path.stem)), []).append(path)
                    mark = video.mark_of(self.storage.piece(path, video.HEAD)) if top == things.Film.top and path.suffix.lower() == ".avi" else None
                    if mark:
                        parts, last = self.films.get(mark[0], ({}, 0))
                        self.films[mark[0]] = {**parts, mark[1] - 1: path}, mark[1] if mark[2] else last

    def folder(self, top, folders=()):
        """The path of a folder there. Who has named one inside Videos with --to means just that one for films"""
        key = top, *map(plain, folders)
        if key not in self.paths:
            own = self.place.top
            self.paths[key] = self.storage.folder(*(own.parts if own and plain(own.parts[0]) == plain(top) else (top,)), *legal_folders(folders))
        return self.paths[key]

    def alike(self, folder, size):
        """The files of this length in a folder, or with None anywhere: {sample() of it: its path}"""
        return self.group((folder, size), self.sizes, lambda path: self.storage.sample(path, size))

    def marked(self, folder, name, mark):
        """The files in a folder that are called so, whatever number is behind the name: {its mark: its path}"""
        return self.group((folder, things.without_number(name)), self.names, lambda path: mark(self.storage, path))

    def group(self, key, those, read):
        """Each file is looked into only once: there may be thousands, and thousands to be compared with them."""
        if key not in self.groups:
            self.groups[key] = {}
            for path in those.get(key, []):
                self.groups[key].setdefault(read(path), path)
        return self.groups[key]

    def clear(self, tops, keys):
        """Takes away what was begun once and is not to be finished now. Returns how many bytes there are of the rest."""
        n = 0
        for top in tops:
            for path, key, size in self.storage.begun(self.folder(top).parts[0]):
                if key.split("-")[0] in keys:
                    n += size
                else:
                    self.storage.remove(path)
        return n


# ---------- the work ----------

class Work:
    """Converts things and copies them at the same time, until all are through or it is stopped"""

    def __init__(self, several, there, cache):
        self.there, self.cache = there, cache
        self.todo, self.finished = deque(t for t in several if t.to_make()), deque(t for t in several if not t.to_make())
        self.through, self.busy, self.free = deque(), [], AT_ONCE
        self.left, self.changed, self.over, self.lost = len(several), threading.Condition(), False, None
        self.threads = [threading.Thread(target=self.each, args=a, daemon=True) for a in [(self.convert_next,)] * min(AT_ONCE, len(self.todo)) + [(self.copy_next,)]]
        for t in self.threads:
            t.start()

    def each(self, one):
        while one():
            pass

    def may_convert(self):
        """What is converted needs room on this computer, until it has been copied."""
        if self.over or not self.todo:
            return True
        size = sum(t.size for t in self.busy) + self.todo[0].size
        return self.free >= min(AT_ONCE, self.todo[0].cost) and (not self.busy or (len(self.busy) < WAITING or size < FEW) and shutil.disk_usage(self.cache).free > size)

    def convert_next(self):
        with self.changed:
            self.changed.wait_for(self.may_convert)
            if self.over or not self.todo:
                return False
            t = self.todo.popleft()
            self.busy.append(t)
            self.free -= min(AT_ONCE, t.cost)
        self.do(t, lambda: t.convert(self.cache, lambda done: self.how_far(t, "converted", done)))
        with self.changed:
            self.free += min(AT_ONCE, t.cost)
            if t.problem:
                self.is_through(t)
            else:
                t.converted = 1
                self.finished.append(t)
            self.changed.notify_all()
        return True

    def copy_next(self):
        with self.changed:
            self.changed.wait_for(lambda: self.over or self.finished or not self.left)
            if self.over or not self.left:
                return False
            t = self.finished.popleft()
        self.do(t, lambda: t.copy(self.there, self.cache, lambda done: self.how_far(t, "copied", done)))
        with self.changed:
            self.is_through(t)
        return True

    def do(self, t, what):
        try:
            what()
        except (Problem, OSError, Stopped) as e:
            t.problem = e
            if isinstance(e, Lost):  # then the others need not try
                self.lost = e
                self.over = True
        except Exception as e:  # a mistake in the program must not leave the others waiting for ever
            t.problem = Problem(f"{t.shown}: {type(e).__name__}: {e}")

    def is_through(self, t):
        t.converted = t.copied = 1
        if t in self.busy:
            self.busy.remove(t)
        self.through.append(t)
        self.left -= 1
        self.changed.notify_all()

    def how_far(self, t, what, done):
        if self.over:
            raise Stopped()
        setattr(t, what, done)

    def next(self, seconds):
        """The next one that is through, or None if there is none after this time"""
        with self.changed:
            self.changed.wait_for(lambda: self.through or self.over, seconds)
            return self.through.popleft() if self.through else None

    def stop(self):
        """Ends everything, now. What is finished stays for the next time."""
        with self.changed:
            self.over = True
            self.changed.notify_all()
        while any(t.is_alive() for t in self.threads):
            for p in list(video.at_work):
                video.kill(p)
            time.sleep(.05)


class Screen:
    """What the person sees: a line for everything that is through, and if this is a terminal, a last one that moves"""

    def __init__(self):
        self.live, self.last, self.waits = sys.stdout.isatty(), time.time(), False
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(errors="replace")  # there are names that nobody can print

    def say(self, text):
        print("\r\x1b[K" * self.live + re.sub(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]", "?", text), flush=True)

    def due(self):
        """Is it time to say again how far it is? To find that out takes a while with thousands of files."""
        return time.time() - self.last > (.2 if self.live else 60)

    def now(self, text):
        self.last = time.time()
        if self.live:
            room, width = shutil.get_terminal_size().columns - 1, 0
            for i, c in enumerate(text):
                width += 0 if unicodedata.combining(c) else 1 + (unicodedata.east_asian_width(c) in "WF")
                if width > room:
                    text = text[:i]
                    break
            print(f"\r{text}\x1b[K", end="", flush=True)
        else:
            self.say(text)

    def wait(self, nobody):
        """There is no player yet."""
        if not self.waits:
            self.waits = True
            self.say("\n".join([str(nobody).split("\n")[0].split(". ")[0].rstrip(".") + ".", *(f"  {i + 1}. {step}" for i, step in enumerate(nobody.steps)), "Then it goes on by itself."]))
        if self.due():
            self.now("Waiting. Ctrl+C ends it.")
        time.sleep(1)


def how_far(several, begun):
    """43%, 12 min left. Heidi.mp4 71%"""
    done = sum(t.making * t.cost * t.converted + t.copying * t.copied for t in several) / sum(t.making * t.cost + t.copying for t in several)
    took = time.time() - begun
    left = f", {time_of(took * (1 - done) / done)} left" if done > .02 and took > 3 else ""
    now = [f"{t.shown} {100 * t.converted:.0f}%" for t in several if 0 < t.converted < 1] + [f"copying {t.shown} {100 * t.copied:.0f}%" for t in several if 0 < t.copied < 1]
    return f"{100 * done:.0f}%{left}. {', '.join(now)}"


# ---------- the command ----------

def cache_folder():
    """Where converted things wait until they have been copied. Only one at a time may work in it: (the folder, what holds it)"""
    base = Path.home() / "Library/Caches" if sys.platform == "darwin" else Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    cache = base / "nocturne/add"
    cache.mkdir(parents=True, exist_ok=True)
    held = open(cache / "lock", "w")
    try:
        import fcntl
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise Problem("Something is already being added in another window. Let that finish first.")
    except (ImportError, OSError):  # not every system and every home folder can do that
        pass
    return cache, held


def tidy(cache, wanted, there):
    """Takes away what was not finished, what is on the player already, and what nobody has come for in a week"""
    for f in cache.iterdir():
        old = f.name in there or f.name not in wanted and time.time() - f.stat().st_mtime > KEEP
        if re.fullmatch("[0-9a-f]{32}([.]part)?", f.name) and (old or f.suffix or f.name in wanted and not things.whole(f)):
            shutil.rmtree(f, ignore_errors=True)


def add(argv):
    """The command. Returns whether everything is there."""
    p = argparse.ArgumentParser(prog="nocturne add", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", nargs="+", metavar="FILE-OR-FOLDER")
    to = p.add_mutually_exclusive_group()
    to.add_argument("--to", metavar="FOLDER", help="where the player or its card appears on this computer, or any other folder")
    to.add_argument("--player", action="store_const", const="storage", dest="which", help="only onto the player's built-in storage")
    to.add_argument("--card", action="store_const", const="card", dest="which", help="only onto a memory card, in the player or in this computer")
    video.choices(p.add_argument_group("for films"))
    a, screen, spots = p.parse_args(argv), Screen(), []
    files, lists, problems = found(a.files)
    cache, held = cache_folder()
    with held:
        try:
            with places.folder(a.to) if a.to else places.player(a.which, screen.wait if screen.live else None) as spots:
                several, bad = looked_at(files, a, screen)
                for text in problems:
                    screen.say(f"Not added: {text}")
                bad += len(problems) + put(several, lists, spots, cache, screen)
        except KeyboardInterrupt:
            raise KeyboardInterrupt(unplug(spots, spots).replace("unplug it.", "unplug the player."))  # nobody has spoken of it yet
    used = [spot for spot in spots if any(t.place is spot and t.one in ORDER for t in several)]
    for spot in used:
        those = [t for t in several if t.place is spot and t.one in ORDER]
        screen.say(f"{counted(those)} {'is' if len(those) == 1 else 'are'} {spot.on}. {unplug(spots, used) if spot is used[-1] else ''}".rstrip())
    if not (several or lists or bad):
        bad = 1
        screen.say("There is nothing for the player in it.")
    elif bad:
        screen.say(f"{many(bad, 'file')} {'was' if bad == 1 else 'were'} not added: {'the reason is' if bad == 1 else 'the reasons are'} above.")
    return not bad


def unplug(spots, used):
    """What to do with the player now. If a drive is still in use, that comes first; otherwise what belongs to the one named last."""
    return next((s.after for s in [s for s in spots if s.held] + used[::-1]), "")


def looked_at(files, a, screen):
    """What the files are, and which of them are meant. Tells why others are not, and returns how many of those the person will miss"""
    several, stay, bad, keys, over = [], [], 0, {}, threading.Event()

    def look(f):
        if over.is_set():
            return None
        try:
            return things.seen(f[0], f[1], f[2] == ASKED, a.how, a.sound)
        except things.Missing:
            raise
        except (Problem, OSError) as e:
            return e
        except Exception as e:  # one strange file must not keep the others out
            return Problem(f"{f[0].name} can't be read ({type(e).__name__}: {e}).")
    with ThreadPoolExecutor(min(8, CORES)) as pool:
        try:
            looked = []
            for one in pool.map(look, files):
                looked.append(one)
                if screen.due():
                    screen.now(f"Looking at {many(len(files), 'file')}: {len(looked)}")
        except BaseException:
            over.set()  # those that have not begun are through at once
            for p in list(video.at_work):
                video.kill(p)
            raise
    for (path, _, who), t in zip(files, looked):
        if who == LISTED:  # that can be anything
            several += [t] if isinstance(t, things.Song) else []
        elif not isinstance(t, Exception):
            several.append(t)
        elif who == ASKED or path.suffix.lower()[1:] in things.MEANT:
            bad += 1
            screen.say(f"Not added: {reason(t)}")
        else:
            stay.append(path)
    several, more = chosen(several, {path: who for path, _, who in files if who not in (ASKED, LISTED)})
    result = []
    for t in several:
        key = t.key and (t.key, t.top, () if t.one == "film" else tuple(map(plain, t.folders)))
        if key in keys and key:
            keys[key].twins.append(t.path)
            screen.say(f"{t.shown} is the same {t.one} as {keys[key].shown}, so it is added once.")
        else:
            result.append(keys.setdefault(key, t) if key else t)
    along = {f for t in several for f in t.files[1:]}  # lyrics, for example
    stay = [f for f in stay + more if f not in along]
    if stay:
        screen.say(f"{many(len(stay), 'other file')} in the folders will stay out: {', '.join(f.name for f in stay[:3])}{', ...' * (len(stay) > 3)}")
    return result, bad


def chosen(several, came):
    """Which of the things from folders are meant for themselves: not the texts and pictures that lie beside songs and films. Makes the
    picture of an album its cover. came: the folder that was named, for each path. Returns those things, and the paths of what stays out"""
    beside, stay, result, covers = {}, [], [], {}
    for t in several:
        if t.path in came:
            beside.setdefault(t.path.parent, []).append(t)
    n = {folder: Counter(t.one for t in those) for folder, those in beside.items()}
    mixed = {came[t.path] for t in several if t.path in came and t.one != "book"}
    for t in several:
        here = n.get(t.path.parent, Counter())
        if t.path not in came or t.one == "song":
            result.append(t)
        elif t.one == "photo" and here["song"]:
            rank = things.COVERS.index(plain(t.path.stem)) if plain(t.path.stem) in things.COVERS else 9
            if t.folders and (rank < 9 or here["photo"] == 1):
                covers.setdefault(t.path.parent, []).append((rank, t.path, t))
            elif here["photo"] > here["song"] and not any(plain(x.path.stem) in things.COVERS for x in beside[t.path.parent]):
                result.append(t)
            else:
                stay.append(t.path)
        elif t.one == "photo" and (here["film"] and POSTERS.fullmatch(t.path.stem) or n.get(t.path.parent.parent, {}).get("song") and SCANS.fullmatch(t.path.parent.name)) \
                or t.one == "book" and (here["song"] or t.path.suffix.lower()[1:] in things.TEXTS + things.PAGES and came[t.path] in mixed) \
                or t.one == "film" and t.film["seconds"] < 4 and any(x.one == "photo" and x.path.stem == t.path.stem for x in beside[t.path.parent]):  # the moment around a photo, as an iPhone has it
            stay.append(t.path)
        else:
            result.append(t)
    for those in covers.values():
        those.sort(key=lambda x: x[:2])
        result.append(things.Cover(those[0][2]))
        stay += [path for _, path, _ in those[1:]]
    return result, stay


def put(several, lists, spots, cache, screen):
    """Gets the things to where they belong, and tells about it. Returns how many are not there at the end"""
    bad, todo = 0, []
    tops = sorted({t.top for t in several} | {things.Song.top for _ in lists})
    theres = [There(spot, tops) for spot in spots]
    things.Book.known = known(cache)
    for i, t in enumerate(several):
        if screen.due():
            screen.now(f"Looking at what is there already: {i + 1} of {len(several)}")
        for there in theres:
            t.there = t.find(there)
            if len(t.there) >= t.count:
                t.place = there.place
                break
        else:
            todo.append(t)
    already = [t for t in several if t.place]
    for those in together(already).values():
        if len(those) > lines_for(already):
            screen.say(f"{counted(those)} are there already: {those[0].there[0].parent}")
        else:
            for t in those:
                screen.say(f"{t.shown} is there already: {t.there[0]}" + (f" and {many(len(t.there) - 1, 'more part')}" if len(t.there) > 1 and t.one == "film" else ""))
    tidy(cache, *({t.waits(cache).name for t in those if t.key} for those in (todo, already)))
    ours, needs = {t.part(0).split("-")[0] for t in todo}, sum(t.size + CLUSTER for t in todo)
    rooms = [there.storage.room() - SPARE for there in theres]
    to = next((there for there, room in zip(theres, rooms) if room >= needs), theres[rooms.index(max(rooms))])
    room = to.clear(tops, ours) + to.storage.room() - SPARE
    for there in theres:
        if there is not to:
            there.clear(tops, ())
    fit, missing = [], needs - room
    for t in todo:
        t.there, t.copying = t.find(to), EACH + t.size / to.place.speed
        if t.size + CLUSTER <= room:
            fit.append(t)
            room -= t.size + CLUSTER
        else:
            bad += 1
            screen.say(f"Not added: {t.shown} needs about {size_of(t.size)}, and there is no room for it.")
    if missing > 0:
        screen.say(f"There is not enough room for everything: about {size_of(missing)} more would have to be free.")
    if fit:
        for t in fit:
            if t.count > 1 and t.one == "film":
                screen.say(f"{t.shown} is longer than one file can hold. It becomes {t.count} parts, and the player shows one after the other.")
        time_needed = max(sum(t.making * t.cost for t in fit) / AT_ONCE, max(t.making for t in fit), sum(t.copying for t in fit)) + fit[-1].copying
        screen.say(f"{counted([t for t in fit if t.one in ORDER] or fit)}, about {size_of(sum(t.size for t in fit))}, for {to.place.name}. That may take {time_of(time_needed)}.")
        bad += do(fit, Work(fit, to, cache), screen)
    for path, folders, songs in lists:
        bad += put_list(path, folders, songs, several, to, cache, screen)
    return bad


def known(cache):
    """What became of the books that were converted before"""
    try:
        lines = [line.rstrip("\n").split(" ", 2) for line in open(cache / "books", encoding="utf-8")]
        return {key: (int(size), name) for key, size, name in lines}
    except (OSError, ValueError):
        return {}


def together(several):
    """Those of a kind that go into the same folder"""
    groups = {}
    for t in several:
        groups.setdefault((t.one, tuple(map(plain, t.folders))), []).append(t)
    return groups


def lines_for(several):
    return LINES if len(several) < FULL else 1


def do(several, work, screen):
    """Waits for the work and tells about it. Returns how many did not arrive."""
    bad, begun, groups, lines = 0, time.time(), together(several), lines_for(several)
    left = {key: len(those) for key, those in groups.items()}
    try:
        for _ in several:
            t = None
            while not t and not (work.over and not work.through):
                t = work.next(.5)
                if screen.due():
                    screen.now(how_far(several, begun))
            if not t or isinstance(t.problem, (Stopped, Lost)):
                break
            key = t.one, tuple(map(plain, t.folders))
            left[key] -= 1
            if t.problem:
                bad += 1
                screen.say(f"Not added: {t.shown + ': ' if isinstance(t.problem, Full) else ''}{reason(t.problem)}")
            else:
                t.place = work.there.place
                if len(groups[key]) <= lines and t.one != "cover":
                    for i in sorted(t.there)[:None if t.one == "film" else 1]:
                        screen.say(f"{t.shown} -> {t.there[i]}  ({size_of(t.size)})")
                for note in t.notes:
                    screen.say(f"  {t.shown + ': ' if len(groups[key]) > lines else ''}{note}")
            came = [t for t in groups[key] if t.place] if not left[key] and len(groups[key]) > lines else []
            if came:
                screen.say(f"{counted(came)} -> {came[0].there[0].parent}  ({size_of(sum(t.size for t in came))})")
    finally:
        work.stop()
        screen.now("") if screen.live else None
    if work.lost:
        raise work.lost
    return bad


def put_list(path, folders, songs, several, to, cache, screen):
    """Writes a playlist anew, with the names that its songs have on the player. Returns 1 if it is not there at the end"""
    where = {os.path.realpath(path): t.there[0] for t in several if t.place and t.one == "song" for path in (t.path, *t.twins)}
    name, lines = legal(path.stem) or "Playlist", []
    for said, f in songs:
        there = where.get(os.path.realpath(f)) if f else None
        lines.append(there.relative_to(there.parts[0]).as_posix() if there else said)
    here = sum(1 for _, f in songs if f and os.path.realpath(f) in where)
    if not here:
        screen.say(f"Not added: {path.name}: none of its songs is on this computer." if songs else f"Not added: {path.name} has no songs.")
        return 1
    new = cache / "playlist"
    new.write_text("\n".join(["#EXTM3U", *lines, ""]), "utf-8")
    folder = to.folder(things.Song.top, folders)
    same = to.alike(folder, new.stat().st_size).get(sample_of(new))
    if same:
        screen.say(f"{path.name} is there already: {same}")
    else:
        screen.say(f"{path.name} -> {to.storage.put(new, folder, name + '.m3u8', 'playlist', lambda done: None)}  ({many(here, 'song')})")
    if here < len(songs):
        screen.say(f"  {len(songs) - here} of its songs are not on this computer, or could not be added.")
    return 0


SIGNALS = [getattr(signal, n) for n in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, n)]


def stop(*_):
    """Somebody wants it to end. Once is enough: what is still to be done then takes a moment, and must not be left out."""
    for s in SIGNALS:
        signal.signal(s, lambda *_: os.write(2, b"\nOne moment, please: the drive is still in use.\n"))
    raise KeyboardInterrupt


def main(argv=None):
    try:
        for s in SIGNALS:
            signal.signal(s, stop)
        if hasattr(os, "nice"):
            os.nice(max(0, 10 - os.nice(0)))  # the computer stays usable meanwhile
        sys.exit(not add(sys.argv[1:] if argv is None else argv))
    except (Problem, OSError) as e:
        sys.exit(f"Problem: {reason(e)}")
    except KeyboardInterrupt as e:
        sys.exit(f"\nStopped. The same command goes on where it was. {e}".rstrip())


if __name__ == "__main__":
    main()
