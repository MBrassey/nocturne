/* See tapes.h. take() runs wherever the player waits (feed.c): it makes MP3 of what has come in, 12 ms at a time (mp3enc.c), and puts it into memory
 * that only a song needs. pump() writes that to the card, which may need half a second now and then, or to the own storage, page by
 * page, for which a part of this memory is lent to it (nand.h). It runs from player_fill(): at least every half second. */
#include <string.h>
#include "tapes.h"
#include "mp3enc.h"
#include "radio.h"
#include "player.h"
#include "codec.h"
#include "hw.h"
#include "library.h"
#include "diskio.h"
#include "nand.h"
#include "place.h"
#include "load.h"
#include "settings.h"

#define PART 1024              /* bytes: a sector of the own storage. A half one would wait in FatFs, and its page never be complete (chain.h) */
#define RAW  (ENC_LINES * 4)   /* of the radio's ring, with 48000 samples a second in stereo: what the encoder takes at once */
#define PILE 8                 /* parts to write at a time: a card likes few large writes at round places */
#define LENT 16                /* parts: a page of the own storage, at the beginning of `row` */
#define HEAD TAPE_HEAD

static struct enc *const coder = (void *)codec_mem;
#define filled codec_mem[ENC_BYTES(2) / 4] /* bytes in the part that is not full yet */
#define PAST (CODEC_MEM - 3 * PART) /* bytes: from there on codec_mem is free */
_Static_assert(ENC_BYTES(2) + 4 <= PAST && PAST % 4 == 0, "room for the encoder");

#define CHAIN_WHOLE(n) ((n) - ((n) - HEAD) % (uint32_t)coder->frame)
#include "chain.h"
#include "glance.h"
#include "portion.h"
#include "ui.h" /* battery_now */
#include "app.h" /* app_say() */

/* more_buf, song_wide and song_in lie one behind the other (link.ld): 22016 bytes in a row */
#ifdef SIM
static uint8_t row[22016];
#else
#define row more_buf
#endif
_Static_assert(MORE_BUF + sizeof(song_wide) + INBUF == 22016, "a row");

EXTRA FIL tape_file;
int tape_on;
char tape_news[24];
static uint32_t taken, written, at; /* parts from the encoder, and to the storage; where in the ring the encoder goes on */
static uint32_t due, most;          /* parts: to be made safe from there on; where it ends */
static int own, parts;              /* own: in the player's own storage; how many there is room for */
static FRESULT bad;
static uint32_t wrote_t, lost;      /* when the last write was over; when the last part was lost because the storage was too slow, 0 = none is */
static uint8_t slow, pile;          /* so many writes in a row took the card long, up to 2; parts to write at a time */

/* The own storage puts a page together on the stack, too (nand.c), for which there may be no room in the midst of a picture. */
#ifdef SIM
#define DEEP(here) 0
#else
extern uint32_t __stack_bottom[];
#define DEEP(here) ((uint32_t)(here) < (uint32_t)__stack_bottom + 20300)
#endif

#define PARTS (LENT + 3 + 7 + 5)
#define PARTS_OWN (7 + 5)
_Static_assert(CODEC_MORE / PART >= 7 && SHARED_BUF % RAW == 0 && RADIO_PLACE + ENCODER_PLACE <= CODEC_PLACE, "room");

/* Where part n waits; behind: how many lie there one behind the other, from it on */
static uint8_t *place(uint32_t n, uint32_t *behind)
{
	/* The own storage has the first of these for its page, and what waits for it lies in the last two: there a page may begin in every fourth part, and
	 * at least two have to lie in a row then. A single one goes its own way (nand_write()), and the page is written twice. No controller
	 * reaches codec_more: from there a card gets no more than 4 KB at a time (diskio.c). */
	static const struct { void *at; uint32_t parts; } room[] = { { row, LENT }, { codec_mem + PAST / 4, 3 }, { codec_more, 7 }, { row + LENT * PART, 5 } };
	int r = 0;
	for (n = n % (uint32_t)parts + (own ? PARTS - PARTS_OWN : 0); n >= room[r].parts; r++)
		n -= room[r].parts;
	*behind = room[r].parts - n;
	return (uint8_t *)room[r].at + n * PART;
}

/* These many bytes of the encoder are complete */
static void give(int n)
{
	uint32_t behind;
	const uint8_t *from = coder->out;
	if (!n)
		return;
	for (int left = n; left; ) {
		int k = PART - (int)filled < left ? PART - (int)filled : left;
		memcpy(place(taken, &behind) + filled, from, (size_t)k);
		from += k;
		left -= k;
		filled = (filled + (uint32_t)k) % PART;
		taken += !filled;
	}
	enc_taken(coder, n);
}

/* Most of the time there are 12 ms to be done, and never more than 36 at once: whoever waits gets on in between */
static void take(void)
{
	uint32_t in = (uint32_t)sound_in(), n;
	for (int k = 0; k < 3 && in < SHARED_BUF && (n = (in + SHARED_BUF - at) % SHARED_BUF) >= RAW + 64; k++) { /* 64: may still be on their way */
		if (((uint32_t)parts - (taken - written)) * PART >= filled + ENC_OUT) {
			give(enc_add(coder, (const int16_t *)(const void *)(shared_buf + at)));
		} else if (n < SHARED_BUF - 2 * RAW) { /* the ring can keep it for a moment */
			return;
		} else {
			if (!lost)
				strcpy(tape_news, own ? "Parts are missing" : "Slow card: parts lost");
			lost = not_0(clock_ms());
		}
		at = (at + RAW) % SHARED_BUF;
	}
}

/* A frame has 24 ms: at 48000 a second its bytes are three times the kbit/s */
#define A_SECOND ((uint32_t)coder->frame * 125 / 3) /* bytes */
uint32_t tape_secs(void) { return (uint32_t)((uint64_t)taken * PART / A_SECOND); }

static FRESULT put(const void *from, uint32_t bytes)
{
	UINT bw;
	FRESULT r = chain_write(&tape_file, from, bytes, &bw);
	return r == FR_OK && bw < bytes ? FR_DENIED : r; /* it is full */
}

/* What waits, as far as it lies in a row, and not beyond the next round place or the end of a page. A slow card gets half as much. */
static void write_some(void)
{
	uint32_t behind, n = taken - written, room = own ? nand_room() / PART : 0;
	const uint8_t *from = place(written, &behind);
	n = n < behind ? n : behind;
	n = n < pile - written % pile ? n : pile - written % pile;
	n = room && room < n ? room : n;
	uint32_t t0 = clock_ms();
	bad = put(from, n * PART);
	wrote_t = clock_ms();
	if (!own) {
		slow = wrote_t - t0 < 30 ? 0 : slow < 2 ? slow + 1 : 2;
		pile = portion(n, wrote_t - t0, PILE, 125) < PILE ? PILE / 2 : PILE;
	}
	written += n;
}

/* No more than 5.5 s are lost when the power or the card goes away. In the own storage each time is a change in a block, which has room for about 250
 * (chain.h): so there less and less often, when the recording has become longer by a 14th, unless the battery is nearly empty. */
static void make_safe(void)
{
	uint32_t apart = A_SECOND * 11 / 2 / PART;
	bad = chain_sync(&tape_file);
	due = written + (!own ? apart : battery_now > 3 || battery_now & 1 ? apart + written / 14 : 8 * apart);
}

/* One of the two at a time: on a slow card each takes about as long as a button may have to wait. A pile that does not lie in a row there, or a page, is
 * begun already: that goes first */
static void next_step(void)
{
	if (written < due || (own ? nand_room() : written % pile))
		write_some();
	else
		make_safe();
}

static void take_and_glance(void)
{
	take();
	glance();
}

static void pump(void)
{
	uint32_t n = taken - written;
	if (n < (own ? 2 : PILE) || (n < (uint32_t)parts - 3 && disk_status((BYTE)own))) /* it is being started again: perhaps it was only a bad contact */
		return;
	if (own && DEEP(&n)) /* another call will come from a place with more room */
		return;
	/* Where writes take long they have 150 ms after each look at the buttons. In what is done until the next one, the picture above all that
	 * a button asks for, there would be one for each strip: so they are fewer then, as long as there is room. */
	uint32_t now = clock_ms(), apart = n < (uint32_t)parts / 8 || (lost && now - lost < 2500) ? 300 : n < (uint32_t)parts / 2 ? 40 : 0;
	if (slow > 1 && now - keys_t > 150 && now - wrote_t < apart)
		return;
	glance_begins();
	feed_also = take_and_glance;
	do
		next_step();
	while (!bad && written % pile && taken != written); /* if they do not lie in a row: else a slow card would fall behind, with all that is done in between */
	feed_also = take;
	if (bad || written >= most)
		tape_end();
}

/* What the sound begins behind: a tag of the kind that MP3 files have, with nothing in it, and the first frame, which is silent. At the end that one says how
 * long the recording is. Should it never come to that, the players find out by themselves, but if it named a wrong length they would believe it. */
static FRESULT write_head(void)
{
	const uint32_t piece = HEAD / 4, frame = (uint32_t)coder->frame, size = HEAD - 10 - frame;
	uint8_t *b = (uint8_t *)codec_more;
	FRESULT r = FR_OK;
	for (uint32_t from = 0; r == FR_OK && from < HEAD; from += piece) {
		memset(b, 0, piece);
		if (!from) {
			memcpy(b, "ID3\3", 4);
			b[8] = (uint8_t)(size >> 7); /* seven bits in each byte */
			b[9] = size & 127;
		} else if (from == HEAD - piece) {
			enc_info(coder, b + piece - frame, 0, 0);
			memset(b + piece - frame + 4, 0, frame - 4);
		}
		r = put(b, piece);
	}
	return r;
}

FRESULT tape_start(DWORD begin, uint32_t bytes)
{
	static const uint8_t kbps[] = { [REC_GOOD] = 192, [REC_SMALL] = 128, [REC_BEST] = 224, 192 };
	taken = written = 0;
	due = 1; /* as soon as there is something */
	lost = slow = 0;
	pile = PILE;
	portion_least = 0;
	most = bytes / PART;
	own = tape_file.obj.fs->pdrv == OWN;
	parts = own ? PARTS_OWN : PARTS;
	bad = load("NOCMP3ENCOD", codec_place + RADIO_PLACE, ENCODER_PLACE) ? FR_OK : FR_INT_ERR;
	chain_begin(&tape_file, row, begin);
	if (!bad) {
		filled = 0;
		enc_open(coder, TAPE_HZ, 2, kbps[set.record & REC_QUALITY]);
		bad = write_head();
	}
	if (bad) {
		chain_end(&tape_file);
		if (f_close(&tape_file) != FR_OK) /* another card may be in */
			bad = FR_DISK_ERR;
		if (own)
			nand_lend(0);
		return bad;
	}
	at = (uint32_t)sound_in() / RAW * RAW % SHARED_BUF;
	tape_on = 1;
	feed_also = take;
	fill_also = pump;
	return FR_OK;
}

/* by a button */
void tape_stop(void)
{
	app_say("Saving...");
	tape_end();
}

void tape_end(void)
{
	if (!tape_on)
		return;
	tape_on = 0;
	fill_also = 0;
	glance_begins();
	feed_also = glance; /* a slow card may need seconds for what waits, and a short press in that time comes afterwards */
	for (int ends = 0; ends < 2; ends++) {
		while (!bad && taken != written)
			next_step();
		if (bad || ends)
			break;
		if (coder->second)
			give(enc_add(coder, 0));
		for (int i = 0; i < 4; i++) /* the last sound is in the frames after two more */
			give(enc_add(coder, 0));
		give(enc_rest(coder));
	}
	uint32_t behind, frame = (uint32_t)coder->frame;
	if (!bad && filled)
		bad = put(place(taken, &behind), filled);
	uint32_t all = CHAIN_WHOLE((uint32_t)f_tell(&tape_file));
	chain_end(&tape_file);
	uint8_t *b = row + LENT * PART;
	UINT bw;
	enc_info(coder, b, (all - HEAD) / frame, all - HEAD + frame);
	int full = bad == FR_DENIED || (written >= most && most < TAPE_MOST / PART);
	int cut = f_lseek(&tape_file, all) || f_truncate(&tape_file) /* half a frame is of no use, if it is full */
		|| f_sync(&tape_file) /* the length first: the beginning never tells of more than there is */
		|| f_lseek(&tape_file, HEAD - frame) || f_write(&tape_file, b, frame, &bw) || bw < frame;
	cut |= f_close(&tape_file) != FR_OK;
	if (own)
		cut |= nand_lend(0) != 0;
	feed_also = 0;
	glance_ends();
	if (cut && !own)
		set.record |= REC_REFUSED;
	strcpy(tape_news, cut ? "Recording cut short" : full && own ? "Storage full: saved" : full ? "Card full: saved" : lost ? "Saved, parts missing"
		: place_said(own, "Saved in Memos"));
}
