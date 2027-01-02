/* Host test of chain.h and place.h, with the real FatFs and diskio.c on a model of the own storage: recordings of any length into
 * file systems of any kind, more or less full and in pieces, while other files are made, changed and deleted. Afterwards the whole
 * table of the file system has to be in order, and every file has to hold what was written to it. In every second run the power
 * goes away after some page of the flash: then clusters may be lost, but no file may lead to a free cluster or into another one,
 * not even after the recording was deleted. At last recordings of twelve hours, during which no block may have to be copied. */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include "ff.h"
#include "diskio.h"
#include "sd.h"
#include "nand.h"
#include "library.h"
#include "chain.h"
#include "place.h"

#define CHECK(c, ...) do { if (!(c)) { printf("FAIL run %d, %s:%d: ", run, __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); exit(1); } } while (0)
static int run;
static uint32_t seed;
static uint32_t rnd(uint32_t n) { seed = seed * 1103515245 + 12345; return n ? (seed >> 8) % n : 0; }

/* ---- the storage: as in nand.c. Its pages are written as a whole or not at all */
#define PAGE 32u
#define BLOCK (512 * PAGE)
DWORD get_fattime(void) { return 0; }
uint32_t nand_sectors, sd_sectors, sd_id;
uint8_t sd_locked;
int stores = 3;
FATFS store_fs[STORES]; /* not the one in use: then nobody looks whether Files was cut short there */
int load_rare(void *to) { (void)to; return 1; }
uint32_t load(const char *name, void *to, uint32_t room) { (void)name; (void)to; (void)room; return 0; } /* no rings of light */
static uint8_t *flash, *lent;
static uint64_t size;
static uint32_t next_lba, held, begins; /* begins: its blocks do not begin with sector 0 */
static int shut, budget;       /* pages until the power goes away, or -1 */
static uint32_t dry_from = ~0u; /* what is written from there on is not kept, so that a recording may be very long */
static struct { uint32_t block, pages, wild, used; } logs[14];
static int nlog, copies, slow; /* slow: page writes since a recording last wrote a page of its own */

static void log_page(uint32_t page)
{
	int i = 0, oldest = 0, none = -1;
	for (; i < 14 && logs[i].block != page / 512 + 1; i++) {
		if (!logs[i].block)
			none = i;
		if (logs[i].used < logs[oldest].used)
			oldest = i;
	}
	if (i == 14) {
		if (none < 0)
			copies++, none = oldest;
		i = none, logs[i].block = page / 512 + 1, logs[i].pages = logs[i].wild = 0;
	}
	logs[i].used = (uint32_t)++nlog;
	if (!logs[i].wild && logs[i].pages == page % 512) {
		if (++logs[i].pages == 512)
			logs[i].block = 0;
	} else {
		logs[i].wild = 1;
		if ((logs[i].pages += 2) > 502)
			logs[i].block = 0, copies++;
	}
}

static int store(uint32_t lba, uint32_t n, const uint8_t *p)
{
	while (n) {
		uint32_t part = PAGE - (lba + begins) % PAGE;
		part = part < n ? part : n;
		if (shut || !budget)
			return shut = 1, -1;
		budget -= budget > 0;
		if (lba < dry_from)
			memcpy(flash + lba * 512ull, p, part * 512);
		log_page((lba + begins) / PAGE);
		slow++;
		lba += part, p += part * 512, n -= part;
	}
	return 0;
}
int nand_writable(void) { return !shut; }
int nand_closed(void) { return shut; }
int nand_flush(void) { uint32_t n = held; held = 0; return n ? store(next_lba - n, n, lent + (next_lba + begins - n) % PAGE * 512) : 0; }
int nand_lend(void *page) { int r = nand_flush(); lent = page; next_lba = 0; return r; }
uint32_t nand_room(void) { return held ? (PAGE - (next_lba + begins) % PAGE) * 512 : next_lba && (next_lba + begins) % BLOCK == BLOCK - PAGE ? PAGE * 512 : 0; }
uint32_t nand_block(uint32_t lba) { return (lba + begins + BLOCK - 1) / BLOCK * BLOCK - begins; }
int nand_write(uint32_t lba, uint32_t count, const void *buf)
{
	const uint8_t *p = buf;
	CHECK(count && lba < nand_sectors && count <= nand_sectors - lba, "write beyond the end");
	if (!lent || (lba != next_lba && count <= 2))
		return (held && lba < next_lba && lba + count > next_lba - held && nand_flush()) || store(lba, count, p) ? -1 : 0;
	if (lba != next_lba && nand_flush())
		return -1;
	while (count) {
		uint32_t at = (lba + begins) % PAGE, n = PAGE - at < count ? PAGE - at : count;
		if (p != lent + at * 512) {
			CHECK(p + n * 512 <= lent + at * 512 || p >= lent + (at + n) * 512, "a piece onto itself");
			memcpy(lent + at * 512, p, n * 512);
		}
		held += n;
		next_lba = lba += n;
		if (at + n == PAGE && nand_flush())
			return -1;
		p += n * 512, count -= n;
	}
	return 0;
}
int nand_read(uint32_t lba, uint32_t n, void *buf)
{
	CHECK(lba < nand_sectors && n <= nand_sectors - lba, "read beyond the end");
	memcpy(buf, flash + lba * 512ull, n * 512);
	for (uint32_t s = next_lba - held; s != next_lba; s++) /* what waits is newer */
		if (s - lba < n)
			memcpy((uint8_t *)buf + (s - lba) * 512, lent + (s + begins) % PAGE * 512, 512);
	return 0;
}
int sd_init(void) { return 1; }
int sd_here(void) { return 0; }
int sd_read(uint32_t lba, uint32_t n, void *b) { (void)lba, (void)n, (void)b; return 1; }
int sd_write(uint32_t lba, uint32_t n, const void *b) { (void)lba, (void)n, (void)b; return 1; }
uint32_t clock_ms(void) { static uint32_t t; return t += 3; }
void player_fill(void) { }
void wait_sign(void) { }
void player_turn(void) { player_fill(); }
void (*fill_also)(void);
void wdt_feed(void) { }
volatile uint32_t key_inject; /* for f_claim(), which has a test of its own (sim/claim.c) */
int keys_lock;
uint8_t keys_again;
int keys_poll(void) { return 0; }
int ladder_key(void) { return 0; }
volatile uint32_t *sim_reg(uint32_t a) { static uint32_t r; (void)a; return &r; }
int store_of(const char *path) { return path[0] == '1' && path[1] == ':' ? OWN : CARD; }

/* ---- an empty file system */
static uint32_t ss, cs, reserved, fats, fsize, clusters, data; /* bytes, then sectors of so many; clusters: + 2 */
static void le(uint8_t *p, uint32_t v, int n) { while (n--) *p++ = (uint8_t)v, v >>= 8; }
static uint32_t rd32(const uint8_t *p) { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }
static uint8_t *sector(uint32_t s) { return flash + (uint64_t)s * ss; }
static uint32_t entry(int copy, uint32_t c) { return rd32(sector(reserved + (uint32_t)copy * fsize) + c * 4) & 0x0fffffff; }

static void format(uint32_t n)
{
	fsize = ((n + 2) * 4 + ss - 1) / ss;
	data = reserved + fats * fsize;
	clusters = n + 2;
	uint32_t all = data + n * cs;
	size = (uint64_t)all * ss;
	nand_sectors = (uint32_t)(size / 512);
	flash = mmap(0, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
	CHECK(flash != MAP_FAILED, "no memory");
	uint8_t *b = flash;
	memcpy(b, "\xeb\x58\x90TEST    ", 11);
	le(b + 11, ss, 2), b[13] = (uint8_t)cs, le(b + 14, reserved, 2), b[16] = (uint8_t)fats, b[21] = 0xf8;
	le(b + 32, all, 4), le(b + 36, fsize, 4), le(b + 44, 2, 4), le(b + 48, 1, 2);
	b[66] = 0x29, memcpy(b + 71, "NO NAME    FAT32   ", 19), le(b + 510, 0xaa55, 2);
	b += ss;
	le(b, 0x41615252, 4), le(b + 484, 0x61417272, 4), le(b + 488, n - 1, 4), le(b + 492, 2, 4), le(b + 508, 0xaa550000, 4);
	for (uint32_t t = 0; t < fats; t++) {
		b = sector(reserved + t * fsize);
		le(b, 0x0ffffff8, 4), le(b + 4, 0x0fffffff, 4), le(b + 8, 0x0fffffff, 4);
	}
}

/* ---- is everything in order? */
static uint8_t *owner; /* of each cluster */
static struct { char name[13]; uint32_t first, size; } found[99];
static int nfound;

static uint32_t follow(uint32_t c, int who) /* 0 = the chain is broken */
{
	uint32_t n = 0;
	for (; c < 0x0ffffff8; c = entry(0, c)) {
		CHECK(c >= 2 && c < clusters, "%s leads to cluster %u of %u", who ? found[who - 1].name : "a folder", c, clusters);
		CHECK(entry(0, c), "%s leads to a free cluster, %u", who ? found[who - 1].name : "a folder", c);
		CHECK(!owner[c], "cluster %u of %s belongs to %s", c, who ? found[who - 1].name : "a folder", owner[c] > 1 ? found[owner[c] - 2].name : "a folder");
		owner[c] = (uint8_t)(who + 1);
		n++;
	}
	return n;
}

static void folder(uint32_t c, int cut)
{
	uint32_t from = c, n = follow(c, 0);
	for (uint32_t k = 0; k < n; k++, from = entry(0, from))
		for (uint32_t i = 0; i < cs * ss; i += 32) {
			const uint8_t *e = sector(data + (from - 2) * cs) + i;
			uint32_t first = (uint32_t)(e[20] | e[21] << 8) << 16 | e[26] | (uint32_t)e[27] << 8;
			if (!e[0])
				return;
			if (e[0] == 0xe5 || e[0] == '.' || (e[11] & 0x3f) == 0x0f || e[11] & 8)
				continue;
			if (e[11] & 0x10) {
				folder(first, cut);
				continue;
			}
			CHECK(nfound < 99, "too many files");
			memcpy(found[nfound].name, e, 11);
			found[nfound].first = first, found[nfound].size = rd32(e + 28);
			nfound++;
			uint32_t have = first ? follow(first, nfound) : 0, need = (uint32_t)((found[nfound - 1].size + (uint64_t)cs * ss - 1) / (cs * ss));
			CHECK(cut ? have >= need : have == need, "%s: %u bytes in %u clusters", found[nfound - 1].name, found[nfound - 1].size, have);
		}
}

static int exact, unsure; /* how often the storage said how much is free, and that it does not know */
static uint32_t late;     /* as many bytes can have been recorded since the last f_sync() */
static uint32_t look(int cut) /* the number of clusters that belong to nobody */
{
	uint32_t lost = 0, spare = 0;
	owner = calloc(clusters, 1);
	nfound = 0;
	folder(2, cut);
	for (uint32_t c = 2; c < clusters; c++) {
		lost += entry(0, c) && !owner[c] && entry(0, c) != 0x0ffffff7;
		spare += !entry(0, c);
	}
	free(owner);
	uint32_t said = rd32(sector(1) + 488);
	if (cut) { /* more is linked than any count on the storage knows: then it must not name one. What FatFs links by itself is counted at the next f_sync() */
		CHECK(said == 0xffffffff || said <= spare + late / (cs * ss) + 2, "after a cut %u clusters are said to be free, but %u are", said, spare);
		return lost;
	}
	CHECK(!lost, "%u clusters belong to nobody", lost);
	CHECK(fats < 2 || !memcmp(sector(reserved), sector(reserved + fsize), fsize * ss), "the two tables differ");
	*(said == spare ? &exact : &unsure) += 1;
	CHECK(said == spare || said == 0xffffffff, "%u clusters are said to be free, but %u are", said, spare);
	return 0;
}

/* ---- the other files. Each holds a pattern of its own */
#define FILES 12
#define LATER 30 /* made after a cut */
static struct { int there; uint32_t size; } other[FILES + LATER];
static FATFS fs;
static uint8_t buf[70000];
static uint8_t sample(uint32_t who, uint32_t at) { return (uint8_t)((at >> 9) * 7 + at + who * 31); }
static const char *name_of(int i) { static char s[20]; sprintf(s, "1:/F%d.BIN", i); return s; }

static FRESULT write_other(int i, uint32_t from, uint32_t n)
{
	FIL f;
	UINT bw;
	FRESULT r = f_open(&f, name_of(i), FA_WRITE | FA_OPEN_ALWAYS);
	if (r)
		return r;
	if (!(r = f_lseek(&f, from)))
		while (n && !r) {
			uint32_t part = n < 5000 ? n : 5000;
			for (uint32_t k = 0; k < part; k++)
				buf[k] = sample((uint32_t)i, from + k);
			r = f_write(&f, buf, part, &bw);
			if (!r && bw < part)
				r = FR_DENIED;
			from += bw, n -= part;
		}
	FRESULT e = f_close(&f);
	if (!r && !e)
		other[i].there = 1, other[i].size = from > other[i].size ? from : other[i].size;
	return r ? r : e;
}

static void read_other(int i, uint32_t n)
{
	FIL f;
	UINT br;
	int bad = f_open(&f, name_of(i), FA_READ) || f_read(&f, buf, n, &br) || br < n;
	if (shut)
		return;
	CHECK(!bad, "F%d cannot be read", i);
	for (uint32_t k = 0; k < n; k++)
		CHECK(buf[k] == sample((uint32_t)i, k), "F%d is wrong at %u", i, k);
	f_close(&f);
}

static void something(void) /* that goes on beside a recording */
{
	int i = (int)rnd(FILES);
	if (other[i].there && !shut && rnd(2)) {
		uint32_t n = 1 + rnd(other[i].size < sizeof(buf) ? other[i].size : sizeof(buf));
		read_other(i, rnd(2) || n < 1024 ? n : n / 1024 * 1024);
	} else if (!other[i].there)
		write_other(i, 0, 1 + rnd(9000));
	else if (rnd(4) == 0) {
		if (!f_unlink(name_of(i)))
			other[i].there = 0, other[i].size = 0;
	} else if (rnd(2))
		write_other(i, 0, other[i].size); /* in place */
	else
		write_other(i, other[i].size, 1 + rnd(9000));
}

static void read_all(const char *name, uint32_t who, uint32_t n)
{
	FIL f;
	UINT br;
	CHECK(!f_open(&f, name, FA_READ), "%s cannot be opened", name);
	for (uint32_t at = 0; at < n; at += br) {
		CHECK(!f_read(&f, buf, 65536, &br) && br, "%s cannot be read at %u", name, at);
		for (uint32_t k = 0; k < br && at + k < n; k++)
			CHECK(buf[k] == sample(who, at + k), "%s is wrong at %u of %u", name, at + k, n);
	}
	f_close(&f);
}

/* ---- a recording: as tapes.c and recorder.c do it */
#define HEAD 16384
static int cut_late; /* the power goes away while it ends */
static int during;   /* copies, before it ended */
static uint32_t lent_page[4096];
static uint32_t record(const char *path, uint32_t bytes, uint32_t pieces, uint32_t *safe) /* pieces: 0 = of any length, and other files change */
{
	static uint32_t table[PLACE_BUF / 4];
	FIL f;
	UINT bw;
	uint32_t at = 0, due = 0, most = 0, lists = 0;
	int busy = !pieces;
	late = 5 * 16384;
	*safe = 0;
	f_mkdir("1:/REC");
	if (run % 4 != 2) /* else that could not be read, and nobody knows how much is free: a number below 32 MB is not believed */
		place_room("1:/REC");
	DWORD begin = place_find("1:/REC", table);
	if (f_open(&f, path, FA_CREATE_NEW | FA_WRITE))
		return 0;
	CHECK(!begin || !nand_room(), "something waits");
	chain_begin(&f, lent_page, begin);
	while (at < bytes) {
		uint32_t n = at < HEAD ? 4096 : pieces ? pieces : 1024 * (1 + rnd(16)), room = nand_room();
		n = room && room < n && pieces != 3072 ? room : n; /* 16 of these end with a page */
		if (at + n >= bytes && rnd(2)) /* only the last piece may end within a sector */
			n -= 512;
		for (uint32_t k = 0; k < n; k += dry_from == ~0u ? 1 : 512)
			buf[k] = sample(99, at + k);
		slow = 0;
		if (chain_write(&f, buf, n, &bw) || bw < n) {
			at += bw;
			break;
		}
		at += n;
		CHECK(at - *safe < due + 5 * 16384, "not made safe since %u, now at %u", *safe, at);
		if (at - *safe >= due && !nand_room()) {
			if (f_sync(&f))
				break;
			*safe = at;
			due = at / 14 + (busy ? rnd(300000) : 524288);
			late = due + 5 * 16384;
		}
		most = slow > (int)most ? (uint32_t)slow : most;
		if (busy && !rnd(40))
			something();
		if (!busy && at > 100000 && at >> 29 >= lists) /* once in an hour and a half */
			write_other((int)(lists++ % 3), 0, 3000);
	}
	during = copies;
	if (busy)
		look(1); /* this is what a cut would leave */
	if (cut_late)
		budget = (int)rnd(14);
	at = (uint32_t)f_tell(&f);
	chain_end(&f);
	uint32_t patch = 0;
	for (uint32_t k = 0; k < 4; k++)
		((uint8_t *)&patch)[k] = sample(99, 4 + k);
	int bad = f_lseek(&f, 4) || f_write(&f, &patch, 4, &bw);
	bad |= f_close(&f) != FR_OK;
	bad |= nand_lend(0);
	CHECK(most <= 30 || cs * ss <= 1024, "%u pages at once", most); /* clusters that small go past the lent memory: slower, but right */
	if (!bad)
		*safe = at;
	return at;
}

static void mount(void)
{
	nand_lend(0);
	disk_forget(OWN);
	CHECK(!f_mount(&fs, "1:", 1), "cannot be mounted");
}

static void any_run(void)
{
	uint32_t safe, cluster;
	seed = (uint32_t)run * 7919 + 1;
	shut = held = next_lba = 0, lent = 0, budget = -1, dry_from = ~0u;
	memset(other, 0, sizeof(other));
	memset(logs, 0, sizeof(logs));
	begins = rnd(3) ? 2 * rnd(BLOCK / 2) : 0;
	ss = 512u << rnd(2);
	cluster = 512u << rnd(8);
	cluster = cluster < ss ? ss : cluster;
	cs = cluster / ss;
	reserved = 2 + rnd(rnd(2) ? 60 : 3000);
	fats = rnd(6) ? 2 : 1;
	format(65600 + rnd(20000));
	mount();
	/* it is not empty: files, the places of deleted ones, and clusters that are said to be bad */
	for (int i = 0; i < FILES; i++)
		if (rnd(2))
			CHECK(!write_other(i, 0, 1 + rnd(200000)), "no other file");
	for (int i = 0; i < FILES; i += 1 + (int)rnd(4))
		if (other[i].there && !f_unlink(name_of(i)))
			other[i].there = 0, other[i].size = 0;
	mount();
	uint32_t most = cluster * 30000u < 50000000 ? cluster * 30000u : 50000000, bytes = 16384 + rnd(rnd(3) ? most : 300000);
	uint32_t taken = 0, holes = rnd(3) ? rnd(30) : 0, full = rnd(6); /* 1: its end is taken, 2: all but its end, which is about as long */
	if (full == 2 && rnd(3))
		bytes = (17 << 20) + rnd(20000000);
	for (uint32_t k = 0; k <= holes; k++) {
		uint32_t c = 2000 + rnd(clusters - 2000), n = 1 + rnd(5);
		if (k == holes)
			c = full == 1 ? 6000 + rnd(20000) : 1500, n = full == 1 ? clusters : full == 2 ? clusters - c - bytes / cluster - rnd(700) + 100 : 0;
		for (; n-- && c < clusters; c++)
			if (!entry(0, c)) {
				for (uint32_t t = 0; t < fats; t++)
					le(sector(reserved + t * fsize) + c * 4, 0x0ffffff7, 4);
				taken++;
			}
	}
	le(sector(1) + 488, rd32(sector(1) + 488) - taken, 4);
	mount();
	int cut = run % 2;
	cut_late = cut && !rnd(3);
	if (cut && !cut_late)
		budget = (int)(rnd(2) ? rnd(60) : rnd(bytes / 16384 * 2 + 60));
	uint32_t got = record("1:/REC/TAKE.WAV", bytes, 0, &safe);
	if (cut) {
		int over = shut;
		shut = 0, budget = -1, held = 0;
		uint32_t lost = look(1);
		CHECK(lost <= 4200, "%u clusters lost", lost);
		mount();
		int there = 0;
		for (int i = 0; i < nfound; i++)
			if (!memcmp(found[i].name, "TAKE", 4)) {
				there = 1;
				CHECK(found[i].size >= safe, "%u bytes of %u that were safe", found[i].size, safe);
				read_all("1:/REC/TAKE.WAV", 99, over ? found[i].size - found[i].size % 16384 : found[i].size);
			}
		CHECK(there || !safe, "it is gone");
		if (there)
			CHECK(!f_unlink("1:/REC/TAKE.WAV"), "it cannot be deleted");
		mount();
		CHECK(look(1) <= lost + 4200, "clusters lost by deleting");
		for (int k = 0; k < LATER; k++) /* and nobody gets what belongs to another */
			if (write_other(FILES + k, 0, 1 + rnd(60000)))
				break;
		look(1);
		return;
	}
	CHECK(safe == got && (got >= bytes || full == 1 || full == 2), "%u of %u bytes", safe, bytes);
	mount();
	look(0);
	if (got)
		read_all("1:/REC/TAKE.WAV", 99, got);
	for (int i = 0; i < FILES; i++)
		if (other[i].there)
			read_all(name_of(i), (uint32_t)i, other[i].size);
	if (got && !f_unlink("1:/REC/TAKE.WAV"))
		look(0);
}

/* A player as it is sold: 64 GB, or a smaller one. Nothing else has changed there since it was put in order. */
static void long_run(uint32_t gb, uint32_t mb, uint32_t pieces, uint32_t shift) /* shift: where the clusters lie within the pages, in KB */
{
	uint32_t safe;
	shut = held = next_lba = 0, lent = 0, budget = -1, nlog = cut_late = 0;
	memset(logs, 0, sizeof(logs));
	memset(other, 0, sizeof(other));
	begins = 0, ss = 1024, cs = 32, fats = 2;
	fsize = gb * 128 + 1;
	reserved = 32 + (shift - 2 * fsize) % 16;
	format(gb * 32768);
	CHECK(data % 16 == shift, "clusters are at %u", data % 16);
	mount();
	dry_from = data * 2 + 4096 * 2;
	copies = 0;
	uint32_t bytes = mb << 20, got = record("1:/REC/TAKE.WAV", bytes, pieces, &safe);
	dry_from = ~0u;
	uint32_t c = 0;
	for (int i = 0; i < 3; i++)
		if (other[i].there)
			read_other(i, 3000);
	CHECK(got >= bytes && safe == got, "%u of %u bytes", got, bytes);
	mount();
	look(0);
	for (int i = 0; i < nfound; i++)
		if (!memcmp(found[i].name, "TAKE", 4))
			for (c = found[i].first; entry(0, c) == c + 1; c++)
				;
	CHECK(entry(0, c) >= 0x0ffffff8, "not in one piece: %u leads to %u", c, entry(0, c));
	if (!shift)
		printf("%u GB, a recording of %u MB in pieces of %u: %d copies, %d pages beside it\n", gb, mb, pieces, during, nlog - (int)(bytes / PAGE / 512));
	CHECK(!during, "%u GB, %u MB, pieces of %u, clusters at %u KB: %d blocks had to be copied", gb, mb, pieces, shift, during);
}

int main(int argc, char **argv)
{
	int from = argc > 1 ? atoi(argv[1]) : 0, to = argc > 2 ? atoi(argv[2]) : from + (argc > 1 ? 1 : 200);
	for (run = from; run < to; run++) {
		any_run();
		munmap(flash, size);
	}
	if (argc < 2) {
		static const uint8_t some[] = { 0, 1, 2, 5, 8, 15 }; /* KB from the beginning of a page to that of a cluster; ALL=1: 0 to 15 */
		for (uint32_t k = 0; k < (getenv("ALL") ? 32 : 2 * sizeof(some)); k++) {
			uint32_t at = getenv("ALL") ? k / 2 : some[k / 2];
			long_run(at ? 8 : 60, at ? 1000 : 4095, k % 2 ? 3072 : 4096, at); /* the radio's pieces, the recorder's */
			munmap(flash, size);
		}
	}
	printf("%d times the storage knew how much is free, %d times it did not\n", exact, unsure);
	CHECK(argc > 1 || exact > unsure, "it does not know that often enough");
	printf("chain_test: ok\n");
	return 0;
}
