/* The microphone's samples come one to a 32-bit word, in its upper half: the DMA fills one buffer while the other waits its
 * turn. take() packs what is full to 16 bits. A card may take half a second for a write; the microphone does not wait, so
 * take() runs meanwhile, too (feed.c), and there is room for more than that.
 *
 * The player's own storage copies a block of 8 MB now and then, which takes longer than there is room, unless it gets whole pages
 * of 16 KB, one behind the other from the beginning of a block on (nand.h). So a recording begins with a block, a page is put
 * together in memory, the header fills the first, a pause ends with a complete one, and what else belongs to a file is only written
 * when a page has just been completed, and less and less often (chain.h).
 *
 * Every step that can fail is checked. finalize() notes whether the header, sync and close really worked, so that "saved" is
 * only said when it is true. The errors are listed in recorder.h. */
#include "recorder.h"
#include "player.h"
#include "codec.h"
#include "adc.h"
#include "glance.h"
#include "lcd.h" /* clock_ms() */
#include "library.h"
#include "nand.h"
#include "chain.h"
#include "ui.h" /* battery_now */
#include "fs.h"
#include <string.h>

#define HEAD REC_HEAD
#define RAW  6144      /* bytes: 64 ms at 24 kHz */
#define PART (RAW / 2) /* the same, packed. 16 of them are three pages of the own storage */
#define PAGE 16384

/* Memory that only a song needs, and none plays. No controller reaches the last two: from there a card gets smaller pieces. */
static uint8_t (*const raw)[RAW] = (void *)shared_buf;
static uint8_t own_room[4 * PART];
static const struct { void *at; uint32_t parts; } room[] = {
	{ codec_mem, CODEC_MEM / PART }, { more_buf, MORE_BUF / PART }, { song_in, INBUF / PART }, { shared_buf + 2 * RAW, SHARED_BUF / PART - 4 },
	{ song_wide, sizeof(song_wide) / PART }, { codec_more, CODEC_MORE / PART }, { own_room, sizeof(own_room) / PART },
};
#define PARTS (CODEC_MEM / PART + MORE_BUF / PART + INBUF / PART + SHARED_BUF / PART - 4 + sizeof(song_wide) / PART + CODEC_MORE / PART \
	+ sizeof(own_room) / PART)
_Static_assert(PARTS * 64 >= 1250, "room for a slow card");

static uint8_t *const page = codec_place;     /* put together here for the own storage */
#define NOTES 4096u
static uint8_t *const notes = codec_place + PAGE; /* first the header, piece by piece, then the marks that are not written yet */
_Static_assert(CODEC_PLACE >= PAGE + NOTES && HEAD % NOTES == 0, "room for both");
_Static_assert(REC_MAX_BYTES <= 0xffffffffu - HEAD, "a file of 4 GB at most");

static uint32_t taken, written, shown; /* parts: from the microphone, to the storage, to the caller */
static FIL fil;
static int active, err, paused, finalized, own, side; /* own: in the player's own storage; side: the buffer that is full next */
static uint32_t pcm_bytes, hz_used, heard; /* heard: when the last one was */
static uint32_t most, kept, due; /* bytes: where it ends; safe already; how many more there are to be before they are made safe */
static uint8_t peaks[64];        /* of the last parts */
static char marks[24];           /* the file with the marks */
static uint32_t noted, in_marks; /* bytes that wait in notes, and that are in the file */
static int marks_lost;

static void put16(uint8_t *p, uint32_t v)
{
	p[0] = (uint8_t)v;
	p[1] = (uint8_t)(v >> 8);
}

static void put32(uint8_t *p, uint32_t v)
{
	put16(p, v);
	put16(p + 2, v >> 16);
}

/* The piece of the header that is to stand there. Until finalize() writes the real sizes: all there is, should it never come to that. */
static void wav_header(uint8_t *h, uint32_t at)
{
	memset(h, 0, NOTES);
	if (at + NOTES == HEAD) {
		memcpy(h + NOTES - 8, "data", 4);
		put32(h + NOTES - 4, REC_MAX_BYTES);
	}
	if (at)
		return;
	memcpy(h, "RIFF", 4);
	put32(h + 4, HEAD - 8 + REC_MAX_BYTES);
	memcpy(h + 8, "WAVEfmt ", 8);
	put32(h + 16, 16);
	put16(h + 20, 1);           /* PCM */
	put16(h + 22, 1);           /* mono */
	put32(h + 24, hz_used);
	put32(h + 28, hz_used * 2); /* byte rate, 16-bit mono */
	put16(h + 32, 2);           /* block align */
	put16(h + 34, 16);
	memcpy(h + 36, "JUNK", 4);  /* to be skipped */
	put32(h + 40, HEAD - 52);
}

/* Where part n waits; row: how many lie there one behind the other, from it on */
static void *part(uint32_t n, uint32_t *row)
{
	int r = 0;
	for (n %= PARTS; n >= room[r].parts; r++)
		n -= room[r].parts;
	*row = room[r].parts - n;
	return (uint8_t *)room[r].at + n * PART;
}

static void hush(void)
{
	feed_also = 0;
	adc_close();
}

/* The sample is the upper 16 bits of its word, signed: 0x0000 is silence, 0xffff is -1 (seen in the player's memory). */
static void take(void)
{
	if (!adc_done())
		return;
	heard = clock_ms();
	if (taken - written == PARTS) /* the storage has been too slow */
		return;
	uint32_t row;
	const volatile uint32_t *in = (volatile uint32_t *)raw[side];
	int16_t *out = part(taken, &row);
	int peak = 0;
	for (int i = 0; i < RAW / 4; i++) {
		int v = (int16_t)(in[i] >> 16);
		out[i] = (int16_t)v;
		if (v < 0)
			v = -v;
		if (v > peak)
			peak = v;
	}
	adc_queue(raw[side], RAW);
	side = !side;
	peaks[taken++ % sizeof(peaks)] = (uint8_t)(peak > 32767 ? 255 : peak >> 7);
}

/* The same while something is written: a card may take half a second for it now and then */
static void take_and_glance(void)
{
	take();
	glance();
}

static int listen(void)
{
	side = 0;
	if (adc_open(hz_used, REC_AGAIN, REC_DGAIN) || adc_queue(raw[0], RAW) || adc_queue(raw[1], RAW)) {
		hush();
		return -1;
	}
	heard = clock_ms();
	feed_also = take;
	return 0;
}

/* What has been written may get lost with the power until f_sync() makes it safe. In the own storage each time is a change in the
 * block that has the folder, and after about 250 of them that is copied (chain.h). So: after 5 seconds, 11, 21, then every 44, and
 * from ten minutes on when it has become longer by a 14th. On a card, and when the battery is nearly empty, always every 44. */
static uint32_t distance(void)
{
	uint32_t n = pcm_bytes < 0x40000 ? 0x40000 : pcm_bytes < 0x200000 ? pcm_bytes : 0x200000;
	return own && pcm_bytes / 14 > n && (battery_now > 3 || battery_now & 1) ? pcm_bytes / 14 : n;
}

/* 1 = the card failed for a moment, but it is the one it was, and goes on. (The own storage closes when it fails.) FatFs does not tell of
 * every failure (sync_fs()). Afterwards it would refuse to close the recording, or start the card anew for the next file that is opened,
 * and no longer know the recording. So this comes before both. */
static int recovers(void) { return !own && disk_card() == 1; }

/* An error leaves the file's variables in a state that must not be used: the position and its cluster may no longer belong
 * together, and what is written next would go to the wrong place; or it is no longer known that something has changed. So
 * save() and put() put back what they were before. */
static int put(FIL *f, uint32_t at, const void *from, uint32_t bytes)
{
	const FIL was = *f;
	for (int tries = 2; tries; tries--) {
		UINT bw = 0;
		f->obj.fs->lost = 0;
		if (!f_lseek(f, at) && !(f == &fil ? chain_write : f_write)(f, from, bytes, &bw))
			return bw < bytes ? -6 : 0;
		const FIL tried = *f;
		*f = was;
		if (recovers())
			f_again(f, &tried);
		if (!recovers())
			break;
	}
	return -3;
}

/* The marks since the last time, behind those that are there: if it fails they can wait for the next time. */
static int save_marks(void)
{
	FIL f;
	if (noted && (own || recovers()) && f_open(&f, marks, FA_WRITE | (in_marks ? FA_OPEN_ALWAYS : FA_CREATE_ALWAYS)) == FR_OK) {
		int bad = put(&f, in_marks, notes, noted);
		const FIL was = f;
		if (f_close(&f)) {
			f = was;
			bad |= !recovers() || f_close(&f);
		}
		if (!bad) {
			in_marks += noted;
			noted = 0;
		}
	}
	return !noted;
}

static int save(void)
{
	const FIL was = fil;
	for (int tries = 2; tries; tries--) {
		if (!f_sync(&fil)) {
			kept = pcm_bytes;
			due = distance();
			save_marks();
			return 0;
		}
		fil = was;
		if (!recovers())
			return -3;
	}
	return 0; /* once more after the next piece: what is there can still be saved */
}

/* behind all that is there */
static int add(const void *from, uint32_t bytes)
{
	int e = put(&fil, HEAD + pcm_bytes, from, bytes);
	pcm_bytes = (uint32_t)f_size(&fil) - HEAD; /* what has landed: less when it is full */
	return e;
}

/* Rewrite the sizes in the header with what we really got, sync, and close.
 * Used both for a clean stop and for the error paths, so a lecture cut short by a
 * full card (or the 4 GB WAV cap) still ends up a playable file instead of a zero-length
 * one. Returns 0 only when every step succeeded; rec_finalized() reflects that. */
static int finalize(void)
{
	uint32_t all = HEAD - 8 + pcm_bytes;
	int bad, tries = 2;
	chain_end(&fil);
	do {
		bad = put(&fil, 4, &all, 4) | put(&fil, HEAD - 4, &pcm_bytes, 4);
		bad |= f_sync(&fil) != FR_OK;
	} while (bad && --tries && recovers());
	recovers();
	int gone = f_close(&fil) != FR_OK;
	if (!gone && !save_marks() && recovers()) /* gone: another card is none of our business */
		save_marks();
	marks_lost = noted != 0;
	bad |= gone;
	if (own)
		bad |= nand_lend(0) != 0;
	if (bad)
		err = -7; /* the file may be truncated or stale */
	else
		kept = pcm_bytes;
	finalized = !bad;
	active = 0;
	paused = 0;
	return bad ? -7 : 0;
}

int rec_start(const char *path, uint32_t hz, uint32_t bytes, uint32_t begin)
{
	active = paused = finalized = err = marks_lost = 0;
	taken = written = shown = 0;
	pcm_bytes = kept = noted = in_marks = 0;
	due = distance();
	memset(peaks, 0, sizeof(peaks));
	hz_used = hz;
	most = REC_MAX_BYTES - PARTS * PART;
	if (bytes < most)
		most = bytes;
	own = store_of(path) == OWN;
	strcpy(marks, path);
	strcpy(marks + strlen(marks) - 3, "MRK");
	if (hz == 0)
		return err = -1; /* a 0 Hz header is not a WAV; refuse up front */
	if (!most)
		return err = -6;
	codec_lend();
	if (listen()) /* first of all: the storage may need a while for a new file */
		return err = -4;
	/* Exclusive create: a lecture file is never overwritten, not even if next_num()
	 * raced or the caller passed a stale path. */
	FRESULT fr = f_open(&fil, path, FA_CREATE_NEW | FA_WRITE);
	if (fr != FR_OK) {
		hush();
		return err = (fr == FR_EXIST ? -10 : fr == FR_DENIED ? -6 /* no room for its entry */ : -2);
	}
	chain_begin(&fil, page, begin);
	for (uint32_t at = 0; at < HEAD && !err; at += NOTES) {
		wav_header(notes, at);
		err = put(&fil, at, notes, NOTES);
	}
	if (err) {
		hush();
		chain_end(&fil);
		if (f_close(&fil) == FR_OK && err == -6) /* full: no empty file for every try. (After an error another card may be in) */
			f_unlink(path);
		if (own)
			nand_lend(0);
		return err;
	}
	active = 1;
	return 0;
}

/* Writes what waits, as far as it lies in a row. Every 16th part ends with a page of the own storage: there it stops, for only
 * then something can be made safe (or, if that is one of the last two pages of a block, the next time). */
static int write_some(void)
{
	uint32_t row, n = taken - written, whole = 1;
	const void *from = part(written, &row);
	while (whole < 16 && (whole * PART - nand_room()) % PAGE)
		whole++;
	if (n > row)
		n = row;
	if (own && n > whole)
		n = whole;
	int e = add(from, n * PART);
	written += n;
	if (!e && pcm_bytes - kept >= due && !(own && nand_room()))
		e = save();
	return e;
}

static int write_rest(void)
{
	int e = 0;
	while (!e && taken != written)
		e = write_some();
	return e;
}

/* The end of a recording, with what it could not go on for. */
static int end(int e)
{
	hush();
	int rest = write_rest();
	err = e ? e : rest;
	finalize();
	return err;
}

int rec_pump(void)
{
	int e = 0;
	if (!active)
		return -1;
	if (paused) /* the file stays open, the timer stays frozen */
		return 0;
	if (pcm_bytes > most) /* stop before the 32-bit RIFF field would wrap */
		return end(most == REC_MAX_BYTES - PARTS * PART ? -8 : -6);
	take();
	if (clock_ms() - heard > 1000)
		return end(-5);
	if (taken - written >= 2) { /* two at a time: the card likes few, large writes */
		glance_begins();
		feed_also = take_and_glance;
		e = write_some();
		feed_also = take;
	}
	if (e)
		return end(e);
	/* A picture takes time that a slow storage needs. So there is none while something waits for that, or two a second, and none at
	 * all when half of the room is used up: nothing that was heard may be lost for it. */
	uint32_t fresh = taken - shown, waits = taken - written;
	if (!fresh || (waits > 1 && (fresh < 8 || waits > PARTS / 2)))
		return 0;
	shown = taken;
	return 1;
}

/* What waits for a complete page of the own storage gets silence behind it, a third of a second at most (or two): a page that is written
 * twice would mean a copy of its block later on, while something is heard again. */
int rec_pause(void)
{
	if (!active || paused)
		return -1;
	hush();
	int e = write_rest();
	uint32_t row, n;
	const void *silence = memset(part(taken, &row), 0, PART);
	while (!e && own && (n = nand_room()) != 0)
		e = add(silence, n < PART ? n : PART);
	if (!e)
		e = save();
	if (e) /* it just stopped accepting data: better an honest end than a pause on a file that cannot be finished */
		return end(e);
	paused = 1;
	return 0;
}

int rec_resume(void)
{
	if (!active || !paused)
		return -1;
	if (listen())
		return -9; /* keep the file open and paused; the UI can retry */
	paused = 0;
	return 0;
}

/* Each pause has written a little beside the recording */
void rec_tidy(void)
{
	if (!own || !glance_begins())
		return;
	feed_also = glance;
	nand_tidy(1);
	feed_also = 0;
}

void rec_stop(void)
{
	if (active)
		end(0);
}

/* With the first one its file is made, as soon as possible: later there may be no room for it. */
int rec_mark(const char *line)
{
	uint32_t n = (uint32_t)strlen(line);
	int fits = active && noted + n <= NOTES;
	if (fits) {
		memcpy(notes + noted, line, n);
		noted += n;
	}
	if (!fits || !in_marks)
		due = 0;
	return fits;
}

int rec_active(void) { return active; }
int rec_paused(void) { return paused; }
int rec_error(void) { return err; }
int rec_finalized(void) { return finalized; }
int rec_marks_lost(void) { return marks_lost; }
uint32_t rec_pcm_bytes(void) { return pcm_bytes; }
uint32_t rec_heard(void) { return taken; }
uint8_t rec_level(uint32_t n) { return peaks[n % sizeof(peaks)]; }
uint32_t rec_secs(void) { return hz_used ? (pcm_bytes + (active ? (taken - written) * PART : 0)) / 2 / hz_used : 0; }
uint32_t rec_kept_secs(void) { return hz_used ? kept / 2 / hz_used : 0; }
