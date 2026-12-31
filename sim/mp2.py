"""Frames of MPEG audio, layers 1 and 2, with any numbers in them. Few programs still write layer 2, and none of them all that its frames
can say; nothing writes layer 1 any more."""
LEVELS = [2 ** n - 1 for n in range(2, 17)]  # 3, 7, 15, ... 65535
A, B, C = [0, *LEVELS], [0, 3, 5, 7, 9, *LEVELS[2:12], 65535], [0, 3, 5, 9, *LEVELS[2:14]]
HIGH = [(4, A)] * 3 + [(4, B)] * 8 + [(3, [*B[:7], 65535])] * 12 + [(2, [0, 3, 5, 65535])] * 7  # for each band: bits, and how fine it can be
LOW = [(4, C)] * 2 + [(3, C[:8])] * 10
MPEG2 = [(4, [0, 3, 5, 7, 9, *LEVELS[2:13]])] * 4 + [(3, C[:8])] * 7 + [(2, C[:4])] * 19
RATES = {(1, 1): range(32, 449, 32), (1, 2): (32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384),
         (2, 1): (32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256), (2, 2): (8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160)}
HZ = (44100, 48000, 32000)
STEREO, JOINT, DUAL, MONO = range(4)


def rates(version, layer, mode):
    """Those allowed: layer 2 has the low ones for one channel only, and the high ones for two; with the lowest one of layer 1 there is
    hardly room for two"""
    return [k for k in RATES[version, layer] if version == 2 or not (k in ((32,), (32, 48, 56, 80))[layer - 1] and mode != MONO or k > 192 and mode == MONO and layer == 2)]


def frame(r, version, layer, hz, mode, kbps):
    """r: random.Random. hz: 0 to 2, see HZ"""
    pad, ext, crc, two = r.randrange(2), r.randrange(4), r.randrange(2), mode != MONO
    size = (kbps * 12000 // (HZ[hz] // version) + pad) * 4 if layer == 1 else kbps * 144000 // (HZ[hz] // version) + pad
    table = [(4, [0, *LEVELS[:14]])] * 32
    if layer == 2:
        each = kbps // (1 + two)
        table = MPEG2 if version == 2 else LOW[:12 if hz == 2 else 8] if each < 56 else HIGH[:30 if each >= 96 and hz != 1 else 27]
    bound = (4 * ext + 4 if mode == JOINT else 32) if two else 0  # from there on both channels have the same numbers, each as loud as it wants
    both = lambda band: 2 if two and band < bound else 1
    left, bits = size * 8 - 32 - 16 * crc, []
    left -= sum(n * both(b) for b, (n, _) in enumerate(table))
    fine = []
    for b, (n, levels) in enumerate(table):
        for c in range(both(b)):
            k = r.randrange(len(levels)) if r.random() < .6 else 0
            f = levels[k]
            groups, one = (12, {3: 5, 5: 7, 9: 10}.get(f, 3 * f.bit_length())) if layer == 2 else (12, f.bit_length())
            need = (1 + two) * 20 + groups * one if k else 0
            if need > left:
                k = f = need = 0
            left -= need
            bits.append((n, k))
            fine.append((b, c, f))
    loud = []
    for b, c, f in fine:
        loud += [r.randrange(4) if layer == 2 else 2 for _ in range(1 if both(b) == 2 or not two else 2) if f]
    if layer == 2:
        bits += [(2, k) for k in loud]
    bits += [(6, r.randrange(15, 63)) for k in loud for _ in range((3, 2, 1, 2)[k])]
    for _ in range(12):
        for b, c, f in fine:
            if f and layer == 2 and f in (3, 5, 9):
                bits.append(({3: 5, 5: 7, 9: 10}[f], r.randrange(f ** 3)))
            elif f:
                bits += [(f.bit_length(), r.randrange(f)) for _ in range(3 if layer == 2 else 1)]
    text = "".join(f"{v:0{n}b}" for n, v in bits)
    room = size * 8 - 32 - 16 * crc
    assert len(text) <= room, (len(text), room)
    head = bytes([0xFF, 0xF0 | (version == 1) << 3 | (4 - layer) << 1 | (not crc), (RATES[version, layer].index(kbps) + 1) << 4 | hz << 2 | pad << 1, mode << 6 | ext << 4])
    return head + bytes(2 * crc) + int(text.ljust(room, "0"), 2).to_bytes(room // 8, "big")
