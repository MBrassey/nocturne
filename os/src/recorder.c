/* The microphone's samples come one to a 32-bit word, in its upper half: the DMA fills one buffer while the other waits its
 * turn. take() packs what is full to 16 bits, and for an MP3 file it lets the encoder have them (mp3enc.c), 24 ms at a time. A card may take half
 * a second for a write; the microphone does not wait, so take() runs meanwhile, too (feed.c), and there is room for more than that.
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
#include "mp3enc.h"
#include "quiet.h"
#include "adc.h"
#include "glance.h"
#include "portion.h"
#include "lcd.h" /* clock_ms() */
#include "library.h"
#include "nand.h"
static uint32_t whole(uint32_t length);
#define CHAIN_WHOLE(length) whole((uint32_t)(length))
#include "chain.h"
#include "ui.h" /* battery_now */
#include "fs.h"
#include <string.h>

#define HEAD REC_HEAD
#define RAW  6144      /* bytes: 64 ms at 24 kHz */
#define PART (RAW / 2) /* the same, packed. 16 of them are three pages of the own storage */
#define PAGE 16384
#define KB 1024
#define RING (5 * ENC_LINES) /* samples that wait for the encoder: more than two buffers have */

/* Memory that only a song needs, and none plays */
static uint8_t (*const raw)[RAW] = (void *)shared_buf;
static int16_t *const ring = (int16_t *)(void *)(shared_buf + 2 * RAW);
_Static_assert(2 * RAW + 2 * RING <= SHARED_BUF, "room for the ring");
static uint8_t own_room[4 * PART] __attribute__((aligned(4)));
static struct enc *const coder = (void *)own_room;
static struct quiet *const filter = (void *)codec_more;
_Static_assert(sizeof(struct quiet) <= CODEC_MORE && RAW / 4 % QUIET_LINES == 0, "room for the filter, and whole pieces");

/* Where the sound waits for the storage. It goes there in units: WAV in parts, MP3 in 1 KB. No controller reaches codec_more and own_room: from
 * there a card gets smaller pieces. The own storage has its page in codec_place, but for MP3 or with the filter in codec_mem. For MP3 a page
 * may begin in every fourth unit, and at least two have to lie in a row then, or it is written twice (nand_write()).
 * The filter needs codec_more. Its code lies at the beginning of codec_place, and what is free behind that takes the sound instead. */
struct room { void *at; uint32_t bytes; };
#define ROOM(at, bytes) { at, (bytes) / PART * PART }
#define ROOMS_OF_WAV ROOM(codec_mem, CODEC_MEM), ROOM(more_buf, MORE_BUF), ROOM(song_in, INBUF), ROOM(shared_buf + 2 * RAW, SHARED_BUF - 2 * RAW), \
	ROOM(song_wide, sizeof(song_wide))
static const struct room for_wav[] = { ROOMS_OF_WAV, ROOM(codec_more, CODEC_MORE), ROOM(own_room, sizeof(own_room)), { 0, 0 } },
	clean_wav[] = { ROOMS_OF_WAV, ROOM(codec_place + PART, PAGE - PART), ROOM(own_room, sizeof(own_room)), { 0, 0 } },
	for_mp3[] = { { codec_mem, 18 * KB }, { codec_more, 7 * KB }, { song_in, 8 * KB }, { more_buf, 13 * KB }, { 0, 0 } },
	clean_mp3[] = { { codec_mem, 18 * KB }, { codec_place + 3 * KB, 4 * KB }, { song_in, 8 * KB }, { more_buf, 12 * KB }, { 0, 0 } };
#define PARTS (CODEC_MEM / PART + MORE_BUF / PART + INBUF / PART + SHARED_BUF / PART - 4 + sizeof(song_wide) / PART + CODEC_MORE / PART \
	+ sizeof(own_room) / PART)
#define MOST (REC_MAX_BYTES - 2 * PARTS * PART) /* what waits has to find room in the file, too */
_Static_assert(PARTS * 64 >= 1250, "room for a slow card");
_Static_assert(CODEC_MEM >= 18 * KB && CODEC_MORE >= 7 * KB && INBUF >= 8 * KB && MORE_BUF + sizeof(song_wide) >= 13 * KB, "room for MP3");
_Static_assert(QUIET_PLACE <= PART && QUIET_PLACE <= 3 * KB && 7 * KB <= RADIO_PLACE, "room for the filter's code");
static const struct room *room;
static uint32_t unit, parts, filled; /* bytes in a unit; units there is room for; bytes in the one that is not complete */

static uint8_t *notes; /* first the header, piece by piece, then the marks that are not written yet */
static uint32_t notes_most;
#define NOTES 4096u
#define NOTES_MP3 2048u
_Static_assert(CODEC_PLACE >= PAGE + NOTES && HEAD % NOTES == 0 && ENC_BYTES(1) + NOTES_MP3 <= sizeof(own_room), "room for both");
_Static_assert(REC_MAX_BYTES <= 0xffffffffu - HEAD, "a file of 4 GB at most");

static uint32_t taken, written; /* units: from the microphone or the encoder, to the storage */
static uint32_t pieces, shown;  /* of 64 ms: from the microphone, to the caller */
static uint32_t samples;        /* in the ring */
static int next_out;            /* where there the encoder goes on: a fifth of it */
static int mp3;                 /* kbit/s; 0 = WAV */
static uint32_t rate;           /* bytes a second */
static uint32_t base, frames;   /* after a pause: so many bytes and frames are there; all that follow have the same length again */
static FIL fil;
static int active, err, paused, finalized, own, side; /* own: in the player's own storage; side: the buffer that is full next */
static uint32_t pcm_bytes, came, looked; /* came: when the last one was there; looked: when somebody asked for one before now */
static uint32_t most, kept, due; /* bytes: where it ends; safe already; how many more there are to be before they are made safe */
static uint8_t peaks[2][64];     /* of the last pieces; [1]: before the filter */
static char marks[24];           /* the file with the marks */
static uint32_t noted, in_marks; /* bytes that wait in notes, and that are in the file */
static int clean, dirty;         /* clean: the noise filter is on; dirty: sixths of what the microphone has filled that still have to go through it */
static int marks_lost, missing;
static uint32_t full_t;          /* since when there is no room for more; 0 = there is */
static uint32_t many;            /* units to write at a time, on a card */
#define MANY (16 * PART / unit)  /* at most */

/* A frame without any sound, of 160 kbit/s: the longest there is for this rate, so few of them fill a page */
#define QUIET 480
#define QUIET_BEGINS 0xc4e4f3ff

/* How many whole frames are in so many bytes behind the header, more than `frames`, or less: before `base` they are those of a pause */
static int beyond(uint32_t bytes) { return bytes < base ? -(int)((base - bytes + QUIET - 1) / QUIET) : (int)((bytes - base) / (uint32_t)coder->frame); }
static uint32_t whole(uint32_t length)
{
	int n = mp3 ? beyond(length - HEAD) : 0;
	return mp3 && length > HEAD ? HEAD + base + (uint32_t)(n * (n < 0 ? QUIET : coder->frame)) : length;
}
static uint32_t secs_in(uint32_t bytes) { return mp3 ? (frames + (uint32_t)beyond(bytes)) * 3 / 125 : bytes / (REC_RATE * 2); } /* each has 24 ms */

static REC_BEGINS void put16(uint8_t *p, uint32_t v)
{
	p[0] = (uint8_t)v;
	p[1] = (uint8_t)(v >> 8);
}

static REC_BEGINS void put32(uint8_t *p, uint32_t v)
{
	put16(p, v);
	put16(p + 2, v >> 16);
}

/* The piece of the header that is to stand there. Until finalize() writes the real sizes: all there is, should it never come to that. For MP3 it is a
 * tag of the kind that such files have, with nothing in it, and the first frame, which is silent. At the end that one says how long the
 * recording is. Until then it names no length: players would believe a wrong one, and find it out by themselves otherwise. */
static REC_BEGINS void header(uint8_t *h, uint32_t at)
{
	memset(h, 0, notes_most);
	if (mp3) {
		uint32_t n = (uint32_t)coder->frame, size = HEAD - 10 - n;
		if (!at) {
			memcpy(h, "ID3\3", 4);
			h[8] = (uint8_t)(size >> 7); /* seven bits in each byte */
			h[9] = size & 127;
		}
		if (at + NOTES_MP3 == HEAD) {
			enc_info(coder, h + NOTES_MP3 - n, 0, 0);
			memset(h + NOTES_MP3 - n + 4, 0, n - 4);
		}
		return;
	}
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
	put32(h + 24, REC_RATE);
	put32(h + 28, REC_RATE * 2); /* byte rate, 16-bit mono */
	put16(h + 32, 2);           /* block align */
	put16(h + 34, 16);
	memcpy(h + 36, "JUNK", 4);  /* to be skipped */
	put32(h + 40, HEAD - 52);
}

/* Where unit n waits; row: how many lie there one behind the other, from it on */
static uint8_t *place(uint32_t n, uint32_t *row)
{
	const struct room *r = room;
	for (n = n % parts * unit; n >= r->bytes; r++)
		n -= r->bytes;
	*row = (r->bytes - n) / unit;
	return (uint8_t *)r->at + n;
}

/* As long as there is no room the microphone goes on with one buffer, and then fills that again and again. */
static void room_again(void)
{
	if (full_t && clock_ms() - full_t >= 64)
		missing = 1;
	full_t = 0;
}

static void listened(void);

/* Nothing more is heard */
static void hush(void)
{
	while (dirty)
		listened();
	adc_close();
	room_again();
}

/* So many bytes of an MP3 file are complete */
static void give(const uint8_t *from, uint32_t n)
{
	uint32_t row;
	while (n) {
		uint32_t k = unit - filled < n ? unit - filled : n;
		memcpy(place(taken, &row) + filled, from, k);
		from += k;
		n -= k;
		filled = (filled + k) % unit;
		taken += !filled;
	}
}

static void ready(int n)
{
	give(coder->out, (uint32_t)n);
	enc_taken(coder, n);
}

static void encode(void)
{
	ready(enc_add(coder, ring + next_out * ENC_LINES));
	next_out = next_out == 4 ? 0 : next_out + 1;
	samples -= ENC_LINES;
}

/* All that was heard gets into frames that are complete. The last sound is in them after two more. Only while nothing else waits */
static void flush(void)
{
	while (samples >= ENC_LINES)
		encode();
	if (samples) {
		memset(ring + next_out * ENC_LINES + samples, 0, (ENC_LINES - samples) * 2);
		samples = ENC_LINES;
		encode();
	}
	for (int i = 0; i < 2; i++)
		ready(enc_add(coder, 0));
	ready(enc_rest(coder));
}

static uint8_t loudest(const int16_t *x) /* of a buffer, 0..255 */
{
	int peak = 0;
	for (int i = 0; i < RAW / 4; i++) {
		int v = x[i] < 0 ? -x[i] : x[i];
		if (v > peak)
			peak = v;
	}
	return (uint8_t)(peak > 32767 ? 255 : peak >> 7);
}

/* The sample is the upper 16 bits of its word, signed: 0x0000 is silence, 0xffff is -1 (seen in the player's memory). First they move together.
 * The filter takes a sixth of them each time, so that whoever waits gets on in between; or all of them, if that is not often enough: the buffer
 * has to be free again before the other one is full. */
static void listened(void)
{
	int16_t *is = (int16_t *)(void *)raw[side];
	uint32_t now = clock_ms();
	if (!dirty) {
		came = now;
		if ((parts - (taken - written)) * unit < PART + filled) { /* the storage has been too slow */
			if (!full_t)
				full_t = not_0(came);
			return;
		}
		room_again();
		const volatile uint32_t *in = (volatile uint32_t *)raw[side];
		for (int i = 0; i < RAW / 4; i++)
			is[i] = (int16_t)(in[i] >> 16);
		peaks[1][pieces % sizeof(peaks[0])] = loudest(is);
		dirty = clean ? RAW / 4 / QUIET_LINES : 0;
	}
	while (dirty) {
		quiet(filter, is + RAW / 4 - dirty * QUIET_LINES);
		if (--dirty && now - looked < 8 && now - came < 20)
			return;
	}
	uint32_t row;
	int16_t *end = mp3 ? ring + RING : 0, *out = mp3 ? ring + (next_out * ENC_LINES + samples) % RING : (int16_t *)(void *)place(taken, &row);
	for (int i = 0; i < RAW / 4; i++) {
		*out++ = is[i];
		if (out == end)
			out = ring;
	}
	peaks[0][pieces++ % sizeof(peaks[0])] = loudest(is);
	adc_queue(raw[side], RAW);
	side = !side;
	if (mp3)
		samples += RAW / 4;
	else
		taken++;
}

/* The encoder works for a few ms each time, and the longer only if the next buffer would have no room otherwise */
static void take(void)
{
	uint32_t now = clock_ms();
	if (dirty || adc_done())
		listened();
	looked = now;
	for (int once = 1; samples >= ENC_LINES && (once || samples > RING - RAW / 4); once = 0)
		encode();
}

/* The same while something is written: a card may take half a second for it now and then */
static void take_and_glance(void)
{
	take();
	glance();
}

/* A recording cannot begin. Another program may come next, and then nothing of this one may be called any more. */
static int cannot(int e)
{
	feed_also = 0;
	hush();
	return err = e;
}

/* What was heard last has to be written yet, and that may take seconds. Meanwhile buttons are looked at: else Play, pressed again right after a
 * pause, would not go on. */
static void looks_on(void)
{
	glance_begins();
	feed_also = glance;
}

static void looks_off(void)
{
	feed_also = 0;
	glance_ends();
}

static int listen(void)
{
	side = dirty = 0;
	if (adc_open(REC_RATE, REC_AGAIN, REC_DGAIN) || adc_queue(raw[0], RAW) || adc_queue(raw[1], RAW)) {
		hush();
		return REC_NO_MIC;
	}
	came = clock_ms();
	feed_also = take;
	return 0;
}

/* What has been written may get lost with the power until f_sync() makes it safe. In the own storage each time is a change in the
 * block that has the folder, and after about 250 of them that is copied (chain.h). So: after 5 seconds, 11, 21, then every 44, and
 * from ten minutes on when it has become longer by a 14th. On a card, and when the battery is nearly empty, always every 44. */
static uint32_t distance(void)
{
	uint32_t first = rate * 4096 / 750, n = pcm_bytes < first ? first : pcm_bytes < 8 * first ? pcm_bytes : 8 * first;
	return own && pcm_bytes / 14 > n && (battery_now > 3 || battery_now & 1) ? pcm_bytes / 14 : n;
}

/* 1 = the card failed for a moment, but it is the one it was, and goes on. (The own storage closes when it fails.) FatFs does not tell of
 * every failure (sync_fs()). Afterwards it would refuse to close the recording, or start the card anew for the next file that is opened,
 * and no longer know the recording. So this comes before both. */
static int recovers(void) { return !own && disk_again() == 1; }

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
			return bw < bytes ? REC_FULL : 0;
		const FIL tried = *f;
		*f = was;
		if (recovers())
			f_again(f, &tried);
		if (!recovers())
			break;
	}
	return REC_NOT_TAKEN;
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
		if (!chain_sync(&fil)) {
			kept = pcm_bytes;
			due = distance();
			save_marks();
			return 0;
		}
		fil = was;
		if (!recovers())
			return REC_NOT_TAKEN;
	}
	due = pcm_bytes - kept + 1;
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
	uint32_t all = HEAD - 8 + pcm_bytes, last = pcm_bytes, n = 4;
	uint8_t *end = (uint8_t *)&last;
	int bad, tries = 2;
	chain_end(&fil);
	if (mp3) {
		last = whole(HEAD + pcm_bytes) - HEAD;
		n = (uint32_t)coder->frame;
		enc_info(coder, end = (uint8_t *)ring, frames + (uint32_t)beyond(last), last + n);
		if (base) /* not all frames have the same length */
			memcpy(end + coder->head, "Xing", 4);
	}
	do { /* the length first: should the power go now, the beginning must not tell of more than there is */
		bad = chain_sync(&fil) != FR_OK;
		bad |= (!mp3 && put(&fil, 4, &all, 4)) | put(&fil, HEAD - n, end, n);
		bad |= chain_sync(&fil) != FR_OK;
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
		err = REC_NOT_CLOSED; /* the file may be truncated or stale */
	else
		kept = pcm_bytes;
	finalized = !bad;
	active = 0;
	paused = 0;
	return bad ? REC_NOT_CLOSED : 0;
}

/* Where the sound waits for the storage, and the notes. page: where the own storage puts its pages together, so nothing else can lie there */
static REC_BEGINS void rooms(const void *page)
{
	room = (mp3 ? clean ? clean_mp3 : for_mp3 : clean ? clean_wav : for_wav) + (own && page == codec_mem);
	unit = mp3 ? KB : PART;
	parts = 0;
	for (const struct room *r = room; r->bytes; r++)
		parts += r->bytes / unit;
	many = MANY;
	notes = mp3 ? own_room + ENC_BYTES(1) : codec_place + PAGE;
	notes_most = mp3 ? NOTES_MP3 : NOTES;
}

REC_BEGINS int rec_start(const char *path, int kbps, int without, uint32_t bytes, uint32_t begin)
{
	active = paused = finalized = err = marks_lost = 0;
	taken = written = pieces = shown = full_t = filled = samples = base = frames = 0;
	missing = next_out = dirty = 0;
	portion_least = 0;
	pcm_bytes = kept = noted = in_marks = 0;
	mp3 = kbps;
	rate = REC_BYTES(kbps);
	due = distance();
	memset(peaks, 0, sizeof(peaks));
	most = MOST;
	if (bytes < most)
		most = bytes;
	own = store_of(path) == OWN;
	strcpy(marks, path);
	strcpy(marks + strlen(marks) - 3, "MRK");
	if (!most)
		return err = REC_FULL;
	codec_lend();
	clean = without;
	if (clean)
		quiet_open(filter);
	void *page = kbps || clean ? (void *)codec_mem : codec_place;
	rooms(page);
	if (kbps && !enc_open(coder, REC_RATE, 1, kbps))
		return err = REC_NOT_NOW;
	if (listen()) /* first of all: the storage may need a while for a new file */
		return err = REC_NO_MIC;
	/* Exclusive create: a lecture file is never overwritten, not even if next_num()
	 * raced or the caller passed a stale path. */
	FRESULT fr = f_open(&fil, path, FA_CREATE_NEW | FA_WRITE);
	if (fr != FR_OK)
		return cannot(fr == FR_EXIST ? REC_IS_THERE : fr == FR_DENIED ? REC_FULL /* no room for its entry */ : REC_NO_FILE);
	chain_begin(&fil, page, begin);
	for (uint32_t at = 0; at < HEAD && !err; at += notes_most) {
		header(notes, at);
		err = put(&fil, at, notes, notes_most);
	}
	if (err) {
		cannot(err);
		chain_end(&fil);
		if (f_close(&fil) == FR_OK && err == REC_FULL) /* full: no empty file for every try. (After an error another card may be in) */
			f_unlink(path);
		if (own)
			nand_lend(0);
		return err;
	}
	active = 1;
	return 0;
}

/* Writes what waits, as far as it lies in a row, and for the own storage up to where a page ends. For WAV that is every 16th part. There it stops, for only
 * then something can be made safe (or, if that is one of the last two pages of a block, the next time). */
static int write_some(void)
{
	uint32_t row, n = taken - written, fits = 1, t0;
	const void *from = place(written, &row);
	while (fits < MANY && (fits * unit - nand_room()) % PAGE)
		fits++;
	if (n > row)
		n = row;
	if (!own)
		fits = many;
	if (n > fits)
		n = fits;
	t0 = clock_ms();
	int e = add(from, n * unit);
	many = portion(n, clock_ms() - t0, MANY, 250);
	written += n;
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
	uint32_t row;
	looks_on();
	hush();
	int rest = write_rest();
	if (mp3 && !rest && !paused && pieces) { /* else nothing was heard at all */
		flush();
		rest = write_rest();
	}
	if (filled && !rest)
		rest = add(place(taken, &row), filled);
	err = e ? e : rest;
	finalize();
	looks_off();
	return err;
}

int rec_pump(void)
{
	int e = 0;
	if (!active)
		return REC_NOT_NOW;
	if (paused) /* the file stays open, the timer stays frozen */
		return 0;
	if (pcm_bytes > most) /* stop before the 32-bit RIFF field would wrap */
		return end(most == MOST ? REC_TOO_LONG : REC_FULL);
	take();
	if (clock_ms() - came > 1000)
		return end(REC_MIC_LOST);
	if ((taken - written) * unit >= 2 * PART) { /* two at a time: the card likes few, large writes */
		glance_begins();
		feed_also = take_and_glance;
		/* one of them at a time: on a slow card each takes about as long as a button may have to wait */
		e = pcm_bytes - kept >= due && !(own && nand_room()) ? save() : write_some();
		feed_also = take;
		glance_ends();
	}
	if (e)
		return end(e);
	/* A picture takes time that a slow storage needs. So there is none while something waits for that, or two a second, and none at
	 * all when half of the room is used up: nothing that was heard may be lost for it. When something is, the picture need not stand still. */
	uint32_t fresh = pieces - shown, waits = taken - written;
	if (!fresh || (waits * unit >= 2 * PART && (fresh < 8 || (waits > parts / 2 && !missing))))
		return 0;
	shown = pieces;
	return 1;
}

/* What waits for a complete page of the own storage gets silence behind it, a third of a second at most (or two), and 0.8 for MP3: a page that is
 * written twice would mean a copy of its block later on, while something is heard again. For MP3 a card gets some, too, up to a whole unit. */
int rec_pause(void (*shows)(void))
{
	if (!active || paused)
		return REC_NOT_NOW;
	looks_on();
	hush();
	shows();
	int e = write_rest();
	uint32_t row, n;
	if (!mp3) {
		const void *silence = memset(place(taken, &row), 0, PART);
		while (!e && own && (n = nand_room()) != 0)
			e = add(silence, n < PART ? n : PART);
	} else if (!e) {
		flush();
		n = taken * unit + filled;
		frames += (uint32_t)beyond(n);
		base = n;
		n = taken + (filled > 0);
		memset(ring, 0, QUIET);
		*(uint32_t *)(void *)ring = QUIET_BEGINS;
		while (!e && ((int32_t)(written - n) < 0 || (own && nand_room()))) {
			give((uint8_t *)ring, QUIET);
			frames++;
			base += QUIET;
			e = write_rest();
		}
	}
	if (!e)
		e = save();
	if (e) /* it just stopped accepting data: better an honest end than a pause on a file that cannot be finished */
		return end(e);
	looks_off();
	paused = 1;
	return 0;
}

int rec_resume(void)
{
	if (!active || !paused)
		return REC_NOT_NOW;
	if (listen())
		return REC_TRY_AGAIN; /* the file stays open and paused */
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
	looks_off();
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
	int fits = active && noted + n <= notes_most;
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
int rec_missing(void) { return missing; }
uint32_t rec_bytes(void) { return pcm_bytes; }
uint32_t rec_heard(void) { return pieces; }
uint8_t rec_level(uint32_t n, int all) { return peaks[all][n % sizeof(peaks[0])]; }
uint32_t rec_secs(void) { return secs_in(pcm_bytes + (active ? (taken - written) * unit + filled : 0)); }
uint32_t rec_kept_secs(void) { return secs_in(kept); }
