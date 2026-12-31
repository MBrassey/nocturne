#!/usr/bin/env python3
"""Makes songs ready for the player. What it plays is left as it is; what was kept without loss becomes FLAC, everything else MP3 of the
highest quality. Titles, artists and the cover stay.

  tools/song.py FILE... [-o FOLDER]"""
import argparse
import json
import re
import shutil
import struct
import sys
import tempfile
from pathlib import Path

import photo
from storage import Full, legal, numbered, plain
from usb import Problem, how_to_install, reason
from video import RATES, ff, file, known, protected, time_of

HIGH = RATES + (64000, 88200, 96000)  # what the player takes: audio_divider() in os/src/audio.h
TWICE = HIGH + (176400, 192000)  # and of Vorbis, which it halves as often as it has to
ENDINGS = {"mp3": ".mp3", "aac": ".m4a", "vorbis": ".ogg", "libmp3lame": ".mp3", "libvorbis": ".ogg", "flac": ".flac"}  # of a new file, by what is in it
LOSSLESS = set("alac als ape dst flac mlp mp4als ralf shorten tak truehd tta wavpack wmalossless".split())
TAGS = {"tit2": "title", "albumartist": "album_artist", "album artist": "album_artist", "tracknumber": "track", "discnumber": "disc", "year": "date", "description": "comment", "unsyncedlyrics": "lyrics",
        **{n: n for n in "title artist album album_artist track disc date genre composer comment lyrics".split()}}
COVER = 500             # pixels: a cover is not larger
MARK = "NOCTURNE"       # the tag that says what a file was made from
FINE = "aresample={}:filter_size=64:phase_shift=10:cutoff=0.97"


# ---------- what the player plays as it is: the conditions of its decoders (os/src), by the first bytes of a file ----------

KBITS = {(1, True): "32 64 96 128 160 192 224 256 288 320 352 384 416 448", (2, True): "32 48 56 64 80 96 112 128 160 192 224 256 320 384", (3, True): "32 40 48 56 64 80 96 112 128 160 192 224 256 320",
         (1, False): "32 48 56 64 80 96 112 128 144 160 176 192 224 256", (2, False): "8 16 24 32 40 48 56 64 80 96 112 128 144 160", (3, False): "8 16 24 32 40 48 56 64 80 96 112 128 144 160"}


def layer(b):
    """The layer of MPEG sound that begins there: 3 for MP3. 0: there are no three frames in a row"""
    at = first = 0
    for _ in range(3):
        h = int.from_bytes(b[at:at + 4], "big")
        version, kind, kbits, hz = h >> 19 & 3, 4 - (h >> 17 & 3), h >> 12 & 15, h >> 10 & 3
        if h >> 21 != 0x7ff or version == 1 or kind == 4 or kbits in (0, 15) or hz == 3 or first not in (0, kind):
            return 0
        first, new, spare = kind, version == 3, h >> 9 & 1
        rate, hz = int(KBITS[kind, new].split()[kbits - 1]) * 1000, (44100, 48000, 32000)[hz] >> {3: 0, 2: 1, 0: 2}[version]
        at += (12 * rate // hz + spare) * 4 if kind == 1 else (144 if new or kind == 2 else 72) * rate // hz + spare
    return first


def adts(b):
    """Three blocks of AAC-LC in a row"""
    at = 0
    for _ in range(3):
        h = int.from_bytes(b[at:at + 7], "big")  # 56 bits
        if h >> 44 != 0xfff or h >> 41 & 3 or h >> 38 & 3 != 1 or h >> 34 & 15 > 12 or h >> 30 & 7 > 2 or h & 3:
            return False
        at += h >> 13 & 0x1fff
    return True


def wave(f):
    """Whole numbers or fractions, of one or two channels"""
    at = 12
    fine = False
    for _ in range(64):
        f.seek(at)
        b = f.read(48)
        if len(b) < 24 or b[:4] == b"data":
            return fine and len(b) >= 8
        n = struct.unpack_from("<I", b, 4)[0]
        if b[:4] == b"fmt ":
            kind, channels, hz, _, _, bits = struct.unpack_from("<HHIIHH", b, 8)
            if kind == 0xfffe and n >= 40:
                kind = struct.unpack_from("<H", b.ljust(34, b"\0"), 32)[0]
            fine = (kind == 1 and bits in (8, 16, 24, 32) or kind == 3 and bits == 32) and channels in (1, 2) and hz in HIGH
        at += 8 + n + n % 2
    return False


def monkey(b, f, at):
    """APE that the processor is fast enough for: ape_open() in os/src/ape.c"""
    version = struct.unpack_from("<H", b, 4)[0]
    if version >= 3980:
        f.seek(at + struct.unpack_from("<I", b, 8)[0])
        level, _, _, _, _, bits, channels, hz = struct.unpack("<HHIIIHHI", f.read(24).ljust(24, b"\0"))
    else:
        level, flags, channels, hz = struct.unpack_from("<HHHI", b, 6)
        bits = 8 if flags & 1 else 24 if flags & 8 else 16
    if not 3930 <= version <= 3990 or level not in (1000, 2000, 3000, 4000) or channels not in (1, 2) or bits not in (8, 16, 24) or hz not in HIGH:
        return False
    cost = (170, 292, 360, 770)[level // 1000 - 1] + (bits > 16) * 58 + (version < 3990) * 20 + (bits < 16 or channels == 1 or version < 3950) * 70
    return (cost + (98 if hz > 64000 else 75)) * channels <= 86400000 // hz


def described(b):
    """AAC-LC, by the description of a track: described() in os/src/m4a.c"""
    def inner(at, number):
        if b[at] != number:
            raise ValueError
        at += 1
        while b[at] & 0x80:
            at += 1
        return at + 1
    at = b.find(b"esds", 16, 200)
    if b[12:16] != b"mp4a" or at < 0:
        return False
    at = inner(inner(at + 8, 3) + 3, 4)
    if b[at] not in (0x40, 0x67):
        return False
    at = inner(at + 13, 5)
    bits = "".join(f"{x:08b}" for x in b[at:at + 9])
    take = lambda n, at: (int(bits[at:at + n], 2), at + n)
    kind, at = take(5, 0)
    rate, at = take(4, at)
    channels, at = take(4, at)
    if kind in (5, 29):  # the second rate is that with the high tones
        more, at = take(4, at)
        kind, at = take(5, at + 24 * (more == 15))
    return kind == 2 and rate <= 12 and channels <= 2 and not take(1, at)[0]


def mpeg4(f, size):
    """An MPEG-4 file in one piece, with such sound and without pictures that move"""
    at, tables, sound = 0, b"", False
    while at + 8 <= size:
        f.seek(at)
        b = f.read(16)
        n, name = struct.unpack_from(">I4s", b)
        n, head = (struct.unpack_from(">Q", b, 8)[0], 16) if n == 1 and len(b) == 16 else (n or size - at, 8)
        if name == b"moof" or n < head:
            return False
        if name == b"moov":
            tables = f.read(0) + b[head:] + f.read(min(n, 64 << 20) - 16)
        at += n
    for name, a, z in photo.boxes(tables, 0, len(tables)):
        if name != b"trak":
            continue
        its = {}
        for way in (b"mdia",), (b"mdia", b"minf"), (b"mdia", b"minf", b"stbl"):
            here = [(a, z)]
            for step in way:
                here = [(x, y) for p, q in here for n, x, y in photo.boxes(tables, p, q) if n == step]
            its.update({n: (x, y) for p, q in here for n, x, y in photo.boxes(tables, p, q)})
        kind = tables[its[b"hdlr"][0] + 8:][:4]
        if kind == b"vide":
            return False
        if kind == b"soun":
            if sound or not described(tables[slice(*its[b"stsd"])]):
                return False
            sound = True
    return sound


def at_sight(path):
    """The ending that a song should have if the player plays it as it is. None: ffmpeg has to be asked what it is"""
    with open(path, "rb") as f:
        size, at = f.seek(0, 2), 0
        for _ in range(5):  # behind the tags that may stand in front of it
            f.seek(at)
            b = f.read(8192)
            if b[:3] != b"ID3":
                break
            b = b.ljust(10, b"\0")
            at += 10 + (b[5] >> 4 & 1) * 10 + (b[6] << 21 | b[7] << 14 | b[8] << 7 | b[9])
        try:
            if b[:4] == b"fLaC":
                most, about = struct.unpack_from(">H", b, 10)[0], int.from_bytes(b[18:22], "big")
                return ".flac" if 0 < most <= 9216 and about >> 12 in HIGH and about >> 9 & 7 < 2 and 3 <= about >> 4 & 31 < 24 else None
            if b[:4] == b"OggS" and b[28:35] == b"\x01vorbis":  # and nothing beside it
                return ".ogg" if b[39] <= 2 and struct.unpack_from("<I", b, 40)[0] in TWICE and b[58:62] == b"OggS" and not b[63] & 2 else None
            if b[:4] == b"RIFF" and b[8:12] == b"WAVE":
                return ".wav" if wave(f) else None
            if b[:4] == b"MAC ":
                return ".ape" if monkey(b, f, at) else None
            if b[4:8] in (b"ftyp", b"moov", b"mdat", b"free", b"skip", b"wide"):
                return (".m4b" if path.suffix.lower() == ".m4b" else ".m4a") if mpeg4(f, size) else None
            return {3: ".mp3", 2: ".mp2", 1: ".mp1"}.get(layer(b)) or (".aac" if adts(b) else None)
        except (struct.error, IndexError, KeyError, ValueError):  # it is damaged, or something else
            return None


# ---------- a song ----------

def asked(path):
    """What ffprobe says about a file: (streams, the whole). Raises Problem if it is locked or can't be read"""
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        raise Problem(how_to_install("ffmpeg"))
    if protected(path):
        raise Problem(f"{path.name} is protected against copying. Only the program or the shop it comes from can play it.")
    found = json.loads(ff("ffprobe", "-v", "error", "-of", "json", "-show_format", "-show_streams", *file(path)).stdout or "{}")
    return found.get("streams", []), found.get("format", {})


def look(path, found=None):
    """What there is to know about a song before anything is made of it. found: what asked() has said, if it is known already"""
    if not path.is_file():
        raise Problem(f"There is no file {path}.")
    song = {"path": path, "ending": None if found else at_sight(path), "how": None, "tags": None, "seconds": 0}
    if song["ending"]:
        return song
    streams, form = found or asked(path)
    sounds = [s for s in streams if s.get("codec_type") == "audio" and s.get("channels")]
    if not sounds:
        raise Problem(f"{path.name} is no song, or it is damaged: ffmpeg can't read it.")
    s = max(sounds, key=lambda s: (s.get("codec_name") in known(), s.get("disposition", {}).get("default", 0), s["channels"]))
    code, wrap, channels, hz = s.get("codec_name", "unknown"), form.get("format_name", "").split(","), s["channels"], int(s.get("sample_rate") or 0)
    if code not in known():
        raise Problem(f"The ffmpeg on this computer can't read sound of the kind {code}, as {path.name} has it. Install a complete one, from https://ffmpeg.org.")
    song.update(stream=s, tags=tags_of(streams, form), seconds=float(s.get("duration") or form.get("duration") or 0),
                cover=next((v["index"] for v in streams if v.get("disposition", {}).get("attached_pic")), None))
    if channels <= 2:
        if code == "mp3" and "mp3" in wrap:
            song["ending"] = ".mp3"
        elif code in ("wmav1", "wmav2") and "asf" in wrap and hz in RATES:
            song["ending"] = ".wma"
        elif code == "mp3" and hz in RATES or code == "vorbis" and hz in TWICE or code == "aac" and hz in HIGH and s.get("profile", "LC") in ("LC", "HE-AAC", "HE-AACv2"):
            song["how"], song["new"] = ["-c:a", "copy"], ENDINGS[code]  # only its wrapping is of another kind
        if song["ending"] or song["how"]:
            return song
    to = hz if hz in RATES else 44100 if hz and hz % 11025 == 0 else 48000
    steps = ",".join([f"aformat=channel_layouts={'mono' if channels == 1 else 'stereo'}"] + [FINE.format(to)] * (to != hz))
    coders = ff("ffmpeg", "-encoders").stdout
    coder = next((c for c in ("libmp3lame", "libvorbis") if f" {c} " in coders), "flac")
    if code in LOSSLESS or code.startswith(("pcm_", "dsd_")) or code == "dts" and "MA" in s.get("profile", "") or coder == "flac":
        deep = code in LOSSLESS or code.startswith(("pcm_", "dsd_", "dts"))
        deep = deep and (int(s.get("bits_per_raw_sample") or 0) > 16 or s.get("sample_fmt", "")[:3] in ("s32", "flt", "dbl"))
        how = ["flac", "-frame_size", 4608, *(["-sample_fmt", "s32", "-bits_per_raw_sample", 24] if deep else ["-sample_fmt", "s16"])]
    else:
        each = (int(s.get("bit_rate") or form.get("bit_rate") or 0) or 256000) / channels
        worse = 0 if each >= 48000 else 2 if each >= 24000 else 4  # speech in very small files need not become large
        how = [coder, "-q:a", worse if coder == "libmp3lame" else 8 - worse]
    song["how"], song["new"] = ["-af", steps, "-c:a", *how], ENDINGS[how[0]]
    return song


def tags_of(streams, form):
    """Title, artist and so on, under the names that ffmpeg has for them. In some kinds of files they belong to the sound."""
    found = {}
    for where in [form, *(s for s in streams if s.get("codec_type") == "audio")]:
        for name, value in where.get("tags", {}).items():
            name = TAGS.get(name.lower())
            value = re.sub(r"[\0-\x08\x0b-\x1f\x7f]", " ", str(value)).strip()[:10000]
            if name and value:
                found.setdefault(name, value)
    return found


def tags(song):
    """The same for a song that the player plays as it is"""
    if song["tags"] is None:
        try:
            song["tags"] = tags_of(*asked(song["path"]))
        except Problem:
            song["tags"] = {}
    return song["tags"]


def size(song):
    """About how many bytes the new file has"""
    if song["ending"] or "copy" in song["how"] or not song["seconds"]:
        return song["path"].stat().st_size
    each = min(48000, int(song["stream"].get("sample_rate") or 48000)) * min(2, song["stream"]["channels"])
    return int(song["seconds"] * each * (2.4 if 24 in song["how"] else 1.5 if song["new"] == ".flac" else .36)) + 60000


def make(song, folder, mark=bytes(16)):
    """Makes the file for the player out of a song that look() has seen. Returns it, and what the person should know about it, in sentences.
    Raises Problem or OSError; nothing is left behind then."""
    path, end = song["path"], song["new"]
    to = folder / numbered(legal(path.stem) or "Song", end, {plain(f.name) for f in folder.iterdir()})
    with tempfile.TemporaryDirectory(dir=folder) as d:
        new, cover = Path(d, "song" + end), []
        if song["cover"] is not None and end != ".ogg":
            picture = Path(d, "picture")
            ff("ffmpeg", "-v", "error", *file(path), "-map", f"0:{song['cover']}", "-frames:v", 1, "-c", "copy", "-f", "image2", "-update", 1, f"file:{picture}")
            try:
                cover = ["-i", f"file:{small(picture, Path(d))}"]
            except (Problem, OSError):  # better without it than not at all
                pass
        words = [x for name, value in [(MARK, mark.hex()), *song["tags"].items()] for x in (["-metadata", f"{name}={value}"] + ["-metadata:s:a:0", f"{name}={value}"] * (end == ".ogg"))]
        said = ff("ffmpeg", "-v", "error", "-y", *file(path), *cover, "-map", f"0:{song['stream']['index']}", *(["-map", "1:0", "-c:v", "copy", "-disposition:v:0", "attached_pic"] if cover else []),
                  "-map_metadata", -1, "-map_chapters", -1, *song["how"], *words, *(["-id3v2_version", 3] if end == ".mp3" else []), f"file:{new}").stderr
        if "No space left" in said:
            raise Full(f"There is no more room in {folder}.")
        there = float(asked(new)[1].get("duration") or 0) if new.exists() and new.stat().st_size else 0
        if not there:
            raise Problem(f"{path.name} can't be read: it is damaged, or of a rare kind.")
        if end == ".m4a":  # its tags are far inside: the mark stands at the end, in a box that everybody passes over
            with open(new, "ab") as f:
                f.write(struct.pack(">I4s4s16s", 28, b"free", b"NOCT", mark))
        new.replace(to)
    short = song["seconds"] and there < .95 * song["seconds"] - 1
    return to, [f"Only {time_of(there)} of {time_of(song['seconds'])} can be read: the file is not complete, or it is damaged."] if short else []


def mark_of(first, last):
    """The mark in the first bytes of a song that make() has made, or in its last 28"""
    found = re.search(MARK.encode() + rb"[=\0]([0-9a-f]{32})", first)
    return bytes.fromhex(found[1].decode()) if found else last[12:] if last[4:12] == b"freeNOCT" else None


def small(picture, folder):
    """A cover as the player can show it at once"""
    seen = photo.look(picture)
    w, h = photo.fitted(seen["size"], COVER, 1, COVER)
    to = folder / "cover.jpg"
    r = ff("ffmpeg", "-v", "error", "-y", *file(picture), "-frames:v", 1, "-vf", f"{seen['turn']}scale={w}:{h}:flags=lanczos:out_range=pc,format=yuvj420p", "-c:v", "mjpeg", "-q:v", 3, "-f", "mjpeg", f"file:{to}")
    if r.returncode or not to.stat().st_size:
        raise Problem("It can't be read.")
    return to


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", nargs="+", type=Path, metavar="FILE")
    p.add_argument("-o", dest="out", type=Path, default=Path("."), metavar="FOLDER")
    a, bad = p.parse_args(), 0
    a.out.mkdir(parents=True, exist_ok=True)
    for f in a.files:
        try:
            song = look(f)
            if song["ending"]:
                print(f"{f} is fine as it is")
                continue
            to, notes = make(song, a.out)
            print(to, *notes, sep="\n  ")
        except (Problem, OSError) as e:
            bad += 1
            print(reason(e), file=sys.stderr)
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
