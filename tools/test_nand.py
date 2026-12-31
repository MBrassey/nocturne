#!/usr/bin/env python3
"""Runs the finished system's storage code in an emulator, with the player's boot program and a
simulated flash chip: test_nand.py os/a02os.elf brec.bin

The boot program is the player's own and not part of this project (tools/parts.py unpacks it).
Needs the unicorn module, mkfs.fat and mcopy."""
import hashlib, os, random, struct, subprocess, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import image
from emulator import watch
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0
from storage_sim import BUF, CHIP, COPY, FROM, IMG_AT, READS, Board, Flash, symbols

elf, brec = sys.argv[1], open(sys.argv[2], 'rb').read()[:0xb508]
SPP, PPB, SIZE, START = 16, 16, 512, 2048
PER = SPP * PPB                       # sectors in a block
IMG = 12                              # these are small: more of them for the firmware image
ZONE = [1100 * PER, 300 * PER]
USER = 4096                           # first sector of the user's disk, as the driver counts
SECTORS = sum(ZONE) + START - USER
random.seed(7)

syms, folder = symbols(elf), os.path.dirname(elf)
tmp = tempfile.mkdtemp()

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


FILES = {name.encode() for name, *_ in image.ADD}
def firmware():
    """A firmware image with the system's own files behind some others."""
    files = [(b'OTHER%03dBIN' % i, random.randbytes(512 * random.randint(1, 9))) for i in range(60)]
    files += [(name.encode(), image.pad((image.ROOT / path).read_bytes())) for name, path, _ in image.ADD]
    out, at = bytearray(image.DIR_END), image.DIR_END // 512
    for i, (name, body) in enumerate(files):
        if name in FILES:                                # each on pages of its own, so that one can be unreadable alone
            out += bytes(-(len(out) + IMG_AT * 512) % (SPP * 512))
            at = len(out) // 512
        struct.pack_into('<11s5xII4xI', out, image.DIR + 32 * i, name, at, len(body), image.sum32(body))
        out += body
        at += len(body) // 512
    room = (IMG * PER - IMG_AT) * 512
    assert len(out) <= room, 'more blocks for the image, please'
    return bytes(IMG_AT * 512) + bytes(out) + random.randbytes(room - len(out)), dict(files)


class Disk(Flash):
    """Blocks are scattered; some have newer pages in a log."""
    def __init__(self):
        super().__init__(SPP, PPB)
        self.free = list(range(40, 1900))
        random.shuffle(self.free)
        self.zones, self.logs = [], 0
        # the firmware image: each block twice
        (self.image, self.files), self.table = firmware(), random.sample(range(2, 40), 2 * IMG)
        for i, blk in enumerate(self.table):
            for pg in range(PPB):
                self.put(blk, pg, self.image[(i % IMG * PPB + pg) * SPP * 512:][:SPP * 512])
        lba0 = 0
        for z, size in enumerate(ZONE):
            blocks = size // PER
            phys = [self.free.pop() for _ in range(blocks)]
            put = lambda b, *page: self.put(b + z * CHIP, *page)
            for b in range(blocks):
                for pg in range(PPB):
                    put(phys[b], pg, self.sectors(lba0 + b * PER + pg * SPP))
            # logs: half in order (newest pages first in the block), half through a page table
            log, bitmap = b'', 0
            first = (USER - START) // PER if not z else 0
            for i in range(14):
                b, new = first + i * 3 + (i > 9) * 240, self.free.pop()
                for pg in range(PPB):   # what the old block holds for these must not be seen
                    if i % 2 or pg <= 9:
                        put(phys[b], pg, b'\xee' * SPP * 512)
                if i % 2 == 0:
                    bitmap |= 1 << i
                    for pg in range(10):
                        put(new, pg, self.sectors(lba0 + b * PER + pg * SPP))
                    log += struct.pack('<4H', b, new, 9, 0)
                else:
                    order = random.sample(range(PPB - 1), PPB - 1)
                    put(phys[b], PPB - 1, self.sectors(lba0 + b * PER + (PPB - 1) * SPP))
                    table = [0xffff] * 512
                    for at, pg in enumerate(order):
                        put(new, at, self.sectors(lba0 + b * PER + pg * SPP))
                        table[pg] = at
                    put(new, PPB - 1, struct.pack('<512H', *table), struct.pack('<4H', 0xd8ff | z << 8, sum(table) & 0xffff, 0, 0))    # as the driver marks it
                    log += struct.pack('<4H', b, new, PPB - 1, 0)
                self.logs += 1
            logblk, dirblk = self.free.pop(), self.free.pop()
            empty = [self.free.pop() for _ in range(5)]      # and how often each was emptied
            log = log.ljust(128, b'\xff') + struct.pack('<5H', *empty).ljust(80, b'\xff') + struct.pack('<5H', 3, 1, 0, 2, 1).ljust(80, b'\xff')
            put(logblk, 3, log.ljust(512, b'\xff'))
            offset, directory = 4 if not z else 0, [0xffff] * 256
            for seg in range((blocks + 255) // 256):
                t = [0xffff] * 512
                t[:256] = (phys[seg * 256:seg * 256 + 256] + [0xffff] * 256)[:256]
                raw, blk = struct.pack('<512H', *t), self.free.pop()
                for pg in range(seg + 2):   # the last written page is the one that counts
                    good = pg == seg + 1
                    put(blk, pg, raw if good else bytes(1024),
                             struct.pack('<4H', 0, sum(t) & 0xffff if good else 0, 0, 0))
                directory[seg + offset] = blk
            put(dirblk, 5, struct.pack('<256H', *directory))
            self.zones.append((dirblk, 5, logblk, 3, size, blocks, 0, 0, bitmap))
            lba0 += size

    def sectors(self, lba):               # as counted from START
        at = lba + START - USER
        return b''.join(disk[(at + i) * 512:(at + i + 1) * 512] if at + i >= 0 else b'\x11' * 512 for i in range(SPP))

    def put(self, b, p, data, spare=b'\0' * 8):
        self.p[b, p] = (data.ljust(SPP * 512, b'\xff'), spare)


class Player(Board):
    """after a start at which the boot program had nothing to repair"""
    def __init__(self, flash):
        super().__init__(flash, syms, brec)
        flash.weak = 3
        self.shape(len(ZONE), 4096, START)
        for i, z in enumerate(flash.zones):
            self.w(0x203720 + 20 * i, struct.pack('<4HIHBH', *z[:6], z[6], z[8]) + b'\0')
        self.w(0x203680, b'\4')
        for i in range(3): self.w(0x203790 + 12 * i, b'\xb0')
        self.w(0x203628, struct.pack('<I', USER + SECTORS)); self.w(0x203638, struct.pack('<I', USER * 512))
        self.call(0x119910)                                     # the boot program's own mount
        assert self.r(0x1163cc, 4) == b'\x10\0\0\0', 'no second try happened'   # the first part needed one
        self.system(folder)
        self.allow(READS)                                       # as in a finished system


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

flash = Disk()
p = Player(flash)
ok('64-bit division', all(divided(p, random.getrandbits(random.randint(1, 64)), random.getrandbits(random.randint(1, 63)) or 1) for _ in range(400)))
state = p('nand_init'); ok('accepted after a normal start: %d' % state, state == 0)
ok('size', struct.unpack('<I', p.u.mem_read(syms['nand_sectors'], 4))[0] == SECTORS)
def disk_ok(p, times):
    for i in range(times):
        n = random.choice((1, 1, 2, 3, 8, 15, 16, 17, 32))
        lba = random.randrange(SECTORS - n) if i % 3 else random.randrange(60 * PER) + random.choice((0, 240 * PER, ZONE[0] + START - USER))
        p.u.mem_write(BUF + n * 512, b'edge')
        if p('nand_read', lba, n, BUF) or p.u.mem_read(BUF, n * 512 + 4) != disk[lba * 512:(lba + n) * 512] + b'edge': return False
    return True
ok('1500 reads all over, %d blocks with newer pages' % flash.logs, disk_ok(p, 1500))
ok('across the end refused', p('nand_read', SECTORS - 1, 2, BUF) == -1 and p('nand_read', SECTORS, 1, BUF) == -1)

def image_ok(p, times):
    for i in range(times):
        n = random.choice((1, 1, 2, 15, 16, 17, 32, 40))
        at = random.randrange(IMG * PER - IMG_AT - n)
        p.u.mem_write(BUF, b'\x5a' * (n * 512 + 4))
        if p('nand_system', at, n, BUF) or p.u.mem_read(BUF, n * 512 + 4) != flash.image[(IMG_AT + at) * 512:(IMG_AT + at + n) * 512] + b'\x5a' * 4: return False
    return True

def without(pages): return flash.copy(fail=pages)

ok('300 reads of the firmware image', image_ok(p, 300))
ok('files and image by turns', all(disk_ok(p, random.randint(1, 3)) and image_ok(p, random.randint(1, 3)) for _ in range(150)))
first, second = ({(b, pg) for b in flash.table[i:i + IMG] for pg in range(PPB)} for i in (0, IMG))
p.f = without(first); ok('its second copy, if the first cannot be read', image_ok(p, 100))
p.f = without(second); ok('and the other way round', image_ok(p, 100))
p.f = without(first | second); ok('neither: an error', p('nand_system', 1, 15, BUF) == -1)
p.f = flash; ok('and afterwards all is well', image_ok(p, 100) and p('nand_read', 77, 1, BUF) == 0 and p.u.mem_read(BUF, 512) == disk[77 * 512:78 * 512])

turns = []  # when the sound gets its turn: after so many further reads of the same page
p.u.ctl_remove_cache(syms['audio_pump'], syms['audio_pump'] + 64)
p.u.hook_add(UC_HOOK_CODE, lambda u, a, n, d: turns.append(p.nth), begin=syms['audio_pump'], end=syms['audio_pump'])
def tried(p, what, at, hard):  # half a page that can only be read after so many more tries
    p.f = flash; p(what, at, 8, BUF)  # so all tables for it are in memory
    p.f, p.before = flash.copy(tries=hard), None; turns.clear()
    want = (disk[at * 512:] if what == 'nand_read' else flash.image[(IMG_AT + at) * 512:])[:4096]
    return p(what, at, 8, BUF) == 0 and p.u.mem_read(BUF, 4096) == want and turns == list(range(hard + 1))
ok('pages that need up to 4 more tries: the sound has its turn before each', all(tried(p, 'nand_read', 16 * at, hard) and tried(p, 'nand_system', 16 * at + 11, hard) for hard in range(5) for at in range(5 * hard, 5 * hard + 5)))
told = []  # all that goes to the chip's controller
watch(p.u, UC_HOOK_MEM_WRITE, lambda u, x, a, n, v, y: told.append((a, v)), 0xc0150000, 0xc01500ff)
def commands(p, before):  # for pages that need four more tries; before: what is called before each
    p.u.mem_write(0x203718, struct.pack('<I', before)); told.clear()
    assert p('nand_read', 160, 32, BUF) == 0 and p('nand_system', 11, 32, BUF) == 0
    return told[:]
p.f, ours = flash.copy(tries=4), p.r32(0x203718)
ok('..and the chip is told the same as without that', commands(p, 0x116345 - FROM + COPY) == commands(p, ours) and len(told) > 200)
p.f = flash.copy(tries=2); ok('files and image, everything at the third try', disk_ok(p, 200) and image_ok(p, 200))
p.f = flash.copy(tries=8); turns.clear()
ok('one that needs more than 7 is an error, but no longer wait', p('nand_read', 9000, 8, BUF) == -1 and set(turns) == set(range(7)))
p.f = flash

# what is read when it is needed (load.c, app.c, player.c)
def section(name):
    f = os.path.join(tmp, name)
    subprocess.check_call(['arm-none-eabi-objcopy', '-O', 'binary', '-j', '.' + name, elf, f])
    return open(f, 'rb').read()

APPS = 'libapp', 'photos', 'videos', 'books', 'memos', 'clockapp', 'toneapp', 'files', 'stepsapp', 'radioapp', 'fileask', 'filejob', 'card', 'recorder', 'usbapp'  # app.h
RADIO, WALL = APPS.index('radioapp'), syms['art_wall']
wall = flash.files[b'NOCWALL ART']
lists = syms['__lists_start'], syms['__lists_end'] - syms['__lists_start']
CODEC, MOST = syms['__codec_start'], syms['__codec_most']
def there(p, name): return p.u.mem_read(CODEC, len(section(name))) == section(name)
ok('what only the start needs is there first, and the radio after it', there(p, 'start') and p('player_radio') == 1 and there(p, 'radio'))
p.u.mem_write(WALL, wall)
def opened(p, i):
    p.u.mem_write(lists[0], b'\x77' * lists[1])
    p('codec_lend'); p.u.mem_write(CODEC, bytes(512))
    r, part = p('app_load', i), section(APPS[i])
    return r == 1 and (i != RADIO or there(p, 'radio')) and p.u.mem_read(WALL, len(part)) == part and p.u.mem_read(lists[0], lists[1]) == bytes(lists[1]) and \
        p.u.mem_read(syms['app'], 4) == struct.pack('<I', WALL)
def closed(p):
    p('app_unload')
    return p.u.mem_read(WALL, len(wall)) == wall and p.u.mem_read(syms['app'], 4) == bytes(4) and struct.unpack('<I', p.u.mem_read(syms['have_wall_art'], 4))[0] == 1
ok('every program is loaded with empty variables, and the wallpaper comes back', all(opened(p, i) and closed(p) for i in range(len(APPS))))
def part_loaded(p, name, i):  # as photos.c and files.c do it: there is less room than the list of files needs, and the rest of the program stays
    PART, ROOM = syms[name + '_part'], syms['__' + name + '_part_most']
    p.u.mem_write(BUF, b'NOC%s%dAPP\0' % (name[:4].upper().encode(), i))
    common, part = p.u.mem_read(WALL, PART - WALL), section(name + str(i))
    p.u.mem_write(PART + ROOM, b'edge')
    r = p('load', BUF, PART, ROOM)
    return r == len(image.pad(part)) and p.u.mem_read(PART, len(part)) == part and p.u.mem_read(WALL, PART - WALL) == common and p.u.mem_read(PART + ROOM, 4) == b'edge'
ok('the parts of Photos by turns', opened(p, APPS.index('photos')) and all(part_loaded(p, 'photos', i) for i in (0, 1, 0, 2, 3, 1, 3, 2, 0, 4, 1, 4, 3, 5, 0, 5, 1, 5, 2, 5, 3, 5, 4)))
ok('the parts of Files by turns', opened(p, APPS.index('files')) and all(part_loaded(p, 'files', i) for i in (0, 1, 0, 1, 1)))
def part_copied(p, i):  # as libapp.c does it: it comes by way of the drawing buffer
    p.u.mem_write(BUF, b'NOCLIBA%dAPP\0' % i)
    part = section(f'libapp{i}')
    return len(part) <= syms['__libapp_part_most'] and p('load', BUF, syms['strip'], 2048) == len(image.pad(part)) and p.u.mem_read(syms['strip'], len(part)) == part
ok('the parts of the Library by turns', opened(p, APPS.index('libapp')) and all(part_copied(p, i) for i in (1, 0, 2, 1, 2, 0, 1)))
p.u.mem_write(BUF, b'NOCLIBAWAPP\0')
words = section('libapp_words')
ok('the constants of the Library, by way of the buffer for drawing', p('load', BUF, syms['strip'], 5120) == len(image.pad(words)) and p.u.mem_read(syms['strip'], len(words)) == words)
def begins(p):  # what opens a book, as books.c loads it: into the buffer for drawing, where it was linked to
    books, part = p.u.mem_read(WALL, len(section('books'))), section('books_open')
    p.u.mem_write(BUF, b'NOCBOOK0APP\0')
    r = p('load', BUF, syms['strip'], 5120)
    return r == len(image.pad(part)) and p.u.mem_read(syms['strip'], len(part)) == part and p.u.mem_read(WALL, len(books)) == books == section('books')
ok('what opens a book, beside its program', opened(p, APPS.index('books')) and begins(p))
COVERS, COVER_MOST = ('find', 'jpeg', 'more', 'keep', 'png', 'book', 'film'), syms['__cover_most']
def cover_loaded(p, i):  # as covers.c does it: what the parts hand to each other lies behind them, and stays
    p.u.mem_write(BUF, b'NOCCOVE%dAPP\0' % (i + 1))
    part = section('cover' + COVERS[i])
    p.u.mem_write(WALL + COVER_MOST, b'edge')
    r = p('load', BUF, WALL, COVER_MOST)
    return r == len(image.pad(part)) and p.u.mem_read(WALL, len(part)) == part and p.u.mem_read(WALL + COVER_MOST, 4) == b'edge'
ok('the parts that make covers by turns, and the wallpaper comes back', all(cover_loaded(p, i) for i in (0, 1, 0, 2, 0, 4, 0, 5, 0, 6, 0, 3, 0, 1, 3)) and closed(p))
def ground(p, x0=0, x1=128, rows=20, first=0):  # the wallpaper as it is drawn, a strip at a time
    out = b''
    for y in range(first, 160, rows):
        p('g_strip', x0, x1, y, min(rows, 160 - y)); p('style_backdrop', 0, 2)
        out += b''.join(p.u.mem_read(syms['strip'] + 256 * r + 2 * x0, 2 * (x1 - x0)) for r in range(min(rows, 160 - y)))
    return out
SHAPES = (0, 128, 20, 0), (0, 128, 20, 7), (64, 126, 18, 85), (2, 64, 1, 0), (0, 128, 13, 3)
seen = [ground(p, *shape) for shape in SHAPES]
def drawn_meanwhile(p, i):  # a part for covers has its place, and the wallpaper is seen all the same
    r = cover_loaded(p, i)
    p.u.mem_write(syms['cover_part'], bytes([i + 1]))
    return r and [ground(p, *shape) for shape in SHAPES] == seen
ok('the wallpaper behind the covers that are being made', len(set(seen[0])) > 9 and all(drawn_meanwhile(p, i) for i in range(len(COVERS))))
p('wall_back'); ok('and it comes back', closed(p) and p.u.mem_read(syms['cover_part'], 1) == bytes(1) and [ground(p, *shape) for shape in SHAPES] == seen)
KEPT, KEY = lists[1] - syms['__song_cover'], 12  # the variables that stay under Now playing; where struct app has key()
def under(p, name):  # app_aside() and app_again(), with the cover of the song in between: the variables are as they were
    i, part, keys, kept = APPS.index(name), section(name), [], random.randbytes(KEPT)
    def key(u, *_): keys.append(u.reg_read(UC_ARM_REG_R0)); u.reg_write(UC_ARM_REG_R0, 1); u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
    def there(): return p.u.mem_read(WALL, len(part)) == part and p.u.mem_read(syms['app'], 4) == struct.pack('<I', WALL)
    def gone(): return p.u.mem_read(WALL, len(wall)) == wall and p.u.mem_read(syms['app'], 4) == bytes(4)
    good, at = opened(p, i), struct.unpack('<I', p.u.mem_read(WALL + KEY, 4))[0] & ~1
    hook = p.u.hook_add(UC_HOOK_CODE, key, begin=at, end=at)
    p.u.mem_write(lists[0], kept); p('app_aside'); good &= gone() and drawn_meanwhile(p, 1)
    p.u.mem_write(lists[0] + KEPT, random.randbytes(lists[1] - KEPT)); p.u.mem_write(syms['app_under'], b'\2')
    good &= p('app_again', i, 0) == 1 and there() and [ground(p, *shape) for shape in SHAPES] == seen  # it works a little, and is not on show
    p('app_aside'); good &= gone() and [ground(p, *shape) for shape in SHAPES] == seen
    good &= p('app_again', i, 1) == 1 and there() and p.u.mem_read(syms['app_under'], 1) == p.u.mem_read(syms['cover_part'], 1) == bytes(1)
    p.u.hook_del(hook)
    return good and p.u.mem_read(lists[0], KEPT) == kept and keys == [17, 16] and closed(p)  # KEY_ANEW, KEY_AGAIN
for name in ('memos', 'libapp', 'files'):
    ok('under Now playing, and on show again: ' + name, under(p, name))
for i, part in ((3, 'flac'), (4, 'aac'), (1, 'mp3'), (5, 'aac'), (6, 'vorbis'), (7, 'wma'), (8, 'ape'), (9, 'mp2'), (10, 'film'), (11, 'radio'), (12, 'start'), (3, 'flac'), (2, 'mp2'), (3, 'flac'), (1, 'mp3')):
    r = p('decoder', i)
    ok('decoder %d: %s is in memory' % (i, part), r and there(p, part))
ok('the code of the start comes back for a trial', p('player_start_code') == 1 and there(p, 'start') and p('decoder', 1))
at = flash.image.index(section('memos'))
p.f = without({(b, at // 512 // SPP % PPB) for i, b in enumerate(flash.table) if i % IMG == at // 512 // PER})
ok('a program that cannot be read: the wallpaper is back', p('app_load', APPS.index('memos')) == 0 and closed(p) and opened(p, APPS.index('clockapp')) and closed(p))
p.f = flash; opened(p, APPS.index('memos')); p('app_aside'); p.f = without({(b, at // 512 // SPP % PPB) for i, b in enumerate(flash.table) if i % IMG == at // 512 // PER})
ok('..and one that cannot be read again is closed', p('app_again', APPS.index('memos'), 1) == 0 and p.u.mem_read(syms['app_under'], 1) == bytes(1) and closed(p))
at = flash.image.index(section('aac')) + SPP * 512  # a page that no other file shares
p.f = flash; p('decoder', 1)
p.f = without({(b, at // 512 // SPP % PPB) for i, b in enumerate(flash.table) if i % IMG == at // 512 // PER})
ok('a decoder that cannot be read, and the next one', p('decoder', 4) == 0 and p('decoder', 1) and there(p, 'mp3'))
at = flash.image.index(section('radio'))
p.f = without({(b, at // 512 // SPP % PPB) for i, b in enumerate(flash.table) if i % IMG == at // 512 // PER})
ok('the radio cannot be read: its screen does not open, and the wallpaper is back', p('app_load', RADIO) == 0 and closed(p) and p('decoder', 1) and there(p, 'mp3'))
p.f = flash

FS, FIL, NAME, GOT = 0x10a000, 0x10b000, 0x10c000, 0x10c100
OUT = 0x10d000
p = Player(flash)
p.u.mem_write(NAME, b'1:\0'); ok('no file system before the driver has started', p('f_mount', FS, NAME, 1) != 0)
ok('file system found', p('nand_init') == 0 and p('f_mount', FS, NAME, 1) == 0)
p.u.mem_write(NAME, b'1:/Music/A long song name.mp3\0')
ok('file opened', p('f_open', FIL, NAME, 1) == 0)
h, odd = b'', 0
while True:
    n = random.choice((4096, 4096, 1000, 8192)); odd ^= 1
    assert p('f_read', FIL, OUT + odd, n, GOT) == 0
    got = struct.unpack('<I', p.u.mem_read(GOT, 4))[0]
    h += p.u.mem_read(OUT + odd, got)
    if got < n: break
ok('a 3 MB file reads back exactly', hashlib.sha256(h).digest() == hashlib.sha256(song).digest())
ok('nothing was written to the flash by reading', not flash.programs and not flash.erases)

p = Player(flash); p('nand_init'); p.f = without({k for k in flash.p if k[0] == CHIP + flash.zones[1][0]})
ok('an unreadable table is an error', p('nand_read', SECTORS - 5, 1, BUF) == -1)
p = Player(flash); p('nand_init')
hit = {}
p.u.hook_add(UC_HOOK_CODE, lambda u, a, n, d: hit.update(n=1), begin=syms['damaged'], end=syms['damaged'])
p.f = flash.copy(p={k: (v[0], b'\x55' * 8 if v[1] != b'\0' * 8 else v[1]) for k, v in flash.p.items()})
ok('a damaged table is an error, not a hang', p('nand_read', SECTORS - 5, 1, BUF) == -1 and hit)
ok('and it asks for another start', p('nand_closed') == 3)
for name, at, val, want in (('unknown boot program', COPY + 0x500, b'\1', 21), ('no boot program', COPY, bytes(4), 1), ('changes not yet written', 0x203790, b'\xb8', 40), ('the start after an installation', 0x203690, b'\xc8', 43),
                            ('impossible sizes', 0x203628, bytes(4), 32), ('strange pointer', 0x203710, bytes(4), 5)):
    p = Player(flash); p.u.mem_write(at, val)
    ok('nothing is read before it is known whose boot program it is', p('decoder', 3) == 0 and p('decoder', 2) == 0 and p('player_radio') == 0 and p('app_load', RADIO) == 0 and there(p, 'start'))
    ok('refused: ' + name, p('nand_system', 0, 1, BUF) == -1 and p('nand_init') == want and p('nand_read', 0, 1, BUF) == -1 and
       (image_ok(p, 5) if want >= 30 else p('nand_system', 0, 1, BUF) == -1))
print('%d of %d passed' % (tests, tests))
