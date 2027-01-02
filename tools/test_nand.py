#!/usr/bin/env python3
"""Runs the finished system's storage code in an emulator, with the player's boot program and a
simulated flash chip: test_nand.py os/a02os.elf brec.bin

The boot program is the player's own and not part of this project (tools/parts.py unpacks it).
Needs the unicorn module, mkfs.fat and mcopy."""
import hashlib, os, random, re, struct, subprocess, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import image
from emulator import watch
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0
from storage_sim import BUF, CHIP, CLOCK, COPY, FROM, IMG_AT, READS, Board, Flash, symbols

elf, brec = sys.argv[1], open(sys.argv[2], 'rb').read()[:0xb508]
SPP, PPB, SIZE, START = 16, 16, 512, 2048
PER = SPP * PPB                       # sectors in a block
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


def laid(files, ahead):
    """A list of files, and behind it they themselves. Each of the system's is on pages of its own, so that one can be unreadable alone. ahead: so many sectors lie before all this"""
    out = bytearray(image.DIR_END)
    for i, (name, body) in enumerate(files):
        if not name.startswith(b'OTHER'):
            out += bytes(-(len(out) + ahead * 512) % (SPP * 512))
        struct.pack_into('<11s5xII4xI', out, image.DIR + 32 * i, name, len(out) // 512, len(body), image.sum32(body))
        out += body
    return bytes(out)


def firmware():
    """A firmware image with the system's own files behind some others, and what the running system reads in one of them, as tools/image.py has it"""
    others = [(b'OTHER%03dBIN' % i, random.randbytes(512 * random.randint(1, 9))) for i in range(60)]
    files = [(name.encode(), image.pad(body)) for name, body in image.built(image.ADD)]
    boots = [f for f in files if f[0].decode() in (*image.SYSTEM, image.PICTURE)]
    ours = laid([f for f in files if f[0].decode() not in image.SYSTEM], 0)
    out, files = bytes(IMG_AT * 512) + laid([*others, *boots, (image.OURS.encode(), ours)], IMG_AT), others + files
    return out + random.randbytes(-len(out) % (PER * 512)), dict(files)


IMAGE, FILES = firmware()
IMG = len(IMAGE) // (PER * 512)  # blocks: these are small, so it takes many


class Disk(Flash):
    """Blocks are scattered; some have newer pages in a log."""
    def __init__(self):
        super().__init__(SPP, PPB)
        self.free = list(range(40, 1900))
        random.shuffle(self.free)
        self.zones, self.logs = [], 0
        # the firmware image: each block twice
        self.image, self.files, self.table = IMAGE, FILES, random.sample(range(2, 40), 2 * IMG)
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
p('load_begins')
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

ok('every chip is selected before it is asked, and the driver expects nothing where the system has its variables %s' % flash.wrong[:3], not flash.wrong)

turns = [[]]  # what is read between two turns of the sound: (KB, by a higher clock than the crystal's?)
p.u.ctl_remove_cache(syms['audio_pump'], syms['audio_pump'] + 64)
p.u.hook_add(UC_HOOK_CODE, lambda u, a, n, d: turns.append([]), begin=syms['audio_pump'], end=syms['audio_pump'])
def asks(u, _, a, n, v, __):
    way, *_, size = struct.unpack('<7I', p.r(0xc0070400, 28))
    if v & 1 and way == 0x98: turns[-1].append((size / 1024, bool(p.r32(CLOCK) & 0x300)))
watch(p.u, UC_HOOK_MEM_WRITE, asks, 0xc0070404, 0xc0070407)
def tried(p, what, at, hard, n=8):  # half a page that can only be read after so many more tries
    p.f = flash; p(what, at, n, BUF)  # so all tables for it are in memory
    p.f, p.before, turns[:] = flash.copy(tries=hard), None, [[]]
    want = (disk[at * 512:] if what == 'nand_read' else flash.image[(IMG_AT + at) * 512:])[:n * 512]
    return p(what, at, n, BUF) == 0 and p.u.mem_read(BUF, n * 512) == want and len(turns) == hard + 2 and not turns[-1]
ok('pages that need up to 7 more tries: the sound has its turn before each', all(tried(p, 'nand_read', 16 * at, hard) and tried(p, 'nand_system', 16 * at + 11, hard) for hard in range(8) for at in range(5 * hard, 5 * hard + 5)))
def longest():
    """without a turn, in milliseconds, at 96 and at 144 MHz. Measured on a player (docs/dev/storage.md): 16 KB take 5 ms by the crystal's clock, and by the other one 1.4 or 1.8,
    a tenth of one of that until the chip has the page. If it is too weak, the maker's driver asks for each KB by itself. A page of a player has twice as many as one here"""
    return tuple(max(sum((2 if kb == 1 else 1) * .1 + kb / 8 * ((quick if fast else 5) - .1) for kb, fast in reads) for reads in turns) for quick in (1.4, 1.8))
each = [tried(p, 'nand_read', 16 * hard, hard, 16) and longest() for hard in range(8)]
ok('..and never waits longer than %.1f ms at 96 MHz, and %.1f at 144' % max(each), all(each) and max(each)[1] < 10)
told = []  # all that goes to the chip's controller
watch(p.u, UC_HOOK_MEM_WRITE, lambda u, x, a, n, v, y: told.append((a, v)), 0xc0150000, 0xc01500ff)
def commands(p, before):  # for pages that need four more tries; before: what is called before each
    p.u.mem_write(0x203718, struct.pack('<I', before)); told.clear()
    assert p('nand_read', 160, 32, BUF) == 0 and p('nand_system', 11, 32, BUF) == 0
    return told[:]
p.f, ours = flash.copy(tries=4), p.r32(0x203718)
ok('..and the chip is told the same as without that', commands(p, 0x116345 - FROM + COPY) == commands(p, ours) and len(told) > 200)
p.f = flash.copy(tries=2); ok('files and image, everything at the third try', disk_ok(p, 200) and image_ok(p, 200))
p.f = flash; p('nand_read', 9000, 8, BUF)  # so all tables for it are in memory
p.f, turns[:] = flash.copy(tries=8), [[]]
ok('one that needs more than 7 is an error, but no longer wait', p('nand_read', 9000, 8, BUF) == -1 and len(turns) < 50 and longest()[1] < 10)
p.f = flash

# what is read when it is needed (load.c, app.c, player.c)
def section(name):
    f = os.path.join(tmp, name)
    subprocess.check_call(['arm-none-eabi-objcopy', '-O', 'binary', '-j', '.' + name, elf, f])
    return open(f, 'rb').read()

APPS = 'libapp', 'photos', 'videos', 'books', 'memos', 'clockapp', 'alarmsapp', 'toneapp', 'files', 'stepsapp', 'pulseapp', 'liquidapp', 'radioapp', 'fileask', 'filejob', 'card', 'recorder', 'usbapp', 'langapp', 'chargeapp', 'updateapp', 'nameapp', 'namejob', 'epub', 'recsetapp', 'aboutapp', 'shelf', 'ringapp', 'bigapp', 'bookshelf', 'clipapp'  # app.h
RADIO, WALL = APPS.index('radioapp'), syms['art_wall']
wall = flash.files[b'NOCWALL ART']
lists = syms['__lists_start'], syms['__lists_end'] - syms['__lists_start']
CODEC, MOST = syms['__codec_start'], syms['__codec_most']
def there(p, name): return p.u.mem_read(CODEC, len(section(name))) == section(name)
def again(p): return p.u.mem_read(CODEC + len(section('start')), len(section('again'))) == section('again')
ok('what only the start needs is there first, and what is AT_AGAIN once it is asked for, though nothing has taken that place',
   there(p, 'start') and not again(p) and p('player_start_code') == 1 and there(p, 'start') and again(p))
ok('..and the radio after it', p('player_radio') == 1 and there(p, 'radio'))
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
ok('the parts of Steps by turns', opened(p, APPS.index('stepsapp')) and all(part_loaded(p, 'stepsapp', i) for i in (0, 4, 0, 1, 4, 1, 0, 2, 4, 2, 3, 4, 3, 0, 3, 1, 3, 2, 1, 2, 0)))
ok('the parts of the radio by turns', opened(p, APPS.index('radioapp')) and all(part_loaded(p, 'radioapp', i) for i in (0, 1, 0, 2, 1, 2, 0)))
ok('the parts of Files by turns', opened(p, APPS.index('files')) and all(part_loaded(p, 'files', i) for i in (0, 1, 0, 1, 1)))
IN_EPUB = {'S': ('epub_shared', 'epub_pages'), '0': ('epub_part', 'epub_end'), '1': ('epub_pages', 'end'), '2': ('epub_shared', 'end'), '3': ('epub_part', 'epub_end')}
def epub_loaded(p, which):  # as epubapp.c does it: in its own place, or in that of the decoders behind the radio
    place, end = (syms['__codec_start'] + syms['__codec_most'] if x == 'end' else syms[x] for x in IN_EPUB[which])
    part = section('epub_shared' if which == 'S' else 'epub' + which)
    p.u.mem_write(BUF, b'NOCEPUB%sAPP\0' % which.encode()); p.u.mem_write(end, b'edge')
    return p('load', BUF, place, end - place) == len(image.pad(part)) and p.u.mem_read(place, len(part)) == part and p.u.mem_read(end, 4) == b'edge'
ok('the parts of EPUB by turns, and the radio stays', opened(p, APPS.index('epub')) and p('player_radio') == 1 and all(epub_loaded(p, i) for i in 'S0123S0123') and there(p, 'radio'))
RARE, USERS, THERE = syms['disk_ahead'] + 2 * 512, syms['rare_users'], syms['rare_there']  # as diskio.c has it
def seldom(p):  # what FatFs needs seldom: it is there as long as anybody needs it, and comes again when the next one does, from the image
    part = section('rare')
    def is_there(): return p.u.mem_read(RARE, len(part)) == part
    def gone(): p.u.mem_write(RARE, b'\x77' * len(part))
    kept = p.u.mem_read(USERS, 1), p.u.mem_read(THERE, 1)
    p.w(USERS, b'\0'); p.w(THERE, b'\0'); gone()
    good = p('rare_code') == 1 and is_there() and p('rare_code') == 1 and p('rare_over', 5) == 5 and is_there()
    gone(); good &= p('rare_code') == 1 and not is_there()  # it is not read twice while it is needed
    good &= p('rare_over', 0) == 0 and p('rare_over', 7) == 7 and p('rare_code') == 1 and is_there() and p('rare_over', 1) == 1
    at = flash.image.index(part)
    was, p.f = p.f, without({(b, at // 512 // SPP % PPB) for i, b in enumerate(flash.table) if i % IMG == at // 512 // PER})
    gone(); good &= p('rare_code') == 0 and p.u.mem_read(USERS, 1) == b'\0'
    p.f = was; good &= p('rare_code') == 1 and is_there()
    p('rare_over', 0)
    place = p.u.mem_read(syms['rare'], 32)
    p.u.mem_write(syms['rare'], bytes(32)); gone()  # the list of files could not be read when the system started
    good &= p('rare_code') == 1 and is_there()
    p('rare_over', 0); p.u.mem_write(syms['rare'], bytes(place))
    p.w(USERS, kept[0]); p.w(THERE, kept[1])
    return bool(good)
ok('what FatFs needs seldom is read when it is needed, and an error says so', seldom(p))
table = subprocess.check_output(['arm-none-eabi-objdump', '-t', elf], text=True)
def inside(app, function): return int(re.search(rf'^(\w+) .* \.{app}\t\w+ {function}$', table, re.M)[1], 16)  # several programs have a function of this name
def brought(p, app, function, name, place, *which):  # by the program itself. Some of it comes by way of strip (load.h)
    part = section(name)
    p.u.mem_write(syms[place], b'\x77' * len(part))
    return p.call(inside(app, function), *which) == 1 and p.u.mem_read(syms[place], len(part)) == part
def by_turns(p, app, order):  # W: the constants
    where = lambda i: (app + '_words',) * 2 if i == 'W' else (app + i, app + '_part')
    return opened(p, APPS.index(app)) and all(brought(p, app, 'part', *where(i), ord(i) - ord('0')) for i in order)
ok('the parts of the Library by turns, and its constants', by_turns(p, 'libapp', 'W102W1201W'))
ok('..and those of the one for large collections', by_turns(p, 'bigapp', 'W0102W123230W31W'))
def epub_brings(p, *order):  # what the first two parts share has to be there with them, whatever came before. On a computer all of them always are
    place, shared = ('epub_part', 'epub_pages', 'epub_shared', 'epub_part'), section('epub_shared')
    return all(brought(p, 'epub', 'part', f'epub{i}', place[i], i) and (i > 1 or p.u.mem_read(syms['epub_shared'], len(shared)) == shared) for i in order)
ok('the parts of EPUB in the order of its work, for two books: first it looks whether the text has a cover',
   opened(p, APPS.index('epub')) and epub_brings(p, 3, 0, 1, 2, 3, 0, 1, 2, 3))
def mp3_plays(p): return p('decoder', 1) and there(p, 'mp3')
def epub_begins(p): return mp3_plays(p) and p.call(inside('epub', 'begin')) is not None and epub_brings(p, 3, 0)  # there is no book: it only forgets what was
ok('EPUB begins after a song, and anew after another one: both bring their code again', opened(p, APPS.index('epub')) and epub_begins(p) and epub_begins(p) and mp3_plays(p))
def no_synth(p):
    at = flash.image.index(section('synth'))
    good = opened(p, APPS.index('pulseapp')) and mp3_plays(p)
    p.f = without({(b, at // 512 // SPP % PPB) for i, b in enumerate(flash.table) if i % IMG == at // 512 // PER})
    good = good and p.call(inside('pulseapp', 'open')) == 0
    p.f = flash
    return good and mp3_plays(p)
ok('the synthesizer of Pulse cannot be read: the next song brings its decoder again', no_synth(p))
ok('the constants of the Clock, and of Alarms', opened(p, APPS.index('clockapp')) and brought(p, 'clockapp', 'open', 'clockapp_words', 'app_words') and
   opened(p, APPS.index('alarmsapp')) and brought(p, 'alarmsapp', 'words', 'alarmsapp_words', 'app_words'))
def translated(p, at):  # does tr() take it for a text of the system or of the open program? Whatever else stays English, and only a real player would show that
    seen = []
    hook = p.u.hook_add(UC_HOOK_CODE, lambda *_: seen.append(1), begin=syms['lang_find'] & ~1, end=syms['lang_find'] & ~1)
    p('tr', at)
    p.u.hook_del(hook)
    return bool(seen)
words = {name: (int(at, 16), int(size, 16)) for name, size, at in re.findall(r' \.(\w+)_words +(\w+) +(\w+)', subprocess.check_output(['arm-none-eabi-objdump', '-h', elf], text=True))}
ok(f'constants that lie behind the variables of a program are known as its texts: {", ".join(words)}', set(words) >= {'libapp', 'bigapp', 'clockapp', 'alarmsapp'} and not translated(p, BUF) and
   all(opened(p, APPS.index(name)) and translated(p, at) and translated(p, at + size - 1) for name, (at, size) in words.items()))
def begins(p):  # what opens a book, as books.c loads it: into the buffer for drawing, where it was linked to
    books, part = p.u.mem_read(WALL, len(section('books'))), section('books_open')
    p.u.mem_write(BUF, b'NOCBOOK0APP\0')
    r = p('load', BUF, syms['strip'], 5120)
    return r == len(image.pad(part)) and p.u.mem_read(syms['strip'], len(part)) == part and p.u.mem_read(WALL, len(books)) == books == section('books')
ok('what opens a book, beside its program', opened(p, APPS.index('books')) and begins(p))
COVERS, COVER_ROOM = [re.search(r'cover(\w+)', path)[1] for name, path, _ in image.ADD if name.startswith('NOCCOVE')], syms['__cover_room']
def cover_loaded(p, i):  # as covers.c does it: what the parts hand to each other lies behind them, and stays
    p.u.mem_write(BUF, b'NOCCOVE%dAPP\0' % (i + 1))
    part = section('cover' + COVERS[i])
    p.u.mem_write(WALL + COVER_ROOM, b'edge')
    r = p('load', BUF, WALL, COVER_ROOM)
    return r == len(image.pad(part)) and p.u.mem_read(WALL, len(part)) == part and p.u.mem_read(WALL + COVER_ROOM, 4) == b'edge'
ok('the parts that make covers by turns, and the wallpaper comes back', all(cover_loaded(p, i) for k in range(len(COVERS)) for i in (0, k, 1)) and closed(p))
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
for name in ('memos', 'libapp', 'bigapp', 'files'):
    ok('under Now playing, and on show again: ' + name, under(p, name))
for i, part in ((3, 'flac'), (4, 'aac'), (1, 'mp3'), (5, 'aac'), (6, 'vorbis'), (7, 'wma'), (8, 'ape'), (9, 'mp2'), (10, 'film'), (11, 'radio'), (12, 'start'), (13, 'light'), (3, 'flac'), (2, 'mp2'), (3, 'flac'), (1, 'mp3')):
    r = p('decoder', i)
    ok('decoder %d: %s is in memory' % (i, part), r and there(p, part))
ok('the code of the start comes back for a trial', p('player_start_code') == 1 and there(p, 'start') and
   again(p) and p('decoder', 1))
# the variables that a part has behind it begin with 0 as all others do (load.h), whatever was in memory before
SECTIONS = {name: (int(at, 16), int(size, 16)) for name, size, at in re.findall(r'^ *\d+ \.(\S+) +(\w+) +(\w+)', subprocess.check_output(['arm-none-eabi-objdump', '-h', elf], text=True), re.M)}
BEHIND = [name for name, (at, size) in SECTIONS.items() if SECTIONS.get(name + '_vars', (0,))[0] == at + size]
def loads(name, place, room):
    p.u.mem_write(BUF, name.encode() + b'\0')
    return p('load', BUF, place, room)
BRINGS = {**{part: (MOST, lambda i=i: p('codec_lend') is not None and p('decoder', i)) for i, part in ((1, 'mp3'), (3, 'flac'), (4, 'aac'), (6, 'vorbis'), (7, 'wma'), (8, 'ape'), (9, 'mp2'), (10, 'film'))},
    'synth': (MOST, lambda: loads('NOCSYNTHCOD', CODEC, MOST)), 'bookcover': (MOST, lambda: loads('NOCBCOVRCOD', CODEC, MOST)),
    **{f'bookcover{i}': (syms['__bookcover_part_most'], lambda i=i: loads(f'NOCBCOV{i}COD', syms['bookcover_part'], syms['__bookcover_part_most'])) for i in range(2)},
    **{'cover' + name: (COVER_ROOM, lambda i=i: loads(f'NOCCOVE{i + 1}APP', WALL, COVER_ROOM)) for i, name in enumerate(COVERS)}}
def empty(p, name):
    (at, size), (first, n), (room, bring) = SECTIONS[name], SECTIONS[name + '_vars'], BRINGS[name]
    after = p.u.mem_read(at + room, 4)
    p.u.mem_write(at, b'\x77' * room + b'edge')
    good = bring() and p.u.mem_read(at, size) == section(name) and not any(p.u.mem_read(first, min(n, at + room - first))) and p.u.mem_read(at + room, 4) == b'edge'
    p.u.mem_write(at + room, bytes(after))
    return good
full = [name for name in BEHIND if name not in BRINGS or not empty(p, name)]
ok(f'the variables behind a part are empty when it has been brought: {", ".join(full or BEHIND)}', not full)
def light_leaves(p):  # while the player starts it still needs what lies behind the light
    late, start = syms['__start_late'], section('start') + section('again')
    return p('player_start_code') == 1 and p('decoder', 13) and there(p, 'light') and p.u.mem_read(late, CODEC + len(start) - late) == start[late - CODEC:]
ok('the light leaves the rest of the start as it is', light_leaves(p))
def pulse_plays(p, before):  # with what was there: the echo of the instrument would begin anywhere in memory
    good = opened(p, APPS.index('pulseapp'))
    before()
    good = good and p.call(inside('pulseapp', 'open')) == 1
    p('synth_start')
    for _ in range(8): p('synth_piece', BUF, 576)
    return good and any(p.u.mem_read(BUF, 576 * 4))
ok('Pulse plays right after the start, and after a song of each kind', pulse_plays(p, lambda: p('player_start_code')) and all(pulse_plays(p, lambda: p('decoder', i)) for i in (1, 2, 3, 4, 6, 7, 8, 10)))
def short_list(p):  # the pictures below the rows of a short list: what draws them is read over what the storages have read ahead, runs there, and comes again when a file was read
    part, ahead, pics, mark = section('figure'), syms['disk_ahead'], [], b'still there'
    names = [l.split() for l in subprocess.check_output(['arm-none-eabi-nm', elf], text=True).splitlines()]
    def number(name, value): p.w(min((int(n[0], 16) for n in names if n[-1] == name), key=lambda at: abs(at - syms['screen'])), struct.pack('<I', value))  # that of the shell
    good = not p('disk_initialize', 1) & 1; number('screen', 6); number('group', 2)  # Settings, Screen
    for row, read in (0, 1), (1, 0), (1, 0), (0, 1):
        if read and pics: good &= p('disk_read', 1, BUF, 5, 1) == 0 and p.u.mem_read(ahead, len(part)) != part
        p.w(ahead + 4000, mark)  # load() needs all of the room, for the list of the image
        number('sel', row); p('g_strip', 0, 128, 90, 20); p('style_backdrop', 0, 2); good &= p('figures') == 1; p('setting_picture', 100, 20)
        pics.append(p.u.mem_read(syms['strip'], 20 * 256))
        good &= p.u.mem_read(ahead, len(part)) == part and (p.u.mem_read(ahead + 4000, len(mark)) != mark) == read
    return good and pics[1] == pics[2] != pics[0] == pics[3] and pics[0] != ground(p, 0, 128, 20, 90)[:20 * 256]
ok('what draws the pictures in short lists is read when it is needed, and runs', short_list(p))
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
p.f = flash
ok('and no more than that for a system that only reads: no new start, and the next one finds everything', p('nand_closed') == 0 and p('nand_read', SECTORS - 5, 1, BUF) == 0 and
   p.u.mem_read(BUF, 512) == disk[-5 * 512:][:512])
for name, at, val, want in (('unknown boot program', COPY + 0x500, b'\1', 20), ('no boot program', COPY, bytes(4), 1), ('changes not yet written', 0x203790, b'\xb8', 40), ('the start after an installation', 0x203690, b'\xc8', 43),
                            ('impossible sizes', 0x203628, bytes(4), 32), ('tables at another place', 0x203684, bytes(4), 34), ('strange pointer', 0x203710, bytes(4), 5)):
    p = Player(flash); p.u.mem_write(at, val)
    ok('nothing is read before it is known whose boot program it is', p('decoder', 3) == 0 and p('decoder', 2) == 0 and p('player_radio') == 0 and p('app_load', RADIO) == 0 and there(p, 'start'))
    ok('refused: ' + name, p('nand_system', 0, 1, BUF) == -1 and p('nand_init') == want and p('nand_read', 0, 1, BUF) == -1 and
       (image_ok(p, 5) if want >= 30 and want != 34 else p('nand_system', 0, 1, BUF) == -1))
print('%d of %d passed' % (tests, tests))
