/* See tapes.h. take() runs wherever the player waits (feed.c): it halves the rate of what has come in and puts it into memory
 * that only a song needs. pump() writes that to the card, which may need half a second now and then, or to the own storage, page by
 * page, for which a part of this memory is lent to it (nand.h). It runs from player_fill(): at least every half second. */
#include <string.h>
#include "tapes.h"
#include "radio.h"
#include "air.h" /* khz_str() */
#include "player.h"
#include "codec.h"
#include "eq.h"
#include "hw.h"
#include "library.h"
#include "diskio.h"
#include "nand.h"
#include "chain.h"
#include "ui.h" /* battery_now */

#define PART 512               /* bytes, 5.3 ms: a sector of the card */
#define RAW  (2 * PART)        /* the same in the radio's ring, with 48000 samples a second */
#define PILE 16                /* parts to write at a time: a card likes few large writes at round places */
#define LENT 32                /* parts: a page of the own storage, at the beginning of codec_mem */
#define SYNC 1024              /* parts, 5.5 s: no more than that is lost when the power or the card goes away */

EXTRA FIL tape_file;
int tape_on;
char tape_news[20];
static uint32_t taken, written, at; /* parts from the radio, and to the storage; where the next one begins in the ring */
static uint32_t due, most;          /* parts: to be made safe from there on; where it ends */
static int own, parts;              /* own: in the player's own storage; how many there is room for */
static FRESULT bad;

/* The own storage puts a page together on the stack, too (nand.c), for which there may be no room in the midst of a picture. */
#ifdef SIM
#define DEEP(here) 0
#else
extern uint32_t __stack_bottom[];
#define DEEP(here) ((uint32_t)(here) < (uint32_t)__stack_bottom + 19500)
#endif

#define PARTS (LENT + 16 + 16 + 28 + 4 + 8 + 8)
#define PARTS_OWN (PARTS - LENT + 6 + 2)
_Static_assert(CODEC_MEM / PART >= LENT + 4 && INBUF / PART >= 16 && MORE_BUF / PART >= 16 + 2 && (CODEC_PLACE - RADIO_PLACE) / PART >= 28 &&
	sizeof(song_wide) / PART >= 8 && CODEC_MORE / PART >= 8 + 6 && PARTS % PILE == 0 && SHARED_BUF % RAW == 0, "room");

/* Where part n waits; row: how many lie there one behind the other, from it on */
static uint8_t *place(uint32_t n, uint32_t *row)
{
	/* In this order few pieces lie across a round place. The last two are only for the own storage, which puts its pages together itself: no
	 * controller reaches codec_more, and a card gets no more than 4 KB at a time from there (diskio.c). */
	static const struct { void *at; uint32_t parts; } room[] = { { codec_mem, LENT }, { song_in, 16 }, { more_buf, 16 }, { codec_place + RADIO_PLACE, 28 },
		{ codec_mem + LENT * PART / 4, 4 }, { song_wide, 8 }, { codec_more, 8 }, { codec_more + 8 * PART / 4, 6 }, { more_buf + 16 * PART, 2 } };
	int r = 0;
	for (n = n % (uint32_t)parts + (own ? LENT : 0); n >= room[r].parts; r++)
		n -= room[r].parts;
	*row = room[r].parts - n;
	return (uint8_t *)room[r].at + n * PART;
}

static void take(void)
{
	uint32_t in = (uint32_t)sound_in(), n, row;
	while (in < SHARED_BUF && (n = (in + SHARED_BUF - at) % SHARED_BUF) >= RAW + 64) { /* 64: may still be on their way */
		if (taken - written < (uint32_t)parts)
			halve((int16_t *)(void *)place(taken++, &row), (const int16_t *)(const void *)(shared_buf + at), RAW / 4, 2);
		else if (n < SHARED_BUF - 2 * RAW) /* the ring can keep it for a moment */
			return;
		at = (at + RAW) % SHARED_BUF;
	}
}

uint32_t tape_secs(void) { return taken * (PART / 4) / TAPE_HZ; }

static FRESULT put(const void *from, uint32_t bytes)
{
	UINT bw;
	FRESULT r = chain_write(&tape_file, from, bytes, &bw);
	return r == FR_OK && bw < bytes ? FR_DENIED : r; /* it is full */
}

/* what waits, as far as it lies in a row, and not beyond the next round place or the end of a page */
static void write_some(void)
{
	uint32_t row, n = taken - written, room = own ? nand_room() / PART : 0;
	const uint8_t *from = place(written, &row);
	n = n < row ? n : row;
	n = n < PILE - written % PILE ? n : PILE - written % PILE;
	n = room && room < n ? room : n;
	bad = put(from, n * PART);
	written += n;
	if (!bad && written >= due && !(own && nand_room())) {
		bad = f_sync(&tape_file);
		/* Each time is a change in a block of the own storage, which has room for about 250 (chain.h): so there less and less often,
		 * when the recording has become longer by a 14th, unless the battery is nearly empty. */
		due = written + (!own ? SYNC : battery_now > 3 || battery_now & 1 ? SYNC + written / 14 : 8 * SYNC);
	}
}

static void pump(void)
{
	uint32_t n = taken - written;
	if (n < PILE || (n < (uint32_t)parts && disk_status((BYTE)own))) /* it is being started again: perhaps it was only a bad contact */
		return;
	if (own && DEEP(&n)) /* another call will come from a place with more room */
		return;
	do
		write_some();
	while (!bad && written % PILE); /* if they do not lie in a row: else a slow card would fall behind, with all that is done in between */
	if (bad || written >= most)
		tape_end();
}

/* The sizes are as large as they can be until the end is known: should it never come to that, all there is can be played. */
static FRESULT write_head(void)
{
	static const uint32_t begins[] = { 0x46464952, 0xfff00000 + TAPE_HEAD - 8, 0x45564157, /* RIFF, size, WAVE */
		0x20746d66, 16, 2 << 16 | 1, TAPE_HZ, TAPE_HZ * 4, 16 << 16 | 4,                /* fmt: samples, stereo, bytes a second, 4 in 16 bits */
		0x4b4e554a, TAPE_HEAD - 52 }, ends[] = { 0x61746164, 0xfff00000 };                 /* JUNK up to: data, size */
	const uint32_t half = TAPE_HEAD / 2;
	memset(more_buf, 0, half);
	memcpy(more_buf, begins, sizeof(begins));
	FRESULT r = put(more_buf, half);
	if (r != FR_OK)
		return r;
	memset(more_buf, 0, sizeof(begins));
	memcpy(more_buf + half - sizeof(ends), ends, sizeof(ends));
	return put(more_buf, half);
}

FRESULT tape_start(DWORD begin, uint32_t bytes)
{
	taken = written = due = 0;
	most = bytes / PART;
	own = tape_file.obj.fs->pdrv == OWN;
	parts = own ? PARTS_OWN : PARTS;
	chain_begin(&tape_file, codec_mem, begin);
	bad = write_head();
	if (bad) {
		chain_end(&tape_file);
		if (f_close(&tape_file) != FR_OK) /* another card may be in */
			bad = FR_DISK_ERR;
		if (own)
			nand_lend(0);
		return bad;
	}
	at = (uint32_t)sound_in() / RAW * RAW % SHARED_BUF;
	tone_reset(); /* halve() begins anew */
	tape_on = 1;
	feed_also = take;
	fill_also = pump;
	return FR_OK;
}

/* What a file can be called. A dot at its end would be lost. */
static void file_letters(char *s)
{
	char *p = s;
	for (const char *from = s; *from; from++)
		if (!strchr("\"*/:<>?\\|", *from))
			*p++ = *from;
	while (p > s && (p[-1] == ' ' || p[-1] == '.'))
		p--;
	*p = 0;
}

uint32_t tape_name(char *name)
{
	const struct station *is = station_at(radio_khz);
	DIR d;
	uint32_t last = 0;
	if (is && is->name[0]) /* many stations change the name they send all the time */
		radio_letters(name, is->name, 8);
	else
		strcpy(name, radio_name);
	file_letters(name);
	if (!name[0])
		khz_str(name, radio_khz);
	for (int s = 0; s < STORES; s++) {
		if (!HAS(s) || f_opendir(&d, s == OWN ? "1:" REC_DIR : REC_DIR) != FR_OK)
			continue;
		while (f_readdir(&d, &fno) == FR_OK && fno.fname[0]) {
			uint32_t n = 0;
			int i = 0;
			while (name[i] && upper(name[i]) == upper(fno.fname[i]))
				i++;
			if (!name[i] && fno.fname[i] == ' ') {
				i += 1 + (fno.fname[i + 1] == '(');
				for (; fno.fname[i] >= '0' && fno.fname[i] <= '9' && n < 100000; i++)
					n = n * 10 + (uint32_t)(fno.fname[i] - '0');
				i += fno.fname[i] == ')';
			} else if (!name[i]) {
				n = 1;
			}
			if (n > last && fno.fname[i] == '.')
				last = n;
			wdt_feed();
		}
		f_closedir(&d);
	}
	return last;
}

static int size(uint32_t where, uint32_t bytes)
{
	UINT bw;
	return f_lseek(&tape_file, where) || f_write(&tape_file, &bytes, 4, &bw) || bw < 4;
}

void tape_end(void)
{
	if (!tape_on)
		return;
	tape_on = 0;
	feed_also = fill_also = 0;
	while (!bad && taken != written)
		write_some();
	uint32_t all = (uint32_t)f_tell(&tape_file);
	chain_end(&tape_file);
	int full = bad == FR_DENIED || (written >= most && most < TAPE_MOST / PART), cut = size(4, all - 8) | size(TAPE_HEAD - 4, all - TAPE_HEAD);
	cut |= f_close(&tape_file) != FR_OK;
	if (own)
		cut |= nand_lend(0) != 0;
	strcpy(tape_news, cut ? "Recording cut short" : !full ? "Saved in Memos" : own ? "Storage full: saved" : "Card full: saved");
}
