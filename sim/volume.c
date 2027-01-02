/* Our FatFs (os/src/fs.c) at work on a real volume, and a model of what has to be there: volume_test.py makes the volumes, and reads them again
 * by itself afterwards.
 *   volume IMAGE FIRST SEED STEPS [NAME=VALUE]...     FIRST: the sector of the image where the volume begins
 * Files and folders are made, changed, moved, listed, looked for and deleted in any order. Wherever FatFs lets a song read on (turn() in fs.c), two
 * open files are read here and there, and each byte has to be the right one. At the end a line for each file says what is in it.
 *   many=N    one folder gets so many files at first
 *   long=N    the files are so many times as long: the volume fills up. After every 100 steps more is made than deleted for the next 100, or less
 *   songs=0   nobody reads meanwhile
 *   up=N      what is new lies behind N percent of the volume, as on a card with so much on it
 *   bad=N     afterwards so many bytes of its tables and folders are changed, a few at a time: then everything only has to come to an end */
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "../os/src/fs.c"
#include "limit.h"

const char *__ubsan_default_options(void) { return "halt_on_error=1:print_stacktrace=1"; }
static uint32_t seed, steps, step;
static uint32_t rnd(uint32_t n) { seed ^= seed << 13; seed ^= seed >> 17; seed ^= seed << 5; return n ? (uint32_t)((uint64_t)seed * n >> 32) : 0; }
#define CHECK(c, ...) do { if (!(c)) { printf("FAIL step %u, line %d: ", step, __LINE__); printf(__VA_ARGS__); printf("\n"); fflush(stdout); exit(1); } } while (0)

/* ---------- the drive ---------- */

static int image, asleep; /* asleep: whoever reads now is the song */
static uint64_t first, reads, turns_n;
static uint32_t seldom = 3, longer_by = 1; /* the song reads on in one of so many turns */
static uint32_t highest;
DWORD get_fattime(void) { return (2027u - 1980) << 25 | 1u << 21 | 2u << 16; }
DSTATUS disk_status(BYTE d) { return d ? STA_NOINIT : 0; }
DSTATUS disk_initialize(BYTE d) { return d ? STA_NOINIT : 0; }
int rare_code(void) { return 1; }
int rare_over(int result) { return result; }
DRESULT disk_ioctl(BYTE d, BYTE cmd, void *b) { if (cmd == GET_SECTOR_SIZE) *(WORD *)b = 512; return d ? RES_NOTRDY : RES_OK; }
static void in_it(LBA_t at, UINT n) { if (at + n > highest) highest = at + n; CHECK(n && at + (uint64_t)n < 1ull << 32, "sector %u, %u of them", at, n); }
DRESULT disk_read(BYTE d, BYTE *b, LBA_t at, UINT n)
{
	(void)d;
	in_it(at, n);
	reads++;
	return pread(image, b, n * 512ul, (off_t)(first + at) * 512) == (ssize_t)(n * 512ul) ? RES_OK : RES_ERROR;
}
static uint32_t table[4096], tables; /* where it writes one sector at a time: folders, and what says where files are */
DRESULT disk_write(BYTE d, const BYTE *b, LBA_t at, UINT n)
{
	(void)d;
	in_it(at, n);
	if (n == 1 && !asleep) table[tables++ % 4096] = at;
	return pwrite(image, b, n * 512ul, (off_t)(first + at) * 512) == (ssize_t)(n * 512ul) ? RES_OK : RES_ERROR;
}

/* ---------- what is in a file: that is known for every place in it ---------- */

static uint32_t four(uint32_t id, uint32_t at) { uint32_t h = (id * 2654435769u ^ at >> 2) * 2246822519u; return h ^ h >> 15; }
static uint8_t piece[70000];
static void same(FIL *f, uint32_t id, uint32_t at, uint32_t n)
{
	UINT got;
	CHECK(f_read(f, piece, n, &got) == FR_OK, "file %u cannot be read at %u", id, at);
	CHECK(got == n, "file %u ends at %u instead of %u", id, at + got, at + n);
	for (uint32_t i = 0; i < n; i++) CHECK(piece[i] == (uint8_t)(four(id, at + i) >> ((at + i) & 3) * 8), "file %u is not the same at %u", id, at + i);
}

/* ---------- the song that reads on ---------- */

#define SONG 300000u /* bytes */
static struct { FIL f; uint32_t id; int there; } song[2];
void (*fill_also)(void);
void wait_sign(void) { }
volatile uint32_t key_inject; /* this and what follows is for f_claim(), which has a test of its own (claim.c) */
int can_write(int d) { return !d; }
int keys_lock;
uint8_t keys_again;
int keys_poll(void) { return 0; }
int ladder_key(void) { return 0; }
volatile uint32_t *sim_reg(uint32_t a) { static uint32_t r; (void)a; return &r; }
uint32_t clock_ms(void) { return 0; }
void wdt_feed(void) { }
void player_turn(void) { player_fill(); }
void player_fill(void)
{
	static uint8_t keep[sizeof piece];
	int i = (int)rnd(2);
	if (asleep || !song[i].there) return;
	turns_n++;
	if (rnd(seldom)) return;
	asleep = 1;
	memcpy(keep, piece, sizeof piece);
	uint32_t at = rnd(SONG), n = 1 + rnd(rnd(2) ? 600 : 9000);
	n = n < SONG - at ? n : SONG - at;
	if (rnd(4)) CHECK(f_lseek(&song[i].f, at) == FR_OK, "the song cannot go to %u", at);
	else at = (uint32_t)f_tell(&song[i].f), n = n < SONG - at ? n : SONG - at;
	same(&song[i].f, song[i].id, at, n);
	memcpy(piece, keep, sizeof piece);
	asleep = 0;
}

/* ---------- the model ---------- */

#define MOST 40000
static struct node { char *name; int up; uint32_t id, size; uint8_t folder, there; } node[MOST]; /* 0 is the root */
static int nodes = 1;
static uint32_t ids;
static char path[2000], other[2000];
static const char *path_of(int i, char *to) /* with the letters as they are, or another way */
{
	char *p = to + 1999;
	*p = 0;
	if (!i) return strcpy(to, "/");
	for (; i; i = node[i].up) {
		size_t n = strlen(node[i].name);
		p -= n;
		memcpy(p, node[i].name, n);
		*--p = '/';
	}
	return memmove(to, p, strlen(p) + 1);
}
static void in_other_letters(char *s) { for (; *s; s++) if (rnd(2) && ((*s >= 'a' && *s <= 'z') || (*s >= 'A' && *s <= 'Z'))) *s ^= 32; }
static int one_of(int folder) /* any that is there; 0 = none was found, or the root */
{
	for (int tries = 0; tries < 60; tries++) {
		int i = (int)rnd((uint32_t)nodes);
		if (node[i].there && node[i].folder == folder) return i;
	}
	return 0;
}
static int same_text(const char *a, const char *b)
{
	const TCHAR *x = a, *y = b;
	while (*x && *y) if (ff_wtoupper(tchar2uni(&x)) != ff_wtoupper(tchar2uni(&y))) return 0;
	return !*x && !*y;
}
static int in_folder(int up, const char *name)
{
	for (int i = 1; i < nodes; i++) if (node[i].there && node[i].up == up && same_text(node[i].name, name)) return i;
	return 0;
}
static const char *a_name(void)
{
	static const char *const parts[] = { "a", "B", "song", "Song", "01 - ", "  ", ".", "-", "é", "Ж", "音楽", "ß", "\xf0\x9f\x8e\xb5", "The ", "mp3", "~1", "LONGER", "x y" };
	static char s[1200];
	do {
		int n = 1 + (int)rnd(5);
		*s = 0;
		if (rnd(40) == 0) for (int k = 0; k < 10 + (int)rnd(110); k++) strcat(s, "ab"); /* up to 240 letters */
		while (n--) strcat(s, parts[rnd(sizeof parts / sizeof *parts)]);
		if (rnd(3)) sprintf(s + strlen(s), "%u.%s", rnd(3000), rnd(2) ? "mp3" : "JPG");
		for (size_t k = strlen(s); k && (s[k - 1] == ' ' || s[k - 1] == '.'); k--) s[k - 1] = 0;
		while (*s == ' ') memmove(s, s + 1, strlen(s));
	} while (!*s);
	return s;
}
static int add(int up, const char *name, int folder)
{
	int i = 1;
	while (i < nodes && node[i].there) i++;
	if (i == nodes && nodes++ >= MOST - 1) return 0;
	free(node[i].name);
	node[i] = (struct node){ strdup(name), up, ids += 1, 0, (uint8_t)folder, 1 };
	return i;
}

/* ---------- what is done ---------- */

static FATFS fs;
static uint32_t free_by_hand(void) /* read bit by bit, past FatFs */
{
	uint8_t b[512];
	uint32_t n = 0;
	int bits = fs.fs_type == FS_EXFAT ? 1 : fs.fs_type == FS_FAT32 ? 32 : 16;
	f_unload(&fs);
	for (uint32_t c = bits == 1 ? 0 : 2, all = fs.n_fatent - (bits == 1 ? 2 : 0), was = ~0u; c < all; c++) {
		uint32_t at = c / (4096u / (uint32_t)bits), in = c % (4096u / (uint32_t)bits);
		if (at != was) disk_read(0, b, (bits == 1 ? fs.bitbase : fs.fatbase) + (was = at), 1);
		n += bits == 1 ? !(b[in / 8] >> in % 8 & 1) : bits == 16 ? !(b[in * 2] | b[in * 2 + 1]) : !(ld_32(b + in * 4) & 0x0fffffff);
	}
	return n;
}
static int full; /* there was no room any more: so often */
static int no_room(uint32_t need) { uint32_t n = free_by_hand(); full++; return n < need; }
static void write_on(FIL *f, int i, uint32_t more)
{
	while (more) {
		uint32_t n = 1 + rnd(more < 100000 && rnd(3) ? 3000 : sizeof piece - 1);
		UINT done;
		n = n < more ? n : more;
		for (uint32_t k = 0, at = node[i].size; k < n; k++, at++) piece[k] = (uint8_t)(four(node[i].id, at) >> (at & 3) * 8);
		CHECK(f_write(f, piece, n, &done) == FR_OK, "file %u cannot be written", node[i].id);
		node[i].size += done;
		if (done < n) { CHECK(no_room(1), "it is not full"); return; }
		more -= n;
	}
}
static uint32_t a_size(void) { return (rnd(4) ? rnd(9000) : rnd(8) ? rnd(200000) : rnd(1500000)) * longer_by; }
static void make(int up, const char *name, uint32_t size)
{
	FIL f;
	if (strlen(path_of(up, path)) + strlen(name) > 1200) return;
	if (up) strcat(path, "/");
	strcat(path, name);
	int was = in_folder(up, name);
	FRESULT r = f_open(&f, path, FA_WRITE | FA_CREATE_NEW);
	CHECK(r == (was ? FR_EXIST : FR_OK) || (r == FR_DENIED && no_room(4)), "%s: made with %d", path, r);
	if (r != FR_OK) return;
	int i = add(up, name, 0);
	CHECK(i, "too many for the model");
	write_on(&f, i, size);
	CHECK(f_close(&f) == FR_OK, "%s cannot be closed", path);
}
static void longer(int i)
{
	FIL f;
	in_other_letters((char *)path_of(i, path));
	CHECK(f_open(&f, path, FA_WRITE | FA_OPEN_APPEND) == FR_OK, "%s cannot be opened to go on", path);
	CHECK(f_size(&f) == node[i].size, "%s has %u bytes instead of %u", path, (unsigned)f_size(&f), node[i].size);
	write_on(&f, i, a_size());
	CHECK(f_close(&f) == FR_OK, "%s cannot be closed", path);
}
static void look(int i) /* a file, by its path */
{
	FIL f;
	in_other_letters((char *)path_of(i, path));
	CHECK(f_open(&f, path, FA_READ) == FR_OK, "%s cannot be opened", path);
	CHECK(f_size(&f) == node[i].size, "%s has %u bytes instead of %u", path, (unsigned)f_size(&f), node[i].size);
	uint32_t at = rnd(3) ? 0 : rnd(node[i].size + 1), n = node[i].size - at;
	if (rnd(4)) n = n < 400000 ? n : 400000;
	CHECK(f_lseek(&f, at) == FR_OK, "%s: no way to %u", path, at);
	for (; n; at += n < sizeof piece ? n : sizeof piece, n -= n < sizeof piece ? n : sizeof piece) same(&f, node[i].id, at, n < sizeof piece ? n : sizeof piece);
	f_close(&f);
}
static void none(int up) /* one that is not there */
{
	FIL f;
	DIR d;
	const char *name = a_name();
	if (in_folder(up, name)) return;
	path_of(up, path);
	strcat(strcat(path, up ? "/" : ""), name);
	CHECK(f_open(&f, path, FA_READ) == FR_NO_FILE, "%s was opened, and is not there", path);
	CHECK(f_opendir(&d, path) == FR_NO_PATH, "%s is no folder", path);
}
static void list(int up) /* all that is in a folder. What was found last can be opened at once, at its place, and once more later on */
{
	static uint8_t seen[MOST];
	static struct { DWORD at; int i; } spot[4];
	DIR d;
	FIL f;
	FILINFO is;
	int n = 0, all = 0, spots = 0;
	memset(seen, 0, sizeof seen);
	in_other_letters((char *)path_of(up, path));
	CHECK(f_opendir(&d, path) == FR_OK, "%s cannot be opened as a folder", path);
	for (;; n++) {
		CHECK(f_readdir(&d, &is) == FR_OK, "%s cannot be read", path);
		if (!*is.fname) break;
		int i = 1;
		while (i < nodes && !(node[i].there && !seen[i] && node[i].up == up && !strcmp(node[i].name, is.fname))) i++;
		if (i == nodes && !strcmp(is.fname, "?")) { n--; continue; } /* longer than FILINFO has room for */
		CHECK(i < nodes, "%s has a %s that is not there", path, is.fname);
		seen[i] = 1;
		CHECK(!(is.fattrib & AM_DIR) == !node[i].folder && is.fsize == node[i].size, "%s: %x, %u bytes", is.fname, is.fattrib, (unsigned)is.fsize);
		if (node[i].folder || rnd(n < 20 ? 3 : 60)) continue;
		if (spots < 4) spot[spots].at = f_place(&d), spot[spots++].i = i;
		CHECK(f_found(&d, &f) == (node[i].size > 0), "%s: found, but not to be read", is.fname);
		if (node[i].size) same(&f, node[i].id, 0, node[i].size < 5000 ? node[i].size : 5000);
	}
	for (int i = 1; i < nodes; i++) all += node[i].there && node[i].up == up && strlen(node[i].name) < sizeof is.fname;
	CHECK(n == all, "%s has %d entries instead of %d", path, n, all);
	while (spots--) {
		CHECK(f_openat(&d, spot[spots].at, &f) == FR_OK && f_size(&f) == node[spot[spots].i].size, "%s: another one is at its place", node[spot[spots].i].name);
		same(&f, node[spot[spots].i].id, 0, node[spot[spots].i].size < 5000 ? node[spot[spots].i].size : 5000);
	}
	f_closedir(&d);
}
static void gone(int i)
{
	int inside = 0;
	for (int k = 1; node[i].folder && k < nodes; k++) inside |= node[k].there && node[k].up == i;
	FRESULT r = f_unlink(path_of(i, path));
	CHECK(r == (inside ? FR_DENIED : FR_OK), "%s: deleted with %d", path, r);
	node[i].there = (uint8_t)inside;
}
static void move(int i, int up)
{
	const char *name = a_name();
	for (int k = up; k; k = node[k].up) if (k == i) return; /* into itself */
	if (strlen(path_of(up, other)) + strlen(name) > 1200) return;
	strcat(strcat(other, up ? "/" : ""), name);
	path_of(i, path);
	int was = in_folder(up, name);
	FRESULT r = f_rename(path, other);
	if (was && was != i) CHECK(r == FR_EXIST, "%s over %s: %d", path, other, r);
	else CHECK(r == FR_OK || (r == FR_DENIED && no_room(4)), "%s to %s: %d", path, other, r);
	if (r != FR_OK) return;
	free(node[i].name);
	node[i].name = strdup(name);
	node[i].up = up;
}
static void count(int anew)
{
	DWORD n;
	FATFS *f;
	if (anew) fs.free_clst = ~0u;
	CHECK(f_getfree("", &n, &f) == FR_OK, "nobody can say how much is free");
	uint32_t is = free_by_hand();
	CHECK(n == is, "%u clusters are free, not %u", is, n);
}

/* All that is on a damaged volume, and in between somebody goes on working with it. Nothing has to be right any more. */
static void through(const char *up, int deep, int *left)
{
	DIR d;
	FIL f;
	FILINFO is;
	UINT got;
	char here[1300];
	if (f_opendir(&d, up) != FR_OK) return;
	while (--*left > 0 && f_readdir(&d, &is) == FR_OK && *is.fname) {
		DWORD at = f_place(&d);
		if (strlen(up) + strlen(is.fname) + 2 > sizeof here) continue;
		sprintf(here, "%s/%s", up, is.fname);
		if (is.fattrib & AM_DIR && deep) through(here, deep - 1, left);
		if (f_found(&d, &f)) f_read(&f, piece, 3000, &got);
		if (!rnd(4) && f_open(&f, here, FA_READ) == FR_OK) f_lseek(&f, rnd(1000000)), f_read(&f, piece, 3000, &got), f_close(&f);
		if (!rnd(8) && f_openat(&d, at, &f) == FR_OK) f_read(&f, piece, 3000, &got);
		if (!rnd(20)) f_unlink(here);
		if (!rnd(20)) sprintf(here, "%s/%s", up, a_name()), f_mkdir(here);
		if (!rnd(20)) {
			sprintf(here, "%s/%s", up, a_name());
			if (f_open(&f, here, FA_WRITE | FA_CREATE_ALWAYS) == FR_OK) f_write(&f, piece, rnd(sizeof piece), &got), f_close(&f);
		}
	}
	f_closedir(&d);
}
static void damaged(uint32_t bad)
{
	DWORD n;
	FATFS *f;
	uint8_t b[512];
	uint32_t could = 0;
	f_settle(&fs);
	for (uint32_t i = 0; tables && i < bad; i++) {
		uint32_t at = table[rnd(tables < 4096 ? tables : 4096)], k = rnd(512);
		if (disk_read(0, b, at, 1) != RES_OK) continue;
		b[k] = rnd(3) ? b[k] ^ 1 << rnd(8) : (uint8_t)rnd(256);
		asleep = 1, disk_write(0, b, at, 1), asleep = 0;
		if (rnd(3)) continue;
		int left = 3000;
		if (f_mount(&fs, "", 1) == FR_OK) could++, through("", 5, &left), f_getfree("", &n, &f), f_settle(&fs);
	}
	printf("ok, damaged %u times, mounted %u times\n", bad, could);
}

static uint32_t up;
static void card_in(void)
{
	FRESULT r = f_mount(&fs, "", 1);
	CHECK(r == FR_OK, "it cannot be mounted: %d", r);
	if (up) fs.last_clst = (DWORD)((uint64_t)fs.n_fatent * up / 100); /* it looks for room from there on */
}

static void too_long(int s) { (void)s; printf("FAIL step %u: it does not end\n", step); fflush(stdout); _exit(1); }
int main(int argc, char **v)
{
	limit(120, too_long);
	uint32_t many = 0, songs = 1, bad = 0;
	if (argc < 5) return 2;
	image = open(v[1], O_RDWR);
	first = strtoull(v[2], 0, 0), seed = (uint32_t)atol(v[3]) * 2654435769u + 1, steps = (uint32_t)atol(v[4]);
	for (int i = 5; i < argc; i++) {
		uint32_t n = (uint32_t)atol(strchr(v[i], '=') + 1);
		*(*v[i] == 'm' ? &many : *v[i] == 's' ? &songs : *v[i] == 'b' ? &bad : *v[i] == 'u' ? &up : &longer_by) = n;
	}
	node[0].folder = node[0].there = 1;
	card_in();
	for (int i = 0; songs && i < 2; i++) { /* they lie in many pieces: something else is written in between */
		static FIL f, g;
		char name[30];
		sprintf(name, "Song %d.mp3", i);
		int a = add(0, name, 0), b = add(0, i ? "between 1" : "between 0", 0);
		CHECK(f_open(&f, path_of(a, path), FA_WRITE | FA_CREATE_NEW) == FR_OK && f_open(&g, path_of(b, path), FA_WRITE | FA_CREATE_NEW) == FR_OK, "no song");
		while (node[a].size < SONG) write_on(&f, a, SONG - node[a].size < 40000 ? SONG - node[a].size : 40000), write_on(&g, b, 10000 + rnd(9000));
		CHECK(f_close(&f) == FR_OK && f_close(&g) == FR_OK, "no song");
		song[i].id = node[a].id;
		CHECK(f_open(&song[i].f, path_of(a, path), FA_READ) == FR_OK, "no song");
		song[i].there = 1;
		node[a].there = node[b].there = 2; /* they stay */
	}
	int big = many ? add(0, "One folder", 1) : 0;
	seldom = many ? 1000 : seldom;
	if (big) CHECK(f_mkdir(path_of(big, path)) == FR_OK, "no folder");
	for (uint32_t i = 0; i < many; i++) {
		char name[100];
		sprintf(name, "%s %05u - a name of the usual length%s.mp3", i % 7 ? "Artist" : "The artist", i, i % 5 ? "" : " and a longer one now and then");
		make(big, name, i % 50 ? 0 : 700);
	}
	seldom = 3;
	for (step = 1; step <= steps; step++) {
		int i, what = (int)rnd(100);
		if (longer_by > 1 && step / 100 % 2 && what < 40 && rnd(3)) what = 70;
		if (what < 28) make(one_of(1), a_name(), a_size());
		else if (what < 34) { if ((i = one_of(0)) && node[i].there == 1) longer(i); }
		else if (what < 40) {
			int up = one_of(1);
			const char *name = a_name();
			if (strlen(path_of(up, path)) + strlen(name) > 1000 || in_folder(up, name)) continue;
			strcat(strcat(path, up ? "/" : ""), name);
			FRESULT r = f_mkdir(path);
			CHECK(r == FR_OK || (r == FR_DENIED && no_room(4)), "%s: folder made with %d", path, r);
			if (r == FR_OK) add(up, name, 1);
		} else if (what < 55) { if ((i = one_of(0))) look(i); }
		else if (what < 62) none(one_of(1));
		else if (what < 69) list(rnd(6) ? one_of(1) : big);
		else if (what < 84) { if ((i = one_of(rnd(8) == 0)) && node[i].there == 1 && i != big) gone(i); }
		else if (what < 95) { if ((i = one_of(rnd(6) == 0)) && node[i].there == 1 && i != big) move(i, one_of(1)); }
		else if (what < 98) count(rnd(2));
		else { /* the card is put in again */
			f_settle(&fs);
			FATFS was = fs;
			card_in();
			CHECK(was.n_fatent == fs.n_fatent, "another size");
			for (int k = 0; songs && k < 2; k++) song[k].there = 0;
			for (int k = 0; songs && k < 2; k++) {
				sprintf(path, "/Song %d.mp3", k);
				CHECK(f_open(&song[k].f, path, FA_READ) == FR_OK, "the song is gone");
			}
			for (int k = 0; songs && k < 2; k++) song[k].there = 1;
		}
	}
	count(1);
	song[0].there = song[1].there = 0;
	for (int i = 0; i < nodes; i++) if (node[i].there && node[i].folder) list(i);
	for (int i = 1; i < nodes; i++) if (node[i].there && !node[i].folder) look(i);
	f_settle(&fs);
	if (bad) return damaged(bad), 0;
	for (int i = 1; i < nodes; i++) {
		if (!node[i].there) continue;
		printf("is\t%s\t%d\t%u\t%u\n", path_of(i, path), node[i].folder, node[i].size, node[i].id);
	}
	printf("ok, %d files and folders, %llu turns, sectors up to %u, %d times full\n", nodes - 1, (unsigned long long)turns_n, highest, full);
	return 0;
}
