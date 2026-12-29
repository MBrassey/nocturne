#!/usr/bin/env python3
"""Runs the finished system's storage code in an emulator, with the player's boot program and a
simulated flash chip: test_nand.py os/a02os.elf brec.bin

The boot program is the player's own and not part of this project (tools/parts.py unpacks it).
Needs the unicorn module, mkfs.fat and mcopy."""
import hashlib, os, random, struct, subprocess, sys, tempfile
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UcError
from unicorn.arm_const import *

elf, brec = sys.argv[1], open(sys.argv[2], 'rb').read()[:0xb508]
BREC, FROM, END, COPY = 0x10e900, 0x113900, 0x1163d0, 0x205000
SPP, PPB, SIZE, START = 16, 16, 512, 2048
PER = SPP * PPB                       # sectors in a block
ZONE = [1100 * PER, 300 * PER]
USER = 4096                           # first sector of the user's disk, as the driver counts
SECTORS = sum(ZONE) + START - USER
random.seed(7)

syms = {}
for l in subprocess.check_output(['arm-none-eabi-nm', elf], text=True).splitlines():
    a, _, n = l.rpartition(' ')
    syms[n] = int(a.split()[0], 16)
tmp = tempfile.mkdtemp()
subprocess.check_call(['arm-none-eabi-objcopy', '-O', 'binary', '-R', '.bss', '-R', '.noinit', elf, tmp + '/os.bin'])

# a FAT32 disk with one big and some small files
song = random.randbytes(3_000_011)
open(tmp + '/song.mp3', 'wb').write(song)
with open(tmp + '/disk', 'wb') as f:
    f.truncate(SECTORS * 512)
subprocess.check_call(['mkfs.fat', '-S', '1024', '-F', '32', '-s', '2', tmp + '/disk'], stdout=subprocess.DEVNULL)
subprocess.check_call(['mmd', '-i', tmp + '/disk', '::Music'])
subprocess.check_call(['mcopy', '-i', tmp + '/disk', tmp + '/song.mp3', '::Music/A long song name.mp3'])
disk = open(tmp + '/disk', 'rb').read()
# free space: every sector different, so that a wrong one shows
disk = disk[:20000 * 512] + b''.join(struct.pack('<I', i) * 128 for i in range(20000, SECTORS))


class Flash:
    """(block, page) -> data, spare. Blocks are scattered; some have newer pages in a log block."""
    def __init__(self):
        self.p, self.fail, self.weak = {}, set(), 0       # weak: so many reads need a second try
        self.free = list(range(40, 1900))
        random.shuffle(self.free)
        self.zones, self.logs = [], 0
        lba0 = 0
        for z, size in enumerate(ZONE):
            blocks = size // PER
            phys = [self.free.pop() for _ in range(blocks)]
            for b in range(blocks):
                for pg in range(PPB):
                    self.put(phys[b], pg, self.sectors(lba0 + b * PER + pg * SPP))
            # logs: half in order (newest pages first in the block), half through a page table
            log, bitmap = b'', 0
            first = (USER - START) // PER if not z else 0
            for i in range(14):
                b, new = first + i * 3 + (i > 9) * 240, self.free.pop()
                for pg in range(PPB):   # what the old block holds for these must not be seen
                    if i % 2 or pg <= 9:
                        self.p[phys[b], pg] = (b'\xee' * SPP * 512, b'\0' * 8)
                if i % 2 == 0:
                    bitmap |= 1 << i
                    for pg in range(10):
                        self.put(new, pg, self.sectors(lba0 + b * PER + pg * SPP))
                    log += struct.pack('<4H', b, new, 9, 0)
                else:
                    order = random.sample(range(PPB - 1), PPB - 1)
                    self.put(phys[b], PPB - 1, self.sectors(lba0 + b * PER + (PPB - 1) * SPP))
                    table = [0xffff] * 512
                    for at, pg in enumerate(order):
                        self.put(new, at, self.sectors(lba0 + b * PER + pg * SPP))
                        table[pg] = at
                    self.put(new, PPB - 1, struct.pack('<512H', *table))
                    log += struct.pack('<4H', b, new, PPB - 1, 0)
                self.logs += 1
            logblk, dirblk = self.free.pop(), self.free.pop()
            self.put(logblk, 3, log.ljust(512, b'\xff'))
            offset, directory = 4 if not z else 0, [0xffff] * 256
            for seg in range((blocks + 255) // 256):
                t = [0xffff] * 512
                t[:256] = (phys[seg * 256:seg * 256 + 256] + [0xffff] * 256)[:256]
                raw, blk = struct.pack('<512H', *t), self.free.pop()
                for pg in range(seg + 2):   # the last written page is the one that counts
                    good = pg == seg + 1
                    self.put(blk, pg, raw if good else bytes(1024),
                             struct.pack('<4H', 0, sum(t) & 0xffff if good else 0, 0, 0))
                directory[seg + offset] = blk
            self.put(dirblk, 5, struct.pack('<256H', *directory))
            self.zones.append((dirblk, 5, logblk, 3, size, blocks, 0, 0, bitmap))
            lba0 += size

    def sectors(self, lba):               # as counted from START
        at = lba + START - USER
        return b''.join(disk[(at + i) * 512:(at + i + 1) * 512] if at + i >= 0 else b'\x11' * 512 for i in range(SPP))

    def put(self, b, p, data, spare=b'\0' * 8):
        self.p[b, p] = (data.ljust(SPP * 512, b'\xff'), spare)


class Player:
    def __init__(self, flash):
        self.f, self.reg, self.ms, self.ins, self.cmds, self.moved = flash, {}, 0, 0, set(), 0
        self.last, flash.weak = None, 3
        u = self.u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
        u.mem_map(0x100000, 0x38000); u.mem_map(0x200000, 0x8000)
        u.mem_map(0xc0000000, 0x200000); u.mem_map(0xe0000000, 0x100000); u.mem_map(0x7ff0000, 0x1000)
        u.mem_write(BREC, brec)
        u.hook_add(UC_HOOK_MEM_WRITE, self.wr, begin=0xc0000000, end=0xc01fffff)
        u.hook_add(UC_HOOK_MEM_READ, self.rd, begin=0xc0000000, end=0xc01fffff)
        w = u.mem_write
        cfg = bytearray(32)
        struct.pack_into('<BBBxB', cfg, 8, 2, 1, 40, SPP)
        struct.pack_into('<IHHHHH', cfg, 16, START, 0, PPB, PPB, 4096, 4095)
        w(0x203770, bytes(cfg))
        for i, z in enumerate(flash.zones):
            w(0x203720 + 20 * i, struct.pack('<4HIHBH', *z[:6], z[6], z[8]) + b'\0')
        w(0x203680, b'\4')
        for i in range(3): w(0x203790 + 12 * i, b'\xb0')
        w(0x203710, struct.pack('<3I', 0x11639d, 0x116375, 0x116345))
        w(0x20370c, struct.pack('<I', 0x10e901))
        w(0x203628, struct.pack('<I', USER + SECTORS)); w(0x203638, struct.pack('<I', USER * 512))
        w(0x20369c, b'\1\4'); w(0xc0150039, b'\1'); w(0xc015003c, b'\x3f')   # the chip knows second tries; the first part needed one
        w(0xc0001010, struct.pack('<I', 0x5b))                  # a pin setting, which the driver notes down in its own code
        self.call(0x119910)                                     # the boot program's own mount
        assert bytes(u.mem_read(0x1163cc, 4)) == b'\x5b\0\0\0', 'no second try happened'
        w(0x120000, open(tmp + '/os.bin', 'rb').read())
        self.stops = {syms['main']: None, syms['sd_init']: 1, syms['clock_ms']: 'ms'}
        for a in self.stops: u.hook_add(UC_HOOK_CODE, self.stub, begin=a & ~1, end=a & ~1)
        for a, b in ((0x114c44, 0x114d44), (0x114698, 0x11473c)):   # past the first two instructions
            u.hook_add(UC_HOOK_CODE, self.never, begin=a - FROM + COPY + 4, end=b - FROM + COPY)
        self.call(0x120000, sp=0x11ff00)                        # start.s: moves the code, wipes the rest
        self.moved = 1
        assert u.mem_read(FROM, 16) == b'\xac\x57\xac\x57' * 4

    def never(self, u, a, n, _): raise SystemExit('FAIL: the flash would be changed at %#x' % a)

    def stub(self, u, a, n, _):
        r = self.stops[a]
        self.ms += 1
        if r is not None: u.reg_write(UC_ARM_REG_R0, self.ms if r == 'ms' else r)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    def rd(self, u, _, a, n, v, __):
        if a & ~3 == 0xc0150004: u.mem_write(0xc0150004, struct.pack('<I', self.reg.get('status', 0x512)))
        if a & ~3 == 0xc0070404: u.mem_write(0xc0070404, bytes(4))

    def wr(self, u, _, a, n, v, __):
        self.reg[a] = v
        if a in (0xc0150020, 0xc0150024): self.cmds.add((a & 0xff, v))
        if a != 0xc0070404 or not v & 1: return
        ram = lambda x: x - 0xfe00000 if 0x10000000 <= x < 0x10008000 else x
        if self.reg[0xc0070400] == 0x20000:             # the driver copies memory with it too
            u.mem_write(ram(self.reg[0xc0070410]), bytes(u.mem_read(ram(self.reg[0xc0070408]), self.reg[0xc0070418])))
            return
        assert self.reg[0xc0070400] == 0x98 and self.reg[0xc0070408] == 0xc0150010, 'not a read'
        row, col, n = self.reg[0xc0150018], (self.reg[0xc0150014] & 0xffff) >> 9, self.reg[0xc0070418]
        to = ram(self.reg[0xc0070410])
        if to == 0x148000 and not self.moved: to = 0x130000
        assert n <= 1024 or to != 0x207b00
        assert 0x100000 <= to < 0x138000 or 0x200000 <= to < 0x208000, hex(to)
        key = divmod(row, PPB)
        data, spare = self.f.p.get(key, (b'\xff' * SPP * 512, b'\xff' * 8))
        again, self.f.weak = self.f.weak > 0 and self.last != key, self.f.weak - (self.last != key and key in self.f.p)
        self.last = key
        self.reg['status'] = 0x3f0512 if key in self.f.fail or again and key in self.f.p else 0x512 if key in self.f.p else 0x012
        u.mem_write(to, data[col * 512:col * 512 + n]); u.mem_write(0xc015004c, spare)

    def call(self, f, *args, sp=0x117f00):
        u = self.u
        for i, v in enumerate(args): u.reg_write(UC_ARM_REG_R0 + i, v)
        u.reg_write(UC_ARM_REG_SP, sp); u.reg_write(UC_ARM_REG_LR, 0x7ff0001)
        try: u.emu_start(f | 1, 0x7ff0000, timeout=40_000_000)
        except UcError as e: raise SystemExit('FAIL: %s at %#x' % (e, u.reg_read(UC_ARM_REG_PC)))
        assert u.reg_read(UC_ARM_REG_PC) == 0x7ff0000, 'hangs at %#x' % u.reg_read(UC_ARM_REG_PC)
        r = u.reg_read(UC_ARM_REG_R0)
        return r - (1 << 32) if r >> 31 else r

    def __call__(self, name, *args): return self.call(syms[name], *args)


tests = 0
def ok(what, good):
    global tests
    tests += 1
    print('%s %s' % ('ok  ' if good else 'FAIL', what))
    if not good: raise SystemExit(1)

def divided(p, a, b):
    M = 0xffffffff
    p.call(syms['__aeabi_uldivmod'], a & M, a >> 32, b & M, b >> 32)
    r = [p.u.reg_read(UC_ARM_REG_R0 + i) for i in range(4)]
    return (r[0] | r[1] << 32, r[2] | r[3] << 32) == divmod(a, b)

flash = Flash()
BUF = 0x10a000
p = Player(flash)
ok('64-bit division', all(divided(p, random.getrandbits(random.randint(1, 64)), random.getrandbits(random.randint(1, 63)) or 1) for _ in range(400)))
ok('accepted after a normal start', p('nand_init') == 0)
ok('size', struct.unpack('<I', p.u.mem_read(syms['nand_sectors'], 4))[0] == SECTORS)
same = True
for i in range(1500):
    n = random.choice((1, 1, 2, 3, 8, 15, 16, 17, 32))
    lba = random.randrange(SECTORS - n) if i % 3 else random.randrange(60 * PER) + random.choice((0, 240 * PER, ZONE[0] + START - USER))
    p.u.mem_write(BUF + n * 512, b'edge')
    same = same and p('nand_read', lba, n, BUF) == 0 and p.u.mem_read(BUF, n * 512) == disk[lba * 512:(lba + n) * 512] and p.u.mem_read(BUF + n * 512, 4) == b'edge'
ok('1500 reads all over, %d blocks with newer pages' % flash.logs, same)
ok('across the end refused', p('nand_read', SECTORS - 1, 2, BUF) == -1 and p('nand_read', SECTORS, 1, BUF) == -1)

FS, FIL, NAME, GOT = 0x10a000, 0x10b000, 0x10c000, 0x10c100
OUT = 0x10d000
p = Player(flash)
p.u.mem_write(NAME, b'\0'); ok('file system found', p('f_mount', FS, NAME, 1) == 0)
p.u.mem_write(NAME, b'Music/A long song name.mp3\0')
ok('file opened', p('f_open', FIL, NAME, 1) == 0)
h, odd = b'', 0
while True:
    n = random.choice((4096, 4096, 1000, 8192)); odd ^= 1
    assert p('f_read', FIL, OUT + odd, n, GOT) == 0
    got = struct.unpack('<I', p.u.mem_read(GOT, 4))[0]
    h += p.u.mem_read(OUT + odd, got)
    if got < n: break
ok('a 3 MB file reads back exactly', hashlib.sha256(h).digest() == hashlib.sha256(song).digest())
p.u.mem_write(NAME, b'new.txt\0'); ok('creating a file is refused', p('f_open', FIL, NAME, 0x0a) == 10)
print('    chip commands used:', sorted((hex(a), hex(v)) for a, v in p.cmds))

bad = Flash.__new__(Flash); bad.__dict__ = dict(flash.__dict__, fail=set(k for k in flash.p if k[0] == flash.zones[1][0]))
p = Player(flash); p('nand_init'); p.f = bad
ok('an unreadable table is an error', p('nand_read', SECTORS - 5, 1, BUF) == -1)
p = Player(flash); p('nand_init')
hit = {}
p.u.hook_add(UC_HOOK_CODE, lambda u, a, n, d: hit.update(n=1), begin=syms['damaged'], end=syms['damaged'])
p.f = Flash.__new__(Flash); p.f.__dict__ = dict(flash.__dict__, p={k: (v[0], b'\x55' * 8 if v[1] != b'\0' * 8 else v[1]) for k, v in flash.p.items()})
ok('a damaged table is an error, not a hang', p('nand_read', SECTORS - 5, 1, BUF) == -1 and hit)
ok('and the storage stays off', p('nand_read', 0, 1, BUF) == -1)
for name, at, val, want in (('unknown boot program', COPY + 0x500, b'\1', 21), ('no boot program', COPY, bytes(4), 1), ('changes not yet written', 0x203790, b'\xb8', 40), ('the start after an installation', 0x203690, b'\xc8', 43),
                            ('impossible sizes', 0x203628, bytes(4), 32), ('strange pointer', 0x203710, bytes(4), 5)):
    p = Player(flash); p.u.mem_write(at, val)
    ok('refused: ' + name, p('nand_init') == want and p('nand_read', 0, 1, BUF) == -1)
print('%d of %d passed' % (tests, tests))
