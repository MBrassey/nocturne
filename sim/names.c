/* The reader of names for the Library (os/src/libtags.h) by itself: names FILE... shows what it finds in each, one field to a line.
 * names -AMOUNT SEED FILE... damages them in every way, for so many seconds, or so many of them (1000000x). The sanitizers watch what it
 * touches, turns.h how long the player would take for one. names +AMOUNT SEED FILE... writes each of the damaged ones and what was found in it,
 * for the other reader of names, the one of the computer (tools/findmusic.py). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sanitizer/asan_interface.h>
#include "../os/src/tags.c"
#include "gfx.h"
#include "bits.h"
#include "limit.h"
#include "turns.h"

const char *__ubsan_default_options(void) { return "halt_on_error=1:print_stacktrace=1"; }
uint16_t strip[STRIP_H * LCD_W];
struct song song;
FIL song_file;
uint8_t song_in[INBUF + AFTER];
char player_title[128], player_artist[40];
int upper(int c) { return c >= 'a' && c <= 'z' ? c - 32 : c & 0xff; }
void player_fill(void) {}
#define PART(which) /* on the player it is in memory only while it is needed (libapp.c) */
#define ALSO(which)
#define HERE(which) (void)0
#include "../os/src/libtags.h"

static uint8_t *data;
static uint32_t fail, seeds, count; /* reads: all of them, for one file; the one that fails */
static uint32_t slow, unfed; /* the longest time for a file, and without the watchdog, in ms */
static uint32_t rnd(uint32_t n) { seeds = seeds * 1103515245u + 12345u; return n ? (uint32_t)(((uint64_t)(seeds ^ seeds >> 15) * n) >> 32) : 0; }

FRESULT f_lseek(FIL *f, FSIZE_t o) { f->fptr = o > f->obj.objsize ? f->obj.objsize : o; return FR_OK; }
FRESULT f_read(FIL *f, void *b, UINT n, UINT *br)
{
	uint64_t left = f->obj.objsize - f->fptr;
	__asan_unpoison_memory_region(b, n);
	if (++count == fail) return FR_DISK_ERR;
	if (count > 1000) { puts("reads on and on"); abort(); }
	*br = left < n ? (UINT)left : n;
	turns_read(f->fptr, *br);
	memcpy(b, data + f->fptr, *br);
	__asan_poison_memory_region((char *)b + *br, n - *br); /* what was not read must not be looked at */
	f->fptr += *br;
	return FR_OK;
}

static void names_of(uint8_t *d, uint64_t n)
{
	data = d;
	memset(&file, 0, sizeof(file));
	file.obj.objsize = n;
	count = 0;
	no_names();
	uint64_t t = time_us();
	turns_feed();
	turns_unfed = 0;
	read_names();
	turns_feed();
	t = (time_us() - t) / 1000;
	if (t > slow) slow = (uint32_t)t;
	if (turns_unfed / TURNS_PER_MS > unfed) unfed = (uint32_t)(turns_unfed / TURNS_PER_MS);
	if (t > 500) { printf("%u ms for one file\n", (uint32_t)t); abort(); }
	uint32_t used = 1;
	for (int i = 0; i < NAMES; i++) {
		if (tag.at[i] && strlen(name(i)) >= NAME) { puts("a name that is too long"); abort(); }
		used += tag.at[i] ? (uint32_t)strlen(name(i)) + 1 : 0;
	}
	if (tag.bytes != used + (tag.text - (char *)&tag) || tag.bytes > sizeof(tag)) { puts("names that take more room than they have"); abort(); }
}

int main(int c, char **v)
{
	static uint8_t *src[512];
	static uint32_t len[512];
	int show = c > 3 && v[1][0] == '+', fuzz = show || (c > 3 && v[1][0] == '-'), first = fuzz ? 3 : 1, n = c - first;
	uint32_t most = 0, found = 0, files = 0;
	__asan_poison_memory_region((char *)strip + 2048, sizeof(strip) - 2048); /* the reader has only the first part */
	for (int i = 0; i < n; i++) {
		FILE *f = fopen(v[first + i], "rb");
		if (!f) { perror(v[first + i]); return 2; }
		fseek(f, 0, SEEK_END);
		len[i] = (uint32_t)ftell(f);
		rewind(f);
		src[i] = malloc(len[i] + 1);
		if (fread(src[i], 1, len[i], f) != len[i]) return 2;
		fclose(f);
		names_of(src[i], len[i]);
		if (!fuzz)
			printf("%s\t%s\t%s\t%s\t%s\t%d\t%d\t%u\n", name(TITLE), name(ARTIST), name(BAND), name(ALBUM), name(GENRE), tag.number[0], tag.number[1], count);
	}
	if (!fuzz) return 0;
	seeds = (uint32_t)atoi(v[2]) * 2654435761u | 1;
	limit(600, SIG_DFL);
	for (; go_on(v[1] + 1, files); files++) {
		int k = (int)rnd((uint32_t)n), other = (int)rnd((uint32_t)n);
		uint32_t cut = rnd(4) ? 0 : rnd(len[k]), add = rnd(4) ? 0 : rnd(len[other]), size = len[k] - cut + add;
		uint8_t *d = malloc(size + 1);
		if (rnd(2)) { /* from the other's beginning or end */
			memcpy(d, src[k], len[k] - cut);
			memcpy(d + len[k] - cut, src[other] + len[other] - add, add);
		} else {
			memcpy(d, src[other], add);
			memcpy(d + add, src[k] + cut, len[k] - cut);
		}
		for (uint32_t m = rnd(12); m && size; m--) {
			uint32_t at = rnd(3) ? rnd(size < 600 ? size : 600) : size - 1 - rnd(size < 300 ? size : 300), l = 1 + rnd(rnd(6) ? 4 : 400), how = rnd(5);
			static const uint8_t odd[] = { 0, 0xff, 0x7f, 0x80, 0xfe, 1 };
			for (uint8_t is = odd[rnd(6)]; l && at < size; l--, at++) d[at] = how == 0 ? (uint8_t)rnd(256) : how == 1 ? is : how == 2 ? d[at] ^ (uint8_t)(1u << rnd(8)) : how == 3 ? d[rnd(size)] : 0;
		}
		fail = rnd(8) || show ? 0 : 1 + rnd(4);
		names_of(d, size);
		if (show) {
			uint16_t end[] = { (uint16_t)tag.number[0], (uint16_t)tag.number[1], (uint16_t)count };
			fwrite(&size, 4, 1, stdout);
			fwrite(d, size, 1, stdout);
			for (int i = 0; i < NAMES; i++)
				fwrite(name(i), strlen(name(i)) + 1, 1, stdout);
			fwrite(end, sizeof(end), 1, stdout);
		}
		most = count > most ? count : most;
		found += *name(TITLE) != 0;
		free(d);
	}
	if (show) return 0;
	printf("ok    %u damaged files, a title in %u of them, at most %u reads and %u ms for one, %u ms without the watchdog\n", files, found, most, slow, unfed);
	return 0;
}
