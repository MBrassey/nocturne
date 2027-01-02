"""Movements made up, for the step counter: what a player feels in a hand, a pocket or a bag of somebody who walks, and where nobody does.
Each function gives a list of [x, y, z] in g, HZ times a second; sensed() makes of it what the simulator reads (WALK=FILE).

  gait.py FILE...    how many steps the player finds in what tools/player.py motion has fetched from a real one

A step lifts the body, twice as often as an arm or a leg swings, and the heel knocks. People vary from step to step and drift in pace.
Cars and trains are noise on springs, with their engines, rails and stops."""
import math
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HZ = 125

# the other leg's share, swinging with every double step, the knock of the heel, and what hangs loose: swinging by itself
PLACES = {"hand": (.95, .03, .15, 0), "arm": (.9, .28, .15, 0), "front pocket": (.45, .22, .5, 0), "back pocket": (.7, .12, .35, 0),
          "bag": (.9, .05, .2, .06), "shirt": (.97, .03, .2, 0)}


def turned(rnd):
    """three axes at right angles, pointing anywhere: up, ahead, aside"""
    a = [rnd.gauss(0, 1) for _ in range(3)]
    n = math.hypot(*a)
    a = [x / n for x in a]
    b = [rnd.gauss(0, 1) for _ in range(3)]
    d = sum(x * y for x, y in zip(a, b))
    b = [y - d * x for x, y in zip(a, b)]
    n = math.hypot(*b)
    b = [x / n for x in b]
    return a, b, [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def felt(axes, up, ahead=0., aside=0.):
    return [u * up + f * ahead + s * aside for u, f, s in zip(*axes)]


class Springs:
    """noise through a resonance, of this strength on average"""
    def __init__(self, rnd, hz, damping, strength):
        self.rnd, self.x, self.v, self.w, self.d = rnd, 0., 0., 2 * math.pi * hz, damping
        self.k = strength * self.w ** 2 * 2 * math.sqrt(damping / self.w)

    def next(self):
        dt = 1 / HZ / 4
        for _ in range(4):
            self.v += (-2 * self.d * self.w * self.v - self.w ** 2 * self.x) * dt + self.k * self.rnd.gauss(0, 1) * math.sqrt(dt)
            self.x += self.v * dt
        return self.x


def walk(rnd, steps, cadence, place="hand", strength=1., stairs=False):
    """exactly so many steps, so many a minute"""
    other, swing, heel, loose = PLACES[place]
    axes, out, usual = turned(rnd), [], cadence / 60
    high = min(1.1, .33 * (usual / 1.85) ** 2) * strength
    drift, t, psi, own = 0., 0., rnd.uniform(0, 6.28), rnd.uniform(.8, 1.)
    for n in range(steps):
        drift += rnd.gauss(-.15 * drift, .012)
        hz = usual * (1 + drift + rnd.gauss(0, .06 if stairs else .02))
        leg = 1 if n % 2 else other
        lift = high * rnd.gauss(1, .22 if stairs else .1) * leg
        knock = heel * (usual / 1.85) ** 2 * strength * rnd.uniform(.5, 1.3) * leg
        ease = min(1, (n + 1.5) / 2.5, (steps - n + .5) / 2)
        for i in range(max(1, round(HZ / hz))):
            p = i / HZ * hz
            w, s, since = 2 * math.pi * p, math.pi * (n + p), i / HZ - .06
            up = lift * (-math.cos(w) + .3 * math.cos(2 * w + 1) + .12 * math.cos(3 * w + psi)) \
                + swing * usual / 1.85 * math.cos(s + psi) * strength + loose * math.sin(2 * math.pi * own * t)
            if since > 0:
                up += knock * math.exp(-since / .035) * math.cos(2 * math.pi * 13 * since)
            out.append(felt(axes, 1 + max(-1, up * ease), .4 * lift * math.sin(w) + swing * math.sin(s), .1 * math.cos(s)))
            t += 1 / HZ
    return out


def still(rnd, secs):
    return [felt(turned(rnd), 1.)] * int(secs * HZ)


def car(rnd, secs, rough=.02, engine=.01):
    axes, out, turns = turned(rnd), [], 30.
    body, wheel, sway = Springs(rnd, 1.35, .28, rough), Springs(rnd, 11, .15, rough * .6), Springs(rnd, .4, .4, .05)
    for i in range(int(secs * HZ)):
        turns += rnd.gauss(0, .05)
        road = 1 + .8 * math.sin(i / HZ / 17)
        out.append(felt(axes, 1 + (body.next() + wheel.next()) * road + engine * math.sin(2 * math.pi * turns * i / HZ), sway.next()))
    return out


def bus(rnd, secs):
    out = []
    while len(out) < secs * HZ:
        out += car(rnd, rnd.uniform(20, 60), rnd.uniform(.02, .035), .015) + car(rnd, rnd.uniform(5, 20), .003, .02)
    return out[:int(secs * HZ)]


def train(rnd, secs):
    """rails with joints: two knocks each time"""
    axes, out, speed = turned(rnd), [], rnd.uniform(18, 28)
    sway, body = Springs(rnd, 1.1, .2, .015), Springs(rnd, 1.6, .3, .01)
    for i in range(int(secs * HZ)):
        d = (i / HZ * speed) % 25 / speed
        up = sum(.06 * math.exp(-q / .04) * math.sin(2 * math.pi * 9 * q) for q in (d, d - 2.5 / speed) if 0 < q < .5)
        out.append(felt(axes, 1 + up + body.next(), 0, sway.next()))
    return out


def typing(rnd, secs):
    """on the desk, beside a keyboard"""
    axes, out, since, hard, wait = turned(rnd), [], 9., 0., 0.
    for _ in range(int(secs * HZ)):
        since += 1 / HZ
        if since > wait:
            since, hard, wait = 0., rnd.uniform(.004, .03), rnd.uniform(.09, .35) if rnd.random() < .93 else rnd.uniform(.5, 4)
        out.append(felt(axes, 1 + hard * math.exp(-since / .03) * math.cos(2 * math.pi * 24 * since)))
    return out


def washing(rnd, secs):
    """On a washing machine: it turns the thumping laundry, stops, turns it back; then it spins faster and faster, and its force
    grows with the square of that."""
    axes, out, p, turn = turned(rnd), [], 0., 2 * math.pi * rnd.uniform(.78, .92)
    while len(out) < secs * HZ / 2:
        for _ in range(int(rnd.uniform(9, 14) * HZ)):
            p += turn / HZ
            out.append(felt(axes, 1 + .035 * math.sin(p) + .04 * max(0, math.sin(p)) ** 6 * rnd.uniform(.5, 1.2), .02 * math.cos(p)))
        out += [felt(axes, 1.)] * int(rnd.uniform(2, 5) * HZ)
    left = int(secs * HZ) - len(out)
    for i in range(left):
        f = 1.4 + 21.6 * min(1, max(0, i / left * 1.7 - .2))
        p += 2 * math.pi * f / HZ
        r = .1 * min(1, f / 7) ** 2 + .25 * math.exp(-((f - 7) / 2) ** 2)
        out.append(felt(axes, 1 + r * math.sin(p), r * math.cos(p)))
    return out


def buttons(rnd, secs, every=0.):
    """in the hand, its buttons pressed: now and then, or as regularly as a finger goes through a list"""
    axes, out, hand, since, hard, wait = turned(rnd), [], Springs(rnd, 1.2, .6, .006), 9., 0., 0.
    for _ in range(int(secs * HZ)):
        since += 1 / HZ
        if since > wait:
            since, hard, wait = 0., rnd.uniform(.04, .13), every * rnd.gauss(1, .05) if every else rnd.expovariate(1.2) + .15
        up = hard * (math.exp(-since / .03) * math.sin(2 * math.pi * 11 * since) + .5 * math.exp(-((since - .12) / .02) ** 2))
        out.append(felt(axes, 1 + up + hand.next(), hand.x))
    return out


def shaking(rnd, secs, hz=4.):
    axes, w = turned(rnd), 2 * math.pi * hz * rnd.uniform(.9, 1.1) / HZ
    return [felt(axes, 1 + 1.3 * math.sin(w * i), .5 * math.sin(w * i + 1)) for i in range(int(secs * HZ))]


def handled(rnd, secs):
    """picked up, looked at, turned over, put into a pocket: slow turns and single knocks"""
    a, out = turned(rnd)[0], []
    while len(out) < secs * HZ:
        b, n, lift, knock = turned(rnd)[0], int(rnd.uniform(.4, 1.6) * HZ), rnd.uniform(-.35, .35), rnd.uniform(0, .5)
        for i in range(n):
            part = (1 - math.cos(math.pi * i / n)) / 2
            at = [x * (1 - part) + y * part for x, y in zip(a, b)]
            up = 1 + lift * math.sin(2 * math.pi * i / n) + knock * math.exp(-i / HZ / .03) * math.cos(2 * math.pi * 15 * i / HZ)
            out.append([x / (math.hypot(*at) or 1) * up for x in at])
        a = b
        out += [a] * int(rnd.expovariate(.5) * HZ)
    return out[:int(secs * HZ)]


def sensed(rnd, moves):
    """as the sensor gives it: 62.5 times a second, 4096 = 1 g, with its noise and an error of scale and rest as real ones have"""
    scale, off = rnd.uniform(.95, 1.05), [rnd.uniform(-.06, .06) for _ in range(3)]
    out = bytearray()
    for a, b in zip(moves[::2], moves[1::2]):
        out += struct.pack("<3h", *(max(-32768, min(32764, int(4096 * ((x + y) / 2 * scale + o + rnd.gauss(0, .0055))) & ~3)) for x, y, o in zip(a, b, off)))
    return bytes(out)


def recorded(path):
    """a table of ms,x,y,z: the same as the simulator reads it"""
    rows = [tuple(map(float, line.split(","))) for line in Path(path).read_text().splitlines() if line[:1].isdigit()]
    out, i = bytearray(), 0
    for t in range(0, int(rows[-1][0]), 16):
        while rows[i + 1][0] <= t:
            i += 1
        a, b = rows[i], rows[i + 1]
        part = (t - a[0]) / (b[0] - a[0])
        out += struct.pack("<3h", *(max(-32768, min(32764, int(4096 * (x + (y - x) * part)) & ~3)) for x, y in zip(a[1:], b[1:])))
    return bytes(out)


def main(files):
    subprocess.run(["make", "-s", "-C", Path(__file__).resolve().parent, "sim"], check=True)
    for path in files:
        moves = recorded(path)
        with tempfile.NamedTemporaryFile() as f:
            f.write(moves)
            f.flush()
            said = subprocess.run([Path(__file__).resolve().parent / "sim", "none", f"wait:{len(moves) * 8 // 3 + 200},steps"], capture_output=True, text=True,
                                  env={**os.environ, "WALK": f.name, "ASAN_OPTIONS": "detect_leaks=0"}).stdout
        print(f"{path}: {next((line for line in said.splitlines() if ' steps in ' in line), said)}")


if __name__ == "__main__":
    main(sys.argv[1:]) if sys.argv[1:] else print(__doc__)
