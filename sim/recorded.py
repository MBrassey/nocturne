"""A recording as MP3, looked at frame by frame, and held against what its encoder was given and what it has made (HEARD in sim.c)."""
import struct
from pathlib import Path
HEAD, FRAME = 16384, 576
RATES = {0xfb: (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320), 0xf3: (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160)}  # MPEG-1, MPEG-2
QUIET = b"\xff\xf3\xe4\xc4" + bytes(476)  # what a pause is filled with


class Mp3:
    """head: it begins as every one does. says: its first frame says how long it is, and that is true. whole: and it has all that the encoder made.
    given: four numbers for each piece of 576 samples that is there, as sim.c says, or -1 each for silence.
    still: how many silent frames each pause has. left: bytes at the end that are no complete frame"""
    def __init__(self, w, folder, name="heard"):
        size = (w[6] << 21) + (w[7] << 14) + (w[8] << 7) + w[9] + 10 if len(w) >= HEAD else 0
        first = w[size:HEAD]
        self.head = w[:6] == b"ID3\3\0\0" and max(w[6:10]) < 128 and HEAD - 700 < size < HEAD and not any(w[10:size]) and first[:1] == b"\xff" and first[1] in RATES and len(first) == 3 * RATES[first[1]][first[2] >> 4]
        self.frames, self.still, self.left, self.given, self.says, self.whole, self.known = 0, [], len(w), [], False, False, False
        if not self.head: return
        kind, at, sound = (first[1], first[2] & 12, first[3] & 0xc0), HEAD, []
        self.hz, self.sides, self.pieces = {(0xfb, 4): 48000, (0xf3, 4): 24000}[kind[:2]], 1 if kind[2] == 0xc0 else 2, 2 if kind[0] == 0xfb else 1
        self.kbps, was_quiet = RATES[kind[0]][first[2] >> 4], False
        while at + 4 <= len(w):
            f = w[at:at + 3 * RATES[kind[0]][w[at + 2] >> 4]] if w[at] == 255 and w[at + 1] == kind[0] and w[at + 2] >> 4 < 15 else b""
            if (w[at + 1], w[at + 2] & 12, w[at + 3] & 0xc0) != kind or at + 3 * RATES[kind[0]][w[at + 2] >> 4] > len(w): break
            if f == QUIET:
                self.still += [] if was_quiet else [0]
                self.still[-1] += 1
            else:
                sound.append(f)
            was_quiet, at = f == QUIET, at + len(f)
            self.frames += 1
        self.left, self.secs = len(w) - at, self.frames * .024
        side = 4 + (32 if self.sides == 2 else 17) if self.hz == 48000 else 4 + (17 if self.sides == 2 else 9)
        self.says = first[side:side + 16] == (b"Xing" if self.still else b"Info") + struct.pack(">III", 3, self.frames, len(w) - HEAD + len(first)) and not self.left
        self.head = self.says or not any(first[4:])  # as long as nobody knows its length it says nothing
        sound = b"".join(sound)
        for log in sorted(Path(folder).glob(f"{name}*.mp3")):
            made = log.read_bytes()
            if made.startswith(sound):
                n = len(sound) // len(first) * self.pieces
                self.given = list(struct.iter_unpack("<4h", log.with_suffix("").read_bytes()))[:n] if n else []
                self.known, self.whole = True, self.says and made == sound
                if self.whole: break

    def __str__(self): return f"head {self.head}, says {self.says}, whole {self.whole}, {getattr(self, 'secs', 0):.2f} s, known {self.known}, {self.left} bytes left over, pauses {self.still[:8]}"
