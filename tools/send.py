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

import findmusic
import places
import stock
import things
import video
from levels import named, own_name
from storage import SPARE, Full, Lost, legal, legal_folders, plain, sample_of
from usb import Problem, reason
from video import time_of

CORES = os.cpu_count() or 1
AT_ONCE = min(16, CORES)  # so many processors work for it; a film takes several of them
WAITING, FEW = 7, 500e6  # so many things that are converted may wait for being copied, or more, if they have not so many bytes together
CLUSTER = 1 << 15       # bytes: a file takes up so much more than it has, at most
EACH = 0.2              # seconds that every file takes, however small it is
LINES, FULL = 3, 60     # of so many that go into one folder each gets a line, of more all together; and if there are so many in all, a folder has one line
REASONS = 10            # so many are said once more at the end
ORDER = "film", "song", "photo", "book"
# What becomes of things, in the table at the end: of many, and it says "it" of a single one
ADDED, ALREADY, TWICE, MISSED, NO_ROOM = "added", "there already", "the same as another one", "not added", "not added, as there is no room"
PACKED, BESIDE, NOTHING, HIDDEN = "left out, unpack them first", "left out, added only if you name them", "left out, nothing for the player", "left out"
FATES = ADDED, ALREADY, TWICE, MISSED, NO_ROOM, PACKED, BESIDE, NOTHING, HIDDEN
NOT_MEANT = {"thumbs.db", "desktop.ini", "$recycle.bin", "recycler", "recycled", "system volume information", "__macosx", "lost+found", "@eadir", "#recycle"}
# Folders that a system and its programs have for themselves: nobody means the pictures and sounds in them. Some have names that people give, too: then this lies in them
SYSTEM = {**dict.fromkeys(("program files", "program files (x86)", "programdata", "appdata", "application data", "local settings"), ""),
          "windows": "system32", "winnt": "system32", "library": "caches"}
SIGNS = {"internet explorer", "windows nt"}, {"temporary internet files"}  # with all of one of these in it a folder is one, whatever that Windows calls it in its language
POSTERS = re.compile(r"(.*-)?(poster|fanart|backdrop|banner|thumb|landscape|clearart|clearlogo|logo|disc|cover|folder)\d*", re.I)  # that programs put beside films
SCANS = re.compile(r"scans?|covers?|artworks?|booklets?|art|inlays?", re.I)  # folders with pictures that belong to an album


ASKED, LISTED = "the person", "a playlist"


class Stopped(Exception):
    """Somebody wants it to end now."""


def many(n, what):
    return f"{n:,} {what}" + "s" * (n != 1)


def size_of(n):
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{round(n / 1e6)} MB" if n >= 1e6 else f"{max(1, round(n / 1e3))} KB"


def counted(several):
    """3 films, 12 songs and 1 photo"""
    n = Counter(t.one for t in several)
    texts = [many(n[one], one) for one in ORDER if n[one]] or [many(len(several), "file")]
    return " and ".join([", ".join(texts[:-1])] * (len(texts) > 1) + texts[-1:])


class Result:
    """What became of everything that was meant"""

    def __init__(self, screen):
        self.screen, self.rows = screen, {}  # {(what became of it, what it is): [names, or the reasons of those that are missed]}

    def note(self, what, one, *names):
        if names:
            self.rows.setdefault((what, one), []).extend(names)

    def miss(self, why):
        """The person has to know that at once, and again at the end"""
        self.screen.say(f"Not added: {why}")
        self.note(MISSED, "file", why)

    def missed(self):
        """Is there anything that the person wanted to have on the player, and that is not there?"""
        return any(what in (MISSED, NO_ROOM) for what, _ in self.rows)

    def table(self):
        """A line for each kind, and below it the reasons. If one line were all, there is nothing to say that was not said before"""
        kinds, lines = (*ORDER, "cover", "playlist"), []
        for what, one in sorted(self.rows, key=lambda row: (FATES.index(row[0]), kinds.index(row[1]) if row[1] in kinds else 9, row[1])):
            names, those = self.rows[what, one], ""
            if what == MISSED:
                more = [f"and {len(names) - REASONS:,} more, each with its reason above"] * (len(names) > REASONS)
                those = "".join(f"\n{'':26}{why}" for why in names[:REASONS] + more)
            elif what not in (ADDED, ALREADY):
                called = sorted(set(names), key=natural)
                those = " " + ", ".join(name if len(name) < 40 else name[:36] + "..." for name in called[:3]) + ", ..." * (len(called) > 3)
            lines.append(f"{len(names):>8,} {one + 's' * (len(names) != 1):<16} {what if len(names) > 1 else what.replace('them', 'it')}{':' * bool(those)}{those}")
        return lines if len(lines) > 1 else []


# ---------- what is meant, and what is there ----------

def natural(name):
    """Sorts "Part 2" before "Part 10", as the player does"""
    return [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.split(r"([0-9]+)", plain(name)) if x]


def stays_out(folder):
    """What a folder counts as that stays out with all that is in it: it belongs to a system or a program, or a phone hides it. None: it is meant"""
    there, sign = set(map(str.lower, os.listdir(folder))), "contents" if folder.suffix.lower() == ".app" else SYSTEM.get(folder.name.lower())
    if any(signs <= there for signs in SIGNS) or sign is not None and (not sign or sign in there):
        return "system folder"
    return "hidden item" if ".nomedia" in there else None


def inside(path, seen, out, problems):
    """The files in a folder and in those inside it, with the names of the folders. A folder that leads back to one of those is left out. What nobody
    sees in a folder and what belongs to a system gets into out, {what it is: [names]}; why a folder can't be read, into problems"""
    here = path.stat()
    if (here.st_dev, here.st_ino) in seen:
        return
    seen.add((here.st_dev, here.st_ino))
    for name in sorted(os.listdir(path), key=natural):
        if name.startswith(".") or name.lower() in NOT_MEANT:
            out.setdefault("hidden item", []).append(name)
        elif (path / name).is_dir():
            try:
                kind = stays_out(path / name)
                if kind:
                    out.setdefault(kind, []).append(name)
                    continue
                for f, folders in inside(path / name, seen, out, problems):
                    yield f, (name, *folders)
            except OSError as e:
                problems.append(f"{path / name} can't be read: {e.strerror or e}.")
        elif (path / name).is_file():
            yield path / name, ()


def found(names):
    """All the files that are meant: [(path, its folders, who has named it)]: ASKED, a playlist, or the folder that was named instead; the
    playlists: [(path, its folders, its songs)]; what nobody means, {what it is: [names]}; and why others can't be read"""
    files, lists, out, problems, seen = [], [], {}, [], set()
    for path in map(Path, names):
        try:
            if path.is_dir():
                own = own_name(path)
                files += [(f, named((own, *folders)), path) for f, folders in inside(path, seen, out, problems)]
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
            + [f for name, f in once.items() if name not in those], lists, out, problems)  # what is in one of the folders need not be there a second time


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

    def follow(self, several, screen):
        """Somebody has moved a folder on the player, or an earlier version had another place for it. So if there is none where it would be, but one of the same
        name has most of what goes into it, then that is its place"""
        called, groups = {}, {}
        for path in self.length:
            called.setdefault((path.parts[0], plain(path.parent.name)), {})[path.parent] = True
        for t in several:
            if t.folders and not t.anywhere:
                groups.setdefault((t.top, *map(plain, t.folders)), []).append(t)
        for i, (key, those) in enumerate(groups.items()):
            if screen.due():
                screen.now(f"Looking for folders that were moved: {i + 1} of {len(groups)}")
            own = self.folder(those[0].top, those[0].folders)
            others = called.get((own.parts[0], plain(own.name)), {})
            if own not in others:
                self.paths[key] = next((place for place in others if self.has_most(those, key, place)), own)

    def has_most(self, those, key, place):
        """Is most of these in this folder? Names and lengths are known already, and only if they fit, something is read. What is converted has another length"""
        def most(fits):
            return 2 * sum(bool(fits(t)) for t in those) > len(those)

        def listed(t):
            return t.key or any(self.length[path] == t.size for path in self.names.get((place, things.without_number(t.name)), ()))
        self.paths[key] = place
        return most(listed) and most(lambda t: t.find(self))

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
    """Converts things and copies them at the same time, until all are through or it is stopped. stays: how many bytes of what it makes may stay on this computer"""

    def __init__(self, several, there, cache, stays):
        self.there, self.cache, self.stays = there, cache, stays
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
        if t.made and not t.problem:
            if t.size <= self.stays:
                self.stays -= t.size
            else:
                shutil.rmtree(t.waits(self.cache), ignore_errors=True)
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
        return time.time() - self.last > (.2 if self.live else 20)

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
    result = Result(screen)
    files, lists, out, problems = found(a.files)
    for one, names in out.items():
        result.note(HIDDEN, one, *names)
    cache, held = stock.folder()
    with held:
        try:
            with places.folder(a.to) if a.to else places.player(a.which, screen.wait if screen.live else None) as spots:
                several = looked_at(files, a, result)
                for text in problems:
                    result.miss(text)
                put(several, lists, spots, cache, result)
                for spot in spots:
                    if spot.card and any(t.place is spot and t.one == "song" for t in several):
                        try:
                            song_lists(spot, screen)
                        except OSError as e:  # the player does it, too
                            screen.say(f"No lists for Find music: {reason(e)}. The player makes them itself.")
        except KeyboardInterrupt:
            raise KeyboardInterrupt(unplug(spots, spots).replace("unplug it.", "unplug the player."))  # nobody has spoken of it yet
    return the_end(several, lists, spots, result)


def the_end(several, lists, spots, result):
    """Says what became of everything, and what to do with the player now. Returns whether all is there"""
    say, used = result.screen.say, [spot for spot in spots if any(t.place is spot and t.one in ORDER for t in several)]
    for line in result.table():
        say(line)
    for spot in used:
        those = [t for t in several if t.place is spot and t.one in ORDER]
        say(f"{counted(those)} {'is' if len(those) == 1 else 'are'} {spot.on}.")
    nothing = not (several or lists or result.missed())
    if nothing:
        say("There is nothing for the player in it.")
    after = unplug(spots, used or spots)
    if after:
        say(after)
    return not (nothing or result.missed())


LISTS = """Find music on the player needs lists of all songs on a card. With thousands of them the player takes minutes for that when they are new, and
this computer much less. `nocturne add` makes these lists, too; this command is for songs that came onto the card in another way."""


def song_lists(spot, screen):
    """Makes the lists for Find music on a card in this computer. Returns how many songs there are, and what to say about it"""
    def told(songs, of):
        if screen.due():
            screen.now(f"Lists for Find music: {songs:,} of {of:,} songs" if songs else f"Lists for Find music: looking for songs, {of:,} so far")
    songs, read, written = findmusic.bring(spot.storage.root, told)
    if songs <= findmusic.FEW:
        return songs, "The player knows so few in a moment and needs no lists from here."
    return songs, f"The lists for Find music are {'on the card' if written else 'right already'}."


def make_lists(argv):
    """The command nocturne lists."""
    p = argparse.ArgumentParser(prog="nocturne lists", description=LISTS)
    p.add_argument("folder", nargs="?", metavar="FOLDER", help="where the card appears on this computer, if that is not found out by itself")
    a, screen = p.parse_args(argv), Screen()
    with places.folder(a.folder) if a.folder else places.card() as spots:
        songs, said = song_lists(spots[0], screen)
    screen.say(f"{songs:,} song{'s' * (songs != 1)}. {said} {spots[0].after}".rstrip())
    return True


def clean(argv):
    """The command nocturne clean."""
    argparse.ArgumentParser(prog="nocturne clean", description="Deletes what was converted for a player and is kept here for the next one. Your own files stay.").parse_args(argv)
    cache, held = stock.folder()
    with held:
        n = stock.clear(cache)
    Screen().say(f"{size_of(n)} of converted files are deleted. Your own files are as they were." if n else "There is nothing to delete.")
    return True


def unplug(spots, used):
    """What to do with the player now. If a drive is still in use, that comes first; otherwise what belongs to the one named last."""
    return next((s.after for s in [s for s in spots if s.held] + used[::-1]), "")


def looked_at(files, a, result):
    """What the files are, and which of them are meant. Tells why others are not"""
    several, over, screen = [], threading.Event(), result.screen

    def look(f):
        if over.is_set():
            return None
        try:
            return things.seen(f[0], f[1], f[2] == ASKED, a.how, a.sound, a.subtitles)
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
    along = {f for t in looked if isinstance(t, things.Thing) for f in t.files[1:] + t.beside}  # lyrics, for example
    for (path, _, who), t in zip(files, looked):
        if path in along and isinstance(t, Exception):
            continue
        if who == LISTED:  # that can be anything
            several += [t] if isinstance(t, things.Song) else []
        elif not isinstance(t, Exception):
            several.append(t)
        elif who == ASKED or path.suffix.lower()[1:] in things.MEANT:
            result.miss(reason(t))
        elif isinstance(t, things.Packed):
            result.note(PACKED, "archive", path.name)
        else:
            result.note(NOTHING, "other file", path.name)
    return without_twins(chosen(several, {path: who for path, _, who in files if who not in (ASKED, LISTED)}, along, result), result)


def without_twins(several, result):
    """What is the same as another one in the same folder is added once. Two users of a computer may both have an album, and on the player that is one folder"""
    def into(t):
        return t.top, () if t.one == "film" else tuple(map(plain, t.folders))

    def like(t):
        return *into(t), plain(t.name), t.size
    alike, first, twins = Counter(like(t) for t in several if not t.key), {}, []
    for t in several:
        what = t.key or alike[like(t)] > 1 and (t.size, sample_of(t.path))
        other = first.setdefault((what, *into(t)), t) if what else t
        if other is not t:
            twins.append((t, other))
            other.twins.append(t.path)
            if len(t.files) > len(other.files):  # only this one has lyrics
                other.files[1:], other.count = t.files[1:], t.count
            result.note(TWICE, t.one, t.shown)
    for t, other in twins if len(twins) <= LINES else []:
        result.screen.say(f"{t.shown} is the same {t.one} as {other.shown if other.shown != t.shown else 'another one of that name'}, so it is added once.")
    if len(twins) > LINES:
        result.screen.say(f"{counted([t for t, _ in twins])} are the same as others, so they are added once.")
    gone = {id(t) for t, _ in twins}
    return [t for t in several if id(t) not in gone]


def chosen(several, came, along, result):
    """Which of the things from folders are meant for themselves: not the texts and pictures that lie beside songs and films. Makes the
    picture of an album its cover. came: the folder that was named, for each path. along: paths of what goes into another thing"""
    beside, stay, meant, covers = {}, [], [], {}
    for t in several:
        if t.path in came:
            beside.setdefault(t.path.parent, []).append(t)
    n = {folder: Counter(t.one for t in those) for folder, those in beside.items()}
    mixed = {came[t.path] for t in several if t.path in came and t.one != "book"}
    for t in several:
        here = n.get(t.path.parent, Counter())
        if t.path not in came or t.one == "song":
            meant.append(t)
        elif t.one == "photo" and here["song"]:
            rank = things.COVERS.index(plain(t.path.stem)) if plain(t.path.stem) in things.COVERS else 9
            if t.folders and (rank < 9 or here["photo"] == 1):
                covers.setdefault(tuple(map(plain, t.folders)), []).append((rank, t.path, t))
            elif here["photo"] > here["song"] and not any(plain(x.path.stem) in things.COVERS for x in beside[t.path.parent]):
                meant.append(t)
            else:
                stay.append(t)
        elif t.one == "photo" and (here["film"] and POSTERS.fullmatch(t.path.stem) or n.get(t.path.parent.parent, {}).get("song") and SCANS.fullmatch(t.path.parent.name)) \
                or t.one == "book" and (here["song"] or t.path.suffix.lower()[1:] in things.TEXTS + things.PAGES and came[t.path] in mixed) \
                or t.one == "film" and t.film["seconds"] < 4 and any(x.one == "photo" and x.path.stem == t.path.stem for x in beside[t.path.parent]):  # the moment around a photo, as an iPhone has it
            stay.append(t)
        else:
            meant.append(t)
    for those in covers.values():
        those.sort(key=lambda x: x[:2])
        meant.append(things.Cover(those[0][2]))
        stay += [t for _, _, t in those[1:]]
    for t in stay:
        if t.path not in along:
            result.note(BESIDE, {"book": "text", "photo": "picture"}.get(t.one, t.one), t.shown)
    return meant


def put(several, lists, spots, cache, result):
    """Gets the things to where they belong, and tells about it"""
    say, tops = result.screen.say, sorted({t.top for t in several} | {things.Song.top for _ in lists})
    theres = [There(spot, tops) for spot in spots]
    things.Book.known = known(cache)
    for there in theres:
        there.follow(several, result.screen)
    todo = not_there(several, theres, result)
    needs, rooms = sum(t.size + CLUSTER for t in todo), [there.storage.room() - SPARE for there in theres]
    to = next((there for there, room in zip(theres, rooms) if room >= needs), theres[rooms.index(max(rooms))])
    room = to.clear(tops, {t.part(0).split("-")[0] for t in todo}) + to.storage.room() - SPARE
    for there in theres:
        if there is not to:
            there.clear(tops, ())
    fit = fitting(todo, to, room, result)
    if needs > room:
        say(f"There is not enough room for everything: about {size_of(needs - room)} more would have to be free.")
    if fit:
        for t in fit:
            if t.count > 1 and t.one == "film":
                say(f"{t.shown} is longer than one file can hold. It becomes {t.count} parts, and the player shows one after the other.")
        stays = made_before(fit, cache)
        time_needed = max(sum(t.making * t.cost for t in fit) / AT_ONCE, max(t.making for t in fit), sum(t.copying for t in fit)) + fit[-1].copying
        say(f"{counted([t for t in fit if t.one in ORDER] or fit)}, about {size_of(sum(t.size for t in fit))}, for {to.place.name}. That may take {time_of(time_needed)}.")
        do(fit, Work(fit, to, cache, stays), result)
    put_lists(lists, several, to, cache, result)


def not_there(several, theres, result):
    """Those of the things that are not on the player yet. Tells about the others"""
    todo, screen = [], result.screen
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
    for one in (*ORDER, "cover"):
        those = [t for t in several if t.place and t.one == one]
        result.note(ALREADY, one, *(t.shown for t in those))
        if len(those) > LINES:
            screen.say(f"{many(len(those), one)} are there already: {os.path.commonpath([t.there[0].parent for t in those])}")
            continue
        for t in those:
            screen.say(f"{t.shown} is there already: {t.there[0]}" + (f" and {many(len(t.there) - 1, 'more part')}" if len(t.there) > 1 and t.one == "film" else ""))
    return todo


def fitting(todo, to, room, result):
    """Those for which there is room. Tells about the others"""
    fit, late, say = [], [], result.screen.say
    for t in todo:
        t.there, t.copying = t.find(to), EACH + t.size / to.place.speed
        here = t.size + CLUSTER <= room
        (fit if here else late).append(t)
        room -= t.size + CLUSTER if here else 0
    for t in late:
        result.note(NO_ROOM, t.one, t.shown)
        if len(late) <= LINES:
            say(f"Not added: {t.shown} needs about {size_of(t.size)}, and there is no room for it.")
    if len(late) > LINES:
        say(f"Not added: {counted(late)}, as there is no room for them.")
    return fit


def made_before(fit, cache):
    """What was made for another player takes no time now. Returns how many bytes of what is made for this one can stay for the next"""
    names = {t.waits(cache).name for t in fit if t.key}
    new = [t for t in fit if t.to_make() and not t.waits(cache).is_dir()]
    for t in fit:
        t.making = t.making if t in new else 0
    return stock.tidy(cache, names, sum(t.size for t in new))


def known(cache):
    """What became of the books that were converted before"""
    try:
        lines = [line.rstrip("\n").split(" ", 3) for line in open(cache / things.KNOWN_BOOKS, encoding="utf-8")]
        return {key: (int(size), int(files), name) for key, size, files, name in lines}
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


def do(several, work, result):
    """Waits for the work and tells about it"""
    begun, groups, lines, screen = time.time(), together(several), lines_for(several), result.screen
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
                result.miss(f"{t.shown + ': ' if isinstance(t.problem, Full) else ''}{reason(t.problem)}")
            else:
                t.place = work.there.place
                result.note(ADDED, t.one, t.shown)
                if len(groups[key]) <= lines and t.one != "cover":
                    for i in sorted(t.there)[:None if t.one == "film" else 1]:
                        screen.say(f"{t.shown} -> {t.there[i]}  ({size_of(t.size)})")
                for note in t.notes:
                    screen.say(f"  {t.shown + ': ' if len(groups[key]) > lines else ''}{note}")
            came = [t for t in groups[key] if t.place] if not left[key] and len(groups[key]) > lines else []
            if came:
                screen.say(f"{counted(came)} -> {came[0].there[0].parent}  ({size_of(sum(t.size for t in came))})")
        text = video.hint([t.film for t in several if t.one == "film" and t.place])
        if text:
            screen.say(text)
    finally:
        work.stop()
        screen.now("") if screen.live else None
    if work.lost:
        raise work.lost


def put_lists(lists, several, to, cache, result):
    """Writes the playlists anew, with the names that their songs have on the player"""
    screen, lacking, places_of, written = result.screen, 0, {ADDED: [], ALREADY: []}, set()
    where = {os.path.realpath(path): t.there[0] for t in several if t.place and t.one == "song" for path in (t.path, *t.twins)}
    for i, (path, folders, songs) in enumerate(lists):
        if screen.due():
            screen.now(f"Playlists: {i} of {len(lists)}")
        there = [where.get(os.path.realpath(f)) if f else None for _, f in songs]
        here = len(songs) - there.count(None)
        if not here:
            result.miss(f"{path.name}: none of its songs is on this computer." if songs else f"{path.name} has no songs.")
            continue
        new = cache / "playlist"
        new.write_text("\n".join(["#EXTM3U", *(at.relative_to(at.parts[0]).as_posix() if at else said for at, (said, _) in zip(there, songs)), ""]), "utf-8")
        folder = to.folder(things.Song.top, folders)
        if (folder, new.read_bytes()) in written:
            result.note(TWICE, "playlist", path.name)
            continue
        written.add((folder, new.read_bytes()))
        same = to.alike(None, new.stat().st_size).get(sample_of(new))  # it says where its songs are, so its own place does not count
        at = same or to.storage.put(new, folder, (legal(path.stem) or "Playlist") + ".m3u8", "playlist", lambda done: None)
        result.note(ALREADY if same else ADDED, "playlist", path.name)
        places_of[ALREADY if same else ADDED].append(at.parent)
        lacking += len(songs) - here
        if len(lists) <= LINES:
            screen.say(f"{path.name} is there already: {same}" if same else f"{path.name} -> {at}  ({many(here, 'song')})")
    if len(lists) > LINES:
        for what, folders in places_of.items():
            if folders:
                screen.say(f"{many(len(folders), 'playlist')} {'->' if what == ADDED else 'are there already:'} {os.path.commonpath(folders)}")
    if lacking:
        screen.say(f"  {many(lacking, 'song')} of the playlists {'is' if lacking == 1 else 'are'} not on this computer, or could not be added.")


SIGNALS = [getattr(signal, n) for n in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, n)]


LIBRARY = os.path.dirname(os.__file__), "<frozen"  # where the code comes from that is not ours, but Python's


def stop(_, where):
    """Somebody wants it to end. Once is enough: what is still to be done then takes a moment, and must not be left out.
    Python's own code may be taking a lock just now. If it ended there, the lock would stay closed in some versions (3.14), and other threads would wait for it
    for ever. So that code has a hundredth of a second to come back to ours, and another one, unless it stands still: then it only waits for something"""
    for s in SIGNALS:
        signal.signal(s, lambda *_: os.write(2, b"\nOne moment, please: the drive is still in use.\n"))
    at = where, where.f_lasti
    if where.f_code.co_filename.startswith(LIBRARY) and at != stop.at and hasattr(signal, "setitimer"):
        stop.at = at
        signal.signal(signal.SIGALRM, stop)
        signal.setitimer(signal.ITIMER_REAL, .01)
    else:
        raise KeyboardInterrupt


stop.at = None


def main(argv=None, command=add, get=lambda *what: None):
    """get: installs a program on this computer, if that can be done. Then the command begins anew"""
    argv = sys.argv[1:] if argv is None else argv
    try:
        for s in SIGNALS:
            signal.signal(s, stop)
        if hasattr(os, "nice"):
            os.nice(max(0, 10 - os.nice(0)))  # the computer stays usable meanwhile
        try:
            sys.exit(not command(argv))
        except things.Missing:  # nothing was done yet
            get("ffmpeg")
            sys.exit(not command(argv))
    except (Problem, OSError) as e:
        sys.exit(f"Problem: {reason(e)}")
    except KeyboardInterrupt as e:
        sys.exit(f"\nStopped. The same command goes on where it was. {e}".rstrip())


if __name__ == "__main__":
    main()
