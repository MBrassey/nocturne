#!/usr/bin/env python3
"""Makes videos ready for the player, with ffmpeg: whatever that can read becomes a file that the player shows at its best.

  tools/video.py FILE... [-o FOLDER]

The new files go into FOLDER, for example the folder Videos of the player, otherwise into the one you are in."""
import argparse
import errno
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from fractions import Fraction
from functools import lru_cache
from html import unescape
from pathlib import Path

from storage import legal, numbered, plain
from usb import Problem, how_to_install, reason

try:
    import resource
except ImportError:
    resource = None

# What the player does best (measured: docs/dev/videos.md). It turns wide pictures by itself.
LONG, SHORT = 160, 128  # the display. Films fill it: what does not fit is cut off at two sides
CUT = 1 / 12            # if that is more than this, the file has the whole film as well, and the menu on the player a choice
RATE = 30               # pictures in a second at most
QUALITY, HZ = 3, 44100
LOUD = -14              # LUFS, about as loud as songs are
AHEAD = 0.2             # seconds that the sound comes earlier in the file: the player has it when a card is slow
PIECE = 2048            # so much sound at a time
VIDEO = f"-c:v mjpeg -q:v {QUALITY} -huffman default".split()  # the same codes in every picture: nothing to prepare
SOUND = f"-c:a adpcm_ima_wav -ar {HZ} -ac 2".split()
BYTES, SOUND_BYTES = 0.3, 45000  # for each pixel, and for each second of sound
LARGEST = 0xfffff000    # bytes: no file that the player reads has more
MOST = LARGEST - (1 << 20)  # then the next one is begun
USUAL = [Fraction(n, d) for n, d in ((24000, 1001), (24, 1), (25, 1), (30000, 1001), (30, 1), (48, 1), (50, 1), (60000, 1001), (60, 1))]
PROBE = "-probesize 50M -analyzeduration 20M".split()  # recordings of television tell late what is in them
NEVER = set("avisynth vapoursynth tty bin xbin adf idf txd sdp rtp rtsp sap lavfi".split())  # see forms()
PATIENCE = 600          # seconds without a new picture: then it hangs
RATES = 8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000
MARK = b"NOCT"          # the chunk in the head of a file that says what it was made from
LETTERS = 12            # pixels: the height of a line of subtitles. Smaller ones cannot be read, of larger ones there is no room for enough
LANGUAGES = {two: (set(three.split("/")), name) for two, three, name in (x.split() for x in (
    "ar ara Arabic;bg bul Bulgarian;ca cat Catalan;cs cze/ces Czech;da dan Danish;de ger/deu German;el gre/ell Greek;en eng English;es spa Spanish;et est Estonian;fa per/fas Persian;"
    "fi fin Finnish;fr fre/fra French;he heb Hebrew;hi hin Hindi;hr hrv Croatian;hu hun Hungarian;id ind Indonesian;it ita Italian;ja jpn Japanese;ko kor Korean;lt lit Lithuanian;"
    "lv lav Latvian;nl dut/nld Dutch;no nor/nob/nno Norwegian;pl pol Polish;pt por Portuguese;ro rum/ron Romanian;ru rus Russian;sk slo/slk Slovak;sl slv Slovenian;sr srp Serbian;"
    "sv swe Swedish;th tha Thai;tr tur Turkish;uk ukr Ukrainian;vi vie Vietnamese;zh chi/zho Chinese").split(";"))}


class Full(Problem):
    """The new file is too large, for this folder or for any"""


class NoFilm(Problem):
    """There are no pictures in it that move. found: what ffprobe has said about it, for those who can use it all the same"""
    found = [], {}


at_work = set()  # every ffmpeg that runs


def begin(*command, **how):
    """Starts ffmpeg, or another program that reads what may be a trap. Ctrl+C is not for it: ffmpeg would end as if the film were over.
    Who has started it ends it."""
    p = subprocess.Popen(list(map(str, command)), **{"stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "start_new_session": True, **how})
    at_work.add(p)
    if resource and hasattr(resource, "prlimit"):  # a file that lies about its size must not take all the memory of the computer (Linux)
        most = max(4 << 30, os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") * 3 // 4)
        try:
            resource.prlimit(p.pid, resource.RLIMIT_AS, (most, most))
        except (ValueError, OSError):  # it has ended already, or may have less
            pass
    return p


def kill(p):
    """With all that it has started itself"""
    try:
        os.killpg(p.pid, signal.SIGKILL) if hasattr(os, "killpg") and p.returncode is None else p.kill()
    except (ProcessLookupError, PermissionError):
        p.kill()


def end(*several):
    for p in several:
        kill(p)
    for p in several:
        p.wait()
        at_work.discard(p)


def ff(program, *args, data=None):
    """Runs ffmpeg or ffprobe to the end, if that comes. data: what there is to read from pipe:0"""
    return run(program, "-hide_banner", *args, data=data)


def run(*command, data=None):
    p = begin(*command, stdin=subprocess.DEVNULL if data is None else subprocess.PIPE, stderr=subprocess.PIPE)
    with p.stdout, p.stderr:
        try:
            out, said = p.communicate(data, timeout=PATIENCE)
        except subprocess.TimeoutExpired:
            out, said = b"", b"It took too long."
        finally:
            end(p)
    return subprocess.CompletedProcess(command, p.returncode, out.decode("utf-8", "replace"), said.decode("utf-8", "replace"))


@lru_cache(None)
def forms():
    """The kinds of files that ffmpeg may open: not scripts, which it would run, nor texts, which it would draw"""
    there = set(re.findall(r"^ D[ E] {1,2}(\S+)", ff("ffmpeg", "-demuxers").stdout, re.M)) - NEVER
    return ["-format_whitelist", ",".join(sorted(there))] if there else []


def file(path):
    return [*PROBE, *forms(), "-i", f"file:{path}"]  # and not what else a name could mean, like http://


@lru_cache(None)
def known():
    """The kinds of pictures and sound that this ffmpeg can read: some are built without the usual ones"""
    return set(re.findall(r"^ D.{5} (\S+)", ff("ffmpeg", "-codecs").stdout, re.M))


LOCKS = [bytes.fromhex(x) for x in ("fbb3112223bdd211b4b700a0c955fc6e", "14e68a292226174cb935dae07ee9289c", "338505438169e6499b74ad12cb86d58c")]


def protected(path):
    """Is it locked for all but one shop or program? ffmpeg does not always say so, and makes garbage of it."""
    size = path.stat().st_size
    with open(path, "rb") as f:
        b, at = f.read(1 << 20), 0
        if re.match(b"....(ftyp|moov|mdat|free|skip|wide)", b, re.S):  # MPEG-4: "moov" tells, often at the end
            for _ in range(100000):
                f.seek(at)
                n, name, more = struct.unpack(">I4sQ", f.read(16).ljust(16, b"\0"))
                n = more if n == 1 else n
                if name == b"moov":
                    f.seek(at)
                    return bool(re.search(b"stsd.{12}(encv|enca|drm[ist]|aav[dx])", f.read(min(n, 1 << 26)), re.S))
                at += n
                if n < 8 or at >= size:
                    break
            return False
    if b.startswith(b"\x30\x26\xb2\x75\x8e\x66\xcf\x11"):  # WMV
        return any(x in b for x in LOCKS)
    for step, at in (188, 0), (192, 4):  # television, and the discs that came after the DVD: each packet says it
        if len(b) > 10 * step and set(b[at::step]) == {0x47}:
            return sum(x > 127 for x in b[at + 3::step]) * step > len(b) / 4
    parts = re.findall(b"\0\0\1[\xe0-\xef]..([\x80-\xbf])", b, re.S) if b.startswith(b"\0\0\1\xba") else []  # DVD: each part of the picture does
    return sum(x[0] & 0x30 > 0 for x in parts) > len(parts) / 4


def look(path, sound=None, subtitles=None):
    """What there is to see, to hear and to read in a file"""
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        raise Problem(how_to_install("ffmpeg"))
    if path.is_dir():
        raise Problem(f"{path} is a folder. Name the videos in it.")
    if not path.is_file():
        raise Problem(f"There is no file {path}.")
    if protected(path):  # opening it also says why, if it may not be read
        raise Problem(f"{path.name} is protected against copying. Only the program or the shop it comes from can show it.")
    found = ff("ffprobe", "-v", "error", "-of", "json", "-show_format", "-show_streams", "-show_programs", *file(path))
    said, found = found.stderr, json.loads(found.stdout or "{}") if not found.returncode else {}
    streams, form = found.get("streams", []), found.get("format", {})
    pictures = [s for s in streams if s.get("codec_type") == "video" and s.get("width") and not s.get("disposition", {}).get("attached_pic")]
    sounds = [s for s in streams if s.get("codec_type") == "audio" and s.get("channels")]
    if not pictures:
        e = NoFilm(f"{path.name} has sound, but no picture: this is for videos." if sounds else
                   f"{path.name} is not complete, so ffmpeg can't read it: its end is missing. Copy or download it again." if "moov atom not found" in said and path.stat().st_size and b"ftyp" in head_of(path, 12) else
                   f"{path.name} is no video, or it is damaged: ffmpeg can't read it.")
        e.found = streams, form
        raise e
    if re.search("_pipe$|^image2", form.get("format_name", "")):
        raise Problem(f"{path.name} is a photo, no video.")
    v = max(pictures, key=lambda s: (s.get("disposition", {}).get("default", 0), s["width"] * s["height"]))
    if v.get("codec_name") not in known():
        raise Problem(f"The ffmpeg on this computer can't read pictures of the kind {v.get('codec_name', 'unknown')}, as {path.name} has them. Some come without them: install a complete one, from https://ffmpeg.org.")
    with_it = next(({s["index"] for s in p["streams"]} for p in found.get("programs", []) if v["index"] in [s["index"] for s in p.get("streams", [])]), None)

    def good(s):  # the language that is meant, and not somebody who explains the film
        d = s.get("disposition", {})
        return s.get("codec_name") in known(), with_it is None or s["index"] in with_it, not (d.get("comment") or d.get("visual_impaired")), d.get("default", 0)
    a = max(sounds, key=good, default=None)
    if sound:
        language = [language_of(s) for s in sounds]
        fit = [s for i, s in enumerate(sounds) if str(i + 1) == sound or language[i].startswith(sound.lower())]
        if not fit:
            raise Problem(f"{path.name} has no sound {sound}. " + ("It has " + ", ".join(f"{i + 1} ({l})" for i, l in enumerate(language)) + "." if sounds else "It is silent."))
        a = fit[0]
    text, more = texts(path, [s for s in streams if s.get("codec_type") == "subtitle"], a and spoken(language_of(a)), subtitles)
    turns = [d["rotation"] for d in v.get("side_data_list", []) if "rotation" in d] or [v.get("tags", {}).get("rotate", 0)]
    w, h = v["width"], v["height"]
    pixel = fraction(v.get("sample_aspect_ratio", "").replace(":", "/")) or 1
    if round(float(turns[0])) % 180:  # ffmpeg turns it upright by itself
        w, h, pixel = h, w, 1 / pixel
    return {"path": path, "video": v, "sound": a, "sounds": sounds, "text": text, "more": more, "size": (w, h), "pixel": pixel, "seconds": float(v.get("duration") or form.get("duration") or 0),
            "sure": not re.search("mpeg|h26|hevc", form.get("format_name", ""))}  # those do not say how long they are: that is a guess


def head_of(path, n):
    with open(path, "rb") as f:
        return f.read(n)


def language_of(stream):
    return stream.get("tags", {}).get("language", "?").lower()


# ---------- subtitles ----------

def spoken(name):
    """"eng", "English" and "en-US" are "en"; what is no language stays as it is."""
    first = re.split(r"[^a-z]", name.lower().strip(), maxsplit=1)[0]
    return next((two for two, (three, name) in LANGUAGES.items() if first in (two, *three, name.lower())), first)


def ours():
    """The language of this computer"""
    return spoken(next((os.environ[x] for x in ("LC_ALL", "LC_MESSAGES", "LANG") if os.environ.get(x)), "en"))


def beside(path):
    """Subtitles that lie beside a film: Film.srt, Film.en.srt. {file: its language, or ""}"""
    found, name = {}, path.stem.lower()
    for f in sorted(path.parent.iterdir()):
        rest = f.stem.lower()[len(name):]
        if f.suffix.lower()[1:] in ("srt", "ass", "ssa", "vtt") and f.stem.lower().startswith(name) and (not rest or rest[0] in ". _-" and spoken(rest[1:]) in LANGUAGES) and f.is_file():
            found[f] = rest and spoken(rest[1:])
    return found


def texts(path, streams, sound, wanted):
    """Which subtitles get into the picture: {"from": a file beside the film, or their number in it, "language"}, or None. And in which languages there
    are some in the film that do not. A file beside it is meant so; those in the film come if somebody asks for them. Only what translates single
    sentences, in films that are spoken in the language of those who watch them, always does."""
    drawn = [s for s in streams if re.search("dvd|pgs|dvb|xsub", s.get("codec_name", ""))]  # pictures of text, for a large screen
    inside = [s for s in streams if s not in drawn and s.get("codec_name") in known()]
    forced = [s for s in inside if s.get("disposition", {}).get("forced")]
    full = sorted((s for s in inside if s not in forced), key=lambda s: s.get("disposition", {}).get("hearing_impaired", 0))
    those = [{"from": f, "language": language} for f, language in beside(path).items()] + [{"from": s["index"], "language": spoken(language_of(s))} for s in full]
    first = lambda *languages: next((t for language in languages for t in those if t["language"] == language), None)
    if wanted == "no":
        return None, []
    if wanted:
        one = those[int(wanted) - 1] if wanted.isdigit() and 0 < int(wanted) <= len(those) else first(spoken(wanted))
        if one:
            return one, []
        raise Problem(f"{path.name} has no subtitles {wanted}. " + ("It has " + ", ".join(f"{i + 1} ({t['language'] or t['from'].name})" for i, t in enumerate(those)) + "." if those else
                      "Its subtitles are pictures of text, too small for this display." if drawn else f"A file {path.stem}.srt beside it would do."))
    if any(isinstance(t["from"], Path) for t in those):
        those = [t for t in those if isinstance(t["from"], Path)]
        return first("", ours(), "en") or those[0], []
    more = list(dict.fromkeys(t["language"] for t in those))
    return next(({"from": s["index"], "language": sound} for s in forced if sound and spoken(language_of(s)) == sound), None), more


def hint(films):
    """One line about the subtitles in these films that were not wanted, or None"""
    films = [f for f in films if f["more"]]
    if not films:
        return None
    there = list(dict.fromkeys(language for f in films for language in f["more"]))
    there.sort(key=lambda x: x not in (ours(), "en"))
    names = [LANGUAGES[x][1] for x in there if x in LANGUAGES]
    last = names[2:] and [names[2] if len(names) == 3 else f"{len(names) - 2} more"]
    those = " and ".join([", ".join((names[:2] + last)[:-1]), (names[:2] + last)[-1]] if len(names) > 1 else names) + " " if names else ""
    return (f"{films[0]['path'].name} has" if len(films) == 1 else f"{len(films)} films have") + f" {those}subtitles: --subtitles {there[0] if names else 1} adds them to the picture."


def sentences(film):
    """What the subtitles say: [(from, to, text)], in seconds"""
    at = film["text"]["from"]
    if isinstance(at, Path):
        import book  # it knows how the letters of a file may be written
        kind = {"vtt": "webvtt", "ssa": "ass"}.get(at.suffix.lower()[1:], at.suffix.lower()[1:])
        r = ff("ffmpeg", "-v", "error", "-f", kind, "-i", "pipe:0", "-f", "srt", "pipe:1", data=book.decoded(at.read_bytes()).encode())
    else:
        r = ff("ffmpeg", "-v", "error", *file(film["path"]), "-map", f"0:{at}", "-f", "srt", "pipe:1")
    found, time = [], r"(\d+):(\d\d):(\d\d),(\d{3})"
    for m in re.finditer(rf"(?ms)^{time} --> {time}[^\n]*\n(.*?)(?=\n\s*\n\d+\n\d+:|\s*\Z)", r.stdout.replace("\r", "")):
        h, m1, s, ms, h2, m2, s2, ms2 = map(int, m.groups()[:8])
        text = one_text(m[9])
        if text:
            found.append((h * 3600 + m1 * 60 + s + ms / 1000, h2 * 3600 + m2 * 60 + s2 + ms2 / 1000, text))
    return found


def one_text(s):
    """In lines that ffmpeg breaks itself: there is room for 26 letters, not for the 40 that they were made for. But each who speaks has a new one."""
    top = re.search(r"\{\\an[789]\}", s)
    s = unescape(re.sub(r"\{[^}]*\}|<(?!/?i>)[^>]*>", "", s)).replace("\\", "/").replace("{", "(").replace("}", ")")
    if re.match(r"\s*m -?\d+", s):  # a drawing
        return ""
    lines = [" ".join(x.split()) for x in s.split("\n") if x.strip()]
    s = "".join(x if not i else (r"\N" if re.match("(<i>)?[-‐–—♪]", x) else "" if x[0] > "\u2e80" else " ") + x for i, x in enumerate(lines))
    s = s.replace("<i>", r"{\i1}").replace("</i>", r"{\i0}")
    return s and (r"{\an8}" if top else "") + s


def script(said, w, h):
    """The same for ffmpeg, as large as the picture is: white, with a dark edge"""
    time = lambda s: f"{int(s // 3600)}:{int(s // 60 % 60):02d}:{int(s % 60):02d}.{int(s * 100) % 100:02d}"
    style = {"Name": "Default", "Fontname": "Arial", "Fontsize": LETTERS, "PrimaryColour": "&H00FFFFFF", "OutlineColour": "&H00000000", "Bold": -1, "BorderStyle": 1, "Outline": 1, "Shadow": 0,
             "Alignment": 2, "MarginL": 3, "MarginR": 3, "MarginV": 3, "Encoding": 1}
    return "\n".join(["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0", "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
                      "Format: " + ", ".join(style), "Style: " + ",".join(map(str, style.values())), "", "[Events]", "Format: Layer, Start, End, Style, Text",
                      *(f"Dialogue: 0,{time(a)},{time(b)},Default,{text}" for a, b, text in said), ""])


def fraction(s):
    """"30000/1001" as a number; 0 if it says nothing"""
    try:
        return max(Fraction(s), Fraction(0))
    except (ValueError, ZeroDivisionError):
        return Fraction(0)


def rate(video):
    """Pictures in a second: as many as the video has, or every second or third of them if that is more than the player can show"""
    mean, most = fraction(video.get("avg_frame_rate")), fraction(video.get("r_frame_rate"))
    usual = [u for r in (mean, most) for u in USUAL if abs(r / u - 1) < 0.0004]
    r = usual[0] if usual else most if mean < most <= 240 else mean or Fraction(25)  # telephones leave some out: mean is not even then
    return max(r / max(1, -(-r // (RATE + Fraction(1, 2)))), Fraction(1)).limit_denominator(1001)


def even(film):
    """Pictures of another size, which recordings of television and of video calls have here and there, get that of the others: as large
    as there is room, in the same shape as before"""
    (w, h), pixel = film["size"], float(film["pixel"])
    same, wider = f"eq(iw,{w})*eq(ih,{h})", f"dar/{w * pixel / h:.6f}"
    room = f"{w + w % 2}:{h + h % 2}"  # of 359 lines pad would make 358, as two of them share their colors, and then say that the picture is too high for that
    return f"scale=w='if({same},{w},max(16,round({w}*min(1,{wider}))))':h='if({same},{h},max(16,round({h}/max(1,{wider}))))',pad={room}:(ow-iw)/2:(oh-ih)/2"


def without_bars(film):
    """The part of the picture inside black bars: width, height, left, top. Many films have them as a part of the picture, and on a
    small display every line counts."""
    def at(t):
        said = ff("ffmpeg", "-ss", f"{t:.2f}", "-noaccurate_seek", *file(film["path"]), "-map", f"0:{film['video']['index']}", "-frames:v", 4, "-vf", f"{even(film)},cropdetect=limit=0.1:round=2:reset=0", "-f", "null", "-").stderr
        return [int(n) for n in (re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", said) or [()])[-1]]
    w, h = film["size"]
    n = min(16, 3 + int(film["seconds"] / 10))
    places = [film["seconds"] * (i + .5) / n for i in range(n)]
    with ThreadPoolExecutor(4) as several:
        seen = [p for p in several.map(at, places) if p]
    if not seen:
        return w, h, 0, 0
    x, y = min(p[2] for p in seen), min(p[3] for p in seen)
    inside = max(p[0] + p[2] for p in seen) - x, max(p[1] + p[3] for p in seen) - y, x, y
    return inside if inside[0] * 4 >= w and inside[1] * 4 >= h else (w, h, 0, 0)


def shapes(aspect, how=None):
    """How large a picture of this shape is made, (width, height): as large as the display, and if much of it has to go for that, a second
    time with all that is in it"""
    long, best = max(aspect, 1 / aspect), LONG / SHORT
    whole = (LONG, LONG / long) if long > best else (SHORT * long, SHORT)
    sizes = [(LONG, SHORT), tuple(max(16, round(n / 2) * 2) for n in whole)]
    if how == "whole":
        del sizes[0]
    elif min(long, best) >= (1 - CUT) * max(long, best):
        del sizes[1]
    return sizes if aspect > 1 else [size[::-1] for size in sizes]


def room(film, sizes=None, how=None):
    """About how many bytes the new file has. sizes: of its pictures, if they are known already"""
    sizes = sizes or fitting(film, how)
    return float(film["seconds"] * (sum(w * h for w, h in sizes) * rate(film["video"]) * BYTES + (SOUND_BYTES if film["sound"] else 0))) or film["path"].stat().st_size


def fitting(film, how=None, inside=None):
    """The sizes that it is made in. For both there is only room in one file if the film is not longer than three hours or so."""
    w, h = (inside or film["size"])[:2]
    sizes = shapes(float(w * film["pixel"] / h), how)
    return sizes if room(film, sizes) < MOST else sizes[:1]


def parts(film, sizes):
    """So many files it becomes: six hours or so fit into one"""
    return int(room(film, sizes) * 1.1 // MOST) + 1 if film["seconds"] and len(sizes) == 1 else 1


def filters(film, inside, sizes, scripts=()):
    """What happens to the pictures, for ffmpeg. inside: the part without bars; scripts: files with the subtitles for each size. Those of each size
    come out as [size0], [size1]."""
    first = [f"fps={rate(film['video'])}", even(film), f"split={len(sizes)}"]
    if film["video"].get("field_order", "progressive") not in ("progressive", "unknown"):
        first.insert(0, "bwdif=mode=send_frame:deint=interlaced")
    begin = f"[0:{film['video']['index']}]{','.join(first)}" + "".join(f"[all{i}]" for i in range(len(sizes)))
    drawn = [",subtitles=filename=" + re.sub(r"([\\'\[\],;])", r"\\\1", re.sub(r"([\\':])", r"\\\1", str(f))) for f in scripts] or [""] * len(sizes)  # what stands for itself does so twice
    return ";".join([begin] + [f"[all{i}]{resized(film, inside, size)}{text}[size{i}]" for i, (size, text) in enumerate(zip(sizes, drawn))])


def resized(film, inside, size):
    """The middle of a picture, as large as this, in the colours of the player"""
    v, (w, h, x, y), to = film["video"], inside, size[0] / size[1]
    aspect = float(w * film["pixel"] / h)
    cut_w, cut_h = (w * to / aspect, h) if to < aspect else (w, h * aspect / to)
    steps = [f"crop={max(2, round(cut_w))}:{max(2, round(cut_h))}:{x + round((w - cut_w) / 2)}:{y + round((h - cut_h) / 2)}"]
    smaller, colours = f"scale={size[0]}:{size[1]}:flags=lanczos+accurate_rnd+full_chroma_inp", "out_color_matrix=bt601:out_range=pc"
    if v.get("color_transfer") in ("smpte2084", "arib-std-b67"):  # HDR: brighter than the display can be
        have = ff("ffmpeg", "-filters").stdout
        steps.append(smaller)
        if " zscale " in have and " tonemap " in have:
            steps.append(f"format=yuv420p10le,setparams=color_primaries=bt2020:color_trc={v['color_transfer']}:colorspace=bt2020nc:range=tv,zscale=transfer=linear:npl=150,"
                         "format=gbrpf32le,zscale=primaries=bt709,tonemap=mobius:desat=0,zscale=transfer=bt709:matrix=bt709:range=limited,format=yuv444p")
        else:  # nearly the same: where white is, and how much darker than on that scale everything below it has to be
            white, power = (0.58, 2.1) if v["color_transfer"] == "smpte2084" else (0.75, 1.2)
            colour = f"'clip(128+(val-128)*{1.3 / white:.2f},16,240)'"
            steps.append(f"format=yuv420p,lutyuv=y='clip(16+219*pow(max(val-16,0)/219/{white},{power}),16,235)':u={colour}:v={colour}")
        steps.append(f"scale={colours}")
    else:  # what the file says is told to ffmpeg again: its decoders do not always know
        usual = "bt709" if v["height"] >= 720 else "bt601"
        was = {"unknown": usual, "bt709": "bt709", "smpte240m": "smpte240m", "bt2020nc": "bt2020", "bt2020c": "bt2020"}.get(v.get("color_space", "unknown"), "bt601")
        steps.append(f"{smaller}:in_color_matrix={was}:{colours}")
    return ",".join(steps + ["format=yuvj420p"])


def new_file(path, folder, end=""):
    """A name that every card takes and the display can show, and that is not there yet"""
    return folder / numbered((legal(path.stem, 110 - len(end)) or "Video") + end, ".avi", {plain(f.name) for f in folder.iterdir()})


class Avi:
    """A film while it is written: the head as ffmpeg has made it, then pictures and sound. The lengths and the list of what is where,
    which cannot be known before, come at the end."""

    def __init__(self, new, head, mark=b"", part=1):
        movi = head.rindex(b"LIST")
        self.last = mark and movi + 8 + len(mark) + 1  # where it says whether this is the last part
        mark = mark and mark + bytes((min(part, 255), 0))
        self.new, self.head = new, head[:movi] + (MARK + struct.pack("<I", len(mark)) + mark if mark else b"") + head[movi:]
        self.begins = new.write(self.head) - 4
        self.places, self.pictures, self.sound = [], 0, 0
        at = head.index(b"vids")
        self.scale, self.rate = struct.unpack_from("<II", head, at + 20)
        self.hz, self.block, self.samples = 1, 1, 0
        if b"auds" in head:
            kind, self.hz, self.block, self.samples = struct.unpack_from("<H2xI4xH4xH", head, head.index(b"strf", head.index(b"auds")) + 8)
            self.samples = self.samples if kind == 0x11 else 1

    def put(self, name, data):
        self.places.append(struct.pack("<4sIII", name, 16, self.new.tell() - self.begins, len(data)))
        self.new.write(name + struct.pack("<I", len(data)) + data + bytes(len(data) % 2))
        if name == b"00dc":
            self.pictures += 1
        elif name == b"01wb":
            self.sound += len(data)

    def size(self):
        return self.new.tell() + 16 * len(self.places)

    def seen(self):
        """Seconds"""
        return self.pictures * self.scale / self.rate

    def heard(self):
        return self.sound // self.block * self.samples / self.hz

    def number(self, at, n):
        self.new.seek(at)
        self.new.write(struct.pack("<I", n))

    def finish(self, last=True):
        end = self.new.tell()
        self.new.write(b"idx1" + struct.pack("<I", 16 * len(self.places)) + b"".join(self.places))
        self.number(4, self.new.tell() - 8)
        self.number(self.begins - 4, end - self.begins)
        at = self.head.index(b"avih")
        self.number(at + 20, 0x910)  # there is a list, sound and pictures take turns, and each picture is a whole one
        self.number(at + 24, self.pictures)
        self.new.seek(at + 40)
        self.new.write(self.head[self.head.index(b"strf") + 12:][:8])  # width and height: ffmpeg has those of the second ones there
        at = 0
        for i in range(self.head.count(b"vids")):
            at = self.head.index(b"vids", at + 1)
            self.number(at + 8, i)  # the second ones are not to be shown by themselves: so do other programs, and the player knows them by this
            self.number(at + 32, self.pictures)
        if self.samples:
            self.number(self.head.index(b"auds") + 32, self.sound // self.block)
        if self.last:
            self.new.seek(self.last)
            self.new.write(bytes((last,)))


def put_together(pipe, new, heard, mark=b"", another=None, most=1 << 40):
    """The AVI file that ffmpeg writes into a pipe has no lengths, and no list of what is where: here it gets them. (Into a file ffmpeg
    writes a list of the first gigabyte only, and the player would have to guess where to go behind that.) If there are two sizes, both
    pictures of a moment lie side by side. heard(n) is told how many moments there are so far. mark: some bytes to be kept in its head.
    What has more than `most` moments, or is too large for one file, goes on in the next one, which another() gives; without that it is
    Full. Returns the films."""
    head, films, streams, waiting, sound, last, n = b"", [], 0, {}, b"", b"", 0

    def put(name, data):
        films[-1].put(name, data)
        if not another and films[-1].size() > MOST:
            raise Full("This is too long for one file, which can hold 4 GB.")

    while True:
        chunk = pipe.read(8)
        if len(chunk) < 8:
            break
        name, size = chunk[:4], struct.unpack("<I", chunk[4:])[0]
        if name in (b"RIFF", b"LIST"):
            chunk += pipe.read(4)
            if not films:
                head += chunk
                if head.endswith(b"movi"):
                    films.append(Avi(new, head, mark))
            continue
        data = pipe.read(size + size % 2)
        if not films:
            head += chunk + data
            if name == b"strh":
                if data.startswith(b"vids"):
                    waiting[b"%02ddc" % streams] = []
                streams += 1
        elif name in waiting:
            waiting[name].append(data[:size])
            if not all(waiting.values()):
                continue
            pictures, film = [(name, those.pop(0)) for name, those in waiting.items()], films[-1]
            if another and (film.pictures >= most or film.size() + sum(len(p) + 26 for _, p in pictures) + 2 * PIECE > MOST):
                ahead = round((film.heard() - film.seen()) * film.hz / max(1, film.samples)) * film.block
                sound = last[-ahead:] + sound if ahead > 0 else sound  # what belongs to the pictures that are still to come
                film.finish(last=False)
                films.append(Avi(another(), head, mark, len(films) + 1))
            for picture in pictures:
                put(*picture)
            n += 1
            heard(n)
        elif name == b"01wb":
            sound += data[:size]
            if len(sound) >= PIECE:
                put(name, sound)
                last, sound = (last + sound)[-4 * SOUND_BYTES:], b""
    if n:
        if sound:
            put(b"01wb", sound)
        films[-1].finish()
    return films if n else []


@contextmanager
def ffmpegs(count, *several):
    """Several at work, each with what the one before it writes. In the end none is left, nor if count() stays the same for long."""
    running, said, over = [], [tempfile.TemporaryFile("w+", errors="replace") for _ in several], threading.Event()

    def watch():
        before = None
        while not over.wait(PATIENCE):
            if before == count():
                for p in running:
                    kill(p)
            before = count()
    try:
        for args, errors in zip(several, said):
            running.append(begin("ffmpeg", "-hide_banner", "-v", "error", *args, stdin=running[-1].stdout if running else subprocess.DEVNULL, stderr=errors))
            if len(running) > 1:
                running[-2].stdout.close()  # the one before is to end when nobody listens any more
        threading.Thread(target=watch, daemon=True).start()
        yield running, said
    finally:
        over.set()
        end(*running)
        for f in [p.stdout for p in running] + said:
            f.close()


def failed(path, codes, said):
    """Why ffmpeg has given up. Of several the first knows best, unless it only says that the next one does not listen any more."""
    for f, code in zip(said, codes):
        f.seek(0)
        lines = [line.strip() for line in f.read().splitlines() if line.strip()]
        if code and lines and "Broken pipe" not in lines[-1]:
            return Problem(f"{path.name} could not be converted ({lines[-1][:200]}).")
    return Problem(f"{path.name} could not be converted.")


def time_of(seconds):
    """1 h 52 min, 3 min, 20 s"""
    m = round(seconds / 60)
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min" if seconds >= 100 else f"{max(1, round(seconds))} s"


def attempt(film, sound, inside, sizes, another, progress, mark, scripts=()):
    """All the work of ffmpeg, in two steps. The first brings pictures and sound into one form, whatever changes in the middle: it may
    begin anew there as often as it likes. The second has all that must not begin anew: the rate, the loudness, the time that both
    have in common. Returns the films and, if that is all it could do, why."""
    path, r, files, done = film["path"], rate(film["video"]), parts(film, sizes), [0]
    pictures, more, first, second = film["seconds"] * r, len(sizes) > 1, [], []
    if sound:
        hz = min(192000, max(8000, int(sound.get("sample_rate") or 48000)))
        first = ["-map", f"0:{sound['index']}", "-af", f"aformat=sample_fmts=flt:sample_rates={hz}:channel_layouts=stereo", "-c:a", "pcm_f32le"]
        second = ["-map", "0:a", "-af", f"aresample=async=1000:first_pts=0,aformat=channel_layouts=stereo,loudnorm=I={LOUD}:TP=-1.5:LRA=11", *SOUND]
    rest = ["-map_metadata", "-1", "-map_chapters", "-1", "-max_muxing_queue_size", 8000]
    first = [*file(path), "-filter_complex", filters(film, inside, sizes, scripts), "-map", "[size0]", *first, *(["-map", "[size1]"] if more else []), "-c:v", "rawvideo", *rest, "-f", "nut", "pipe:1"]
    second = ["-f", "nut", "-i", "pipe:0", "-map", "0:v:0", *second, *(["-map", "0:v:1", "-metadata:s:v:1", "title=Whole film"] if more else []),
              "-vf", f"fps={r}:start_time=0,setparams=range=pc,unsharp=3:3:0.5:3:3:0,setsar=1,format=yuvj420p", *VIDEO, *rest, "-audio_preload", f"{AHEAD * 1e6:.0f}", "-f", "avi", "pipe:1"]

    def heard(n):
        done[0] = n
        progress(min(0.99, float(n / pictures)) if pictures else 0)
    with ffmpegs(lambda: done[0], first, second) as (running, said):
        films = put_together(running[-1].stdout, another(), heard, mark, None if more else another, pictures / files + 1 if files > 1 else 1 << 40)
        codes = [p.wait() for p in running]
        if any(code < 0 or code == 255 for code in codes):  # by a signal: what there is may lack anything
            raise Problem(f"{path.name} could not be converted: ffmpeg was stopped, or it did not get on.")
        return films, failed(path, codes, said) if any(codes) or not films else None


def make(film, folder, progress=None, how=None, mark=b""):
    """Makes the file for the player out of a film that look() has seen; several, if it is too long for one. progress(done) is called
    with 0 to 1 meanwhile. Returns them, and what the person should know about them, in sentences. Raises Problem or OSError; nothing
    is left behind then."""
    path, progress, sound, opened, notes, new = film["path"], progress or (lambda done: None), film["sound"], [], [], []
    inside = without_bars(film)
    sizes = fitting(film, how, inside)
    said, scripts = sentences(film) if film["text"] else [], tempfile.TemporaryDirectory(prefix="nocturne-")
    if film["text"] and not said:
        notes.append("Its subtitles can't be read, so it has none.")
    elif said and " subtitles " not in ff("ffmpeg", "-filters").stdout:
        said = notes.append("It has no subtitles: the ffmpeg on this computer can't draw text. Install a complete one, with libass.")
    files = [Path(scripts.name, f"{i}.ass") for i in range(len(sizes))] if said else []
    for f, size in zip(files, sizes):
        f.write_text(script(said, *size), "utf-8")

    def another():
        opened.append(open(folder / f".{len(opened)}.{legal(path.stem, 40)}.part", "wb"))
        return opened[-1]

    def away():
        for f in opened:
            try:
                f.close()
            except OSError:  # there is no room for the rest of it either
                pass
            Path(f.name).unlink(missing_ok=True)
        opened.clear()
    try:
        while True:
            try:
                needs, free = room(film, sizes), shutil.disk_usage(folder).free
                if needs * (1 if len(sizes) > 1 else 0.6) > free:  # quiet pictures take less
                    raise Full(f"There is not enough room in {folder}: {path.name} needs about {needs / 1e6:.0f} MB.")
                progress(0)
                films, problem = attempt(film, sound, inside, sizes, another, progress, mark, files[:len(sizes)])
            except (Full, OSError) as e:
                if isinstance(e, OSError) and e.errno not in (errno.ENOSPC, errno.EDQUOT):
                    raise
                if len(sizes) == 1:
                    raise e if isinstance(e, Full) else Full(f"There is no more room in {folder}.")
                away()
                del sizes[1]  # it may fit without the second pictures
                continue
            if films or not sound:
                break
            away()  # better without it than not at all
            sound = None
            notes.append("Its sound can't be read, so it has none.")
        if not films:
            raise problem
        there = max(sum(f.seen() for f in films), sum(f.heard() for f in films))
        if film["sure"] and there < 0.95 * film["seconds"] - 1:
            notes.append(f"Only {time_of(there)} of {time_of(film['seconds'])} can be read: the file is not complete, or it is damaged.")
        for f in opened:
            f.close()
            if not ready(Path(f.name)):
                raise Problem(f"{path.name} did not come out right. Try it once more.")
        for i, f in enumerate(opened):
            to = new_file(path, folder, f" part {i + 1}" if len(opened) > 1 else "")
            Path(f.name).replace(to)
            new.append(to)
        opened.clear()
        progress(1)
        return new, notes
    except BaseException as e:
        for f in new:
            f.unlink()
        if isinstance(e, OSError) and e.errno in (errno.ENOSPC, errno.EDQUOT):
            raise Full(f"There is no more room in {folder}.")
        raise
    finally:
        away()
        scripts.cleanup()


def picture(b, w, h):
    """Is it a JPEG of this size, with 8 bits and in one pass?"""
    at = 2
    while b[at:at + 1] == b"\xff" and at + 9 < len(b) and b[at + 1] not in (0xc1, 0xc2, 0xc3, 0xda):
        if b[at + 1] == 0xc0:
            return b[at + 4] == 8 and struct.unpack_from(">HH", b, at + 5) == (h, w)
        at += 2 + (b[at + 2] << 8 | b[at + 3])
    return False


def ready(path):
    """Is this a film that the player shows at its best as it is? So are those that are made here, and those for other small players
    (AMV). Goes through all of it: every picture and every length has to be right. Returns how many seconds it has, otherwise 0."""
    try:
        with open(path, "rb", 1 << 20) as f:
            return all_right(f, path.stat().st_size)
    except (struct.error, LookupError, ZeroDivisionError):  # a file can say anything, and leave out anything
        return 0


def all_right(f, size):
    riff, length, what = struct.unpack("<4sI4s", f.read(12))
    amv = what == b"AMV "
    if riff != b"RIFF" or not (amv or what == b"AVI " and length + 8 == size) or size >= LARGEST:
        return 0
    streams, sizes, places, before, last, listed = [], {}, [], [], b"", amv
    begins = ends = sound = block = samples = one = 0
    while f.tell() + 8 <= size:
        at = f.tell()
        name, n = struct.unpack("<4sI", f.read(8))
        if amv and b"AMV" in name:  # "AMV_END_", with a byte before it or not
            break
        if name == b"LIST":
            if f.read(4) == b"movi":
                begins, ends = at + 8, at + 8 + n
            continue
        if n > size - f.tell():
            return 0
        data = f.read(n if amv else n + n % 2)
        if begins:
            if name == b"idx1":
                listed = at == ends and data == b"".join(places)
                break
            places.append(struct.pack("<4sIII", name, 16, at - begins, n))
            if len(sizes) > 1 and (last == b"00dc") != (name in sizes and name != b"00dc"):  # both pictures of a moment lie side by side
                return 0
            if name in sizes:
                if data[:2] != b"\xff\xd8" or data[n - 2:n] != b"\xff\xd9" or not amv and not picture(data, *sizes[name]):
                    return 0
            elif name != b"01wb" or b"auds" not in streams[1:2] and not amv:
                return 0
            if name == b"00dc":
                before.append(sound)
            elif name == b"01wb":
                sound += n
            last = name
        elif name == b"amvh":
            micros, *sizes[b"00dc"] = struct.unpack_from("<I28xII", data)
            one = micros / 1e6
        elif name == b"strh":
            kind, scale, r = struct.unpack_from("<4s16xII", data)
            streams.append(kind)
            one = one or scale / r  # seconds
        elif name == b"strf" and not amv and streams[-1] == b"vids":
            if data[16:20] != b"MJPG":
                return 0
            sizes[b"%02ddc" % (len(streams) - 1)] = struct.unpack_from("<4xII", data)
        elif name == b"strf" and not amv:
            kind, sides, hz, block, bits, _, samples = struct.unpack_from("<HHI4xHHHH", data.ljust(20, b"\0"))
            samples = {(1, 8): 1, (1, 16): 1, (0x11, 4): samples}.get((kind, bits), 0)
            if sides not in (1, 2) or hz not in RATES or not samples:
                return 0
    if not before or not listed or len(sizes) > 2 or b"00dc" not in sizes or len(sizes) > 1 and last == b"00dc" or not 1 / (RATE + .5) < one <= 1:
        return 0
    if any(not 16 <= min(s) <= SHORT or max(s) > LONG for s in sizes.values()):
        return 0
    if amv or not samples:
        return len(before) * one
    heard = sound // block * samples / hz
    for i, there in enumerate(before):  # what belongs together is not far from each other
        if not min(i * one, heard) - .5 < there // block * samples / hz < i * one + 2:
            return 0
    return max(len(before) * one, heard)


HEAD = 8192  # bytes: the mark is within them


def mark_of(b):
    """What a film was made from, as its first bytes say: the mark that make() was given, which part it is, and whether that is the last"""
    at = b.find(MARK + struct.pack("<I", 18), 0, HEAD)
    return (b[at + 8:at + 24], b[at + 24], b[at + 25]) if b[8:12] == b"AVI " and at > 0 and len(b) >= at + 26 else None


def convert(path, out_dir=".", progress=None, how=None, sound=None, subtitles=None):
    """look() and make() for one video, into the folder out_dir. how: "whole" = only with the bars; sound: number or language, if there
    are several; subtitles: the same, or "no". Returns where the new file is (the first one, if it had to be several)."""
    return make(look(Path(path), sound, subtitles), a_folder(out_dir), progress, how)[0][0]


def a_folder(path):
    folder = Path(path)
    if not folder.is_dir():
        if not folder.parent.is_dir():
            raise Problem(f"There is no folder {folder.parent}.")
        folder.mkdir()
    return folder


def shown(name):
    """Tells how far it is, on one line"""
    begun, last, name = time.time(), [None], name if len(name) < 40 else name[:38] + "..."

    def progress(done):
        now = int(done * 100)
        if now == last[0] or not (sys.stdout.isatty() or done == 1):
            return
        last[0] = now
        left = (time.time() - begun) * (1 - done) / done if done > 0.02 else 0
        left = f", {left / 60:.0f} min left" if left > 90 else f", {left:.0f} s left" if done < 1 and left else ""
        print(f"\r{name}: {now}%{left:<14}", end="\n" if done == 1 else "", flush=True)
    return progress


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", nargs="+", metavar="FILE")
    p.add_argument("-o", metavar="FOLDER", default=".", help="where the new files go")
    choices(p)
    a, bad = p.parse_args(), 0
    sys.stdout.reconfigure(errors="replace")  # there are names that nobody can print
    try:
        for f in a.files:
            try:
                film = look(Path(f), a.sound, a.subtitles)
                new, notes = make(film, a_folder(a.o), shown(Path(f).name), a.how)
                for n in new:
                    print(f"  {n}  ({n.stat().st_size / 1e6:.0f} MB)")
                for n in notes + ([hint([film])] if film["more"] else []):
                    print(f"  {n}")
            except (Problem, OSError) as e:
                bad += 1
                print("\n" * sys.stdout.isatty() + f"Problem: {reason(e)}", file=sys.stderr)
                if len(a.files) > 1 and str(e).startswith("Something is missing"):
                    break
    except KeyboardInterrupt:
        sys.exit("\nStopped.")
    if bad < len(a.files) and Path(a.o).resolve() == Path.cwd():
        print("Now copy it into the folder Videos, on the player or on its card.")
    sys.exit(bad > 0)


def choices(p):
    """What can be chosen for a film, as options of a command"""
    how = p.add_mutually_exclusive_group()
    how.add_argument("--whole", action="store_const", const="whole", dest="how", help="only the whole pictures, with bars (otherwise they fill the display, and the menu on the player shows the whole film)")
    how.add_argument("--fill", action="store_const", const=None, dest="how", help=argparse.SUPPRESS)  # that is so now without it
    p.add_argument("--sound", metavar="N", help="if there are several: the first, second, ... or a language (eng, ger, ...)")
    p.add_argument("--subtitles", metavar="N", help="those that are in the film get into the picture: the first, second, ... or a language (en, de, ...). A file beside it, like Film.srt or Film.en.srt, is taken without this; no = none at all")


if __name__ == "__main__":
    main()
