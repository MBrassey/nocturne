/* See minute.h */
#include <string.h>
#include "minute.h"
#include "synth.h"
#include "app.h"
#include "codec.h"
#include "fs.h"
#include "hw.h"
#include "library.h"
#include "lcd.h"
#include "place.h"
#include "player.h"
#include "ui.h"

#define PART 8192     /* bytes at a time, 46 ms: half a page of the player's own storage (nand.c) */
#define HEAD PART     /* what comes before the sound fills one as well, so that all others begin where a page or its half does */
static FIL f;
static const char *dir; /* its folder */
static char path[32];
static uint32_t done, all; /* samples; all: then it rings out */

static int head(void)
{
	uint32_t *h = (uint32_t *)(void *)shared_buf, bytes = done * 4;
	const uint32_t begin[] = { 0x46464952, bytes + HEAD - 8, 0x45564157,       /* RIFF, size, WAVE */
		0x20746d66, 16, 2 << 16 | 1, SYNTH_HZ, SYNTH_HZ * 4, 16 << 16 | 4, /* fmt: samples, stereo, bytes a second, 4 in 16 bits */
		0x4b4e554a, HEAD - 52 };                                             /* JUNK up to: data, size */
	UINT n;
	memset(h, 0, HEAD);
	memcpy(h, begin, sizeof(begin));
	h[HEAD / 4 - 2] = 0x61746164;
	h[HEAD / 4 - 1] = bytes;
	return f_lseek(&f, 0) || f_write(&f, h, HEAD, &n) || n < HEAD;
}

/* 0 = it has begun in `dir` */
static int begins(const char *name)
{
	f_mkdir(dir); /* it may be there */
	FRESULT bad = FR_EXIST;
	for (uint32_t i = 1; bad == FR_EXIST && i < 1000; i++) {
		strcpy(path, dir);
		strcpy(path + strlen(path), "/");
		strcpy(path + strlen(path), name);
		strcpy(path + strlen(path), " ");
		num_str(path + strlen(path), i);
		strcpy(path + strlen(path), ".wav");
		bad = f_open(&f, path, FA_CREATE_NEW | FA_WRITE);
	}
	done = 0;
	if (bad || !head())
		return bad;
	minute_ends(0);
	return 1;
}

const char *minute_begins(const char *name)
{
	dir = place_dir();
	if (!dir)
		return no_place();
	if (begins(name)) { /* what one storage refuses the other one may take */
		const char *first = dir;
		dir = place_else(first);
		if (!dir || begins(name))
			return no_save(first);
	}
	synth_start();
	uint32_t bar = ~0u / synth.step;
	all = (60 * SYNTH_HZ + bar / 2) / bar * bar;
	return 0;
}

void minute_ends(int whole)
{
	int bad = whole && head();
	bad |= f_close(&f) != FR_OK;
	if (!whole || bad)
		f_unlink(path);
	path[0] = bad ? 0 : path[0];
}

const char *minute_goes(void)
{
	UINT n;
	for (int i = 0; i < PART; i += 2048) {
		synth_piece((int16_t *)(void *)(shared_buf + i), 512);
		wdt_feed();
	}
	done += PART / 4;
	int bad = f_write(&f, shared_buf, PART, &n) || n < PART; /* nothing sounds meanwhile */
	if (done >= all)
		synth.runs = 0;
	if (!bad && (done < all || synth.quiet < 20))
		return 0;
	minute_ends(!bad);
	if (bad || !path[0]) {
		place_else(dir); /* so the next one goes elsewhere */
		return no_save(dir);
	}
	return place_said(store_of(dir), "Saved in Memos");
}

int minute_part(int of)
{
	return (int)(done / 1024) * of / (int)(all / 1024 + 5 * SYNTH_HZ / 1024);
}
