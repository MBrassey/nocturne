/* Films as files: AVI, as cameras and converters make it, and AMV of the small players: the same without lengths, without a
 * list of what is where, and with a kind of sound of its own. Only videos.c includes this.
 *
 * Pictures and sound lie in the file as chunks: a name of four letters, a length, the contents. How far the sound is ahead of the
 * pictures is up to whoever made the file, so each of the two is followed on its own, by a FIL of its own, too: going back takes
 * long in a large file. What the pictures bring into memory with them, the sound takes from there. */
#ifndef A02_AVI_H
#define A02_AVI_H
#include "codec.h"
#include "audio.h"
#include "diskio.h"
#include "film_head.h"

static FIL file[3]; /* for PICTURE, SOUND and the list */
static int failed;  /* reading did */

/* On the way to a place in a file FatFs reads where each of its clusters is, from where it stands, or from the beginning if the place
 * lies before that: in a long film this can take seconds. So it leaves marks on the way: how it stood in each part of the file. */
#define MARKS 64
static struct { uint32_t at, cluster; } mark[MARKS];

static int seek(FIL *f, uint32_t at)
{
	uint32_t part = film.size / MARKS + 1, i = at / part, next;
	if (at > f_size(f)) /* a shorter one of this name lies there now: FatFs would stay at its end */
		return 0;
	while (i && (!mark[i].cluster || mark[i].at > at))
		i--;
	if (f->fptr > at || f->fptr < mark[i].at)
		f->fptr = mark[i].at, f->clust = mark[i].cluster;
	do {
		next = ((uint32_t)f->fptr / part + 1) * part;
		if (f_lseek(f, next < at ? next : at) != FR_OK)
			return 0;
		i = (uint32_t)f->fptr / part;
		if (!mark[i].cluster)
			mark[i].at = (uint32_t)f->fptr, mark[i].cluster = f->clust;
	} while (next < at);
	return 1;
}

/* Whole sectors. FatFs has a command to the storage for each cluster; here those that lie side by side come with one. */
static uint32_t get(int who, uint32_t at, uint8_t *to, uint32_t n)
{
	FIL *f = &file[who];
	const FATFS *fs = f->obj.fs;
	uint32_t there = at >= film.size ? 0 : film.size - at < n ? film.size - at : n, end = at + there;
	for (uint32_t run; at < end && !failed; at += run, to += run) {
		if (!seek(f, at + 1)) {
			failed = 1;
			break;
		}
		uint32_t cluster = fs->csize * fs->ssize, skip = at % cluster, first = f->clust;
		for (run = cluster - skip; run < end - at && seek(f, at + run + 1) && f->clust == first + (skip + run) / cluster;)
			run += cluster;
		if (run > end - at)
			run = end - at;
		failed = disk_read(fs->pdrv, to, fs->database + (first - 2) * fs->csize + skip / fs->ssize, (run + fs->ssize - 1) / fs->ssize) != RES_OK;
	}
	return failed ? 0 : there;
}

/* The part of the file that is in memory, for the pictures: `held` bytes from `begins` on. Behind it there are only zeros. */
#define WINDOW 18432
#define READ 1024  /* so many at a time: whole sectors of either storage, to an even address, go straight there */
#define BLOCK 4096 /* and not less than this for one command, if there is room */
_Static_assert(WINDOW + BLOCK_MOST <= CODEC_MEM && WINDOW % READ == 0, "size");
static uint8_t *const mem = (uint8_t *)codec_mem;
static uint32_t begins, held;

/* The built-in storage loads a page of its flash anew for any part of it, which takes as long as for all of it. So a reading ends
 * where a page does, and the next one brings a whole page. n: there is room for that; least: so much is wanted now */
#define FLASH_PAGE 16384
static uint32_t to_page_end(int who, uint32_t at, uint32_t n, uint32_t least)
{
	FIL *f = &file[who];
	const FATFS *fs = f->obj.fs;
	if (at >= film.size || !seek(f, at + 1))
		return n;
	uint32_t from = (uint32_t)(fs->database + (LBA_t)(f->clust - 2) * fs->csize) * (fs->ssize / 512) + at % (fs->csize * fs->ssize) / 512;
	uint32_t past = (from + n / 512 - (fs->pdrv == OWN ? nand_block(0) : 0)) * 512 % FLASH_PAGE & ~(READ - 1u);
	return n < past + least ? n : n - past;
}

/* Brings n bytes from `at` on there, or as many as the file has and there is room for: held - (what it returns - mem), 0 if reading
 * failed. Behind them are 64 zeros. WINDOW stands for 1 KB at least, and more as it is read best. */
static uint8_t *window(int who, uint32_t at, uint32_t n)
{
	uint32_t skip = at - begins;
	int best = n == WINDOW;
	if (skip > held) {
		begins = at & ~(READ - 1u);
		skip = at - begins;
		held = 0;
	}
	if (skip + n > held) {
		uint32_t gone = (skip < held ? skip : held) & ~3u;
		memmove(mem, mem + gone, held -= gone);
		begins += gone;
		skip -= gone;
		n = skip + n - held + READ - 1;
		if (n < BLOCK)
			n = BLOCK;
		if (n > WINDOW - held)
			n = WINDOW - held;
		n &= ~(READ - 1u);
		if (best)
			n = to_page_end(who, begins + held, n, skip + READ > held ? skip + READ - held : 0);
		held += get(who, begins + held, mem + held, n);
		if (held < skip)
			held = skip;
		memset(mem + held, 0, 64);
	}
	return mem + skip;
}

static int in_memory(uint32_t at, uint32_t n) { return at - begins <= held && n <= held - (at - begins); }

/* A few bytes of the file. For the pictures the window goes there: more of it will be needed. The others get the block they are
 * in, which is the most that is read for one command to the card where the sound lies far from its pictures. */
#define PIECES 5 /* of sound, on their way to the output (videos.c). The memory of one more is this block's */
_Static_assert(PIECES * AUDIO_BYTES + BLOCK <= SHARED_BUF + MORE_BUF, "size");
static uint8_t *const block = more_buf + MORE_BUF - BLOCK;
static uint32_t block_at = 1; /* 1 = none */
static const uint8_t *look(int who, uint32_t at, uint32_t n)
{
	uint32_t skip = at % BLOCK;
	if (who == PICTURE || in_memory(at, n))
		return window(who, at, in_memory(at, n) ? n : WINDOW);
	if (block_at == at - skip && skip + n <= BLOCK)
		return block + skip;
	memset(block, 0, BLOCK);
	if (skip + n > BLOCK) { /* it ends in the next one */
		block_at = 1;
		get(who, at & ~(READ - 1u), block, 2 * READ);
		return block + at % READ;
	}
	get(who, block_at = at - skip, block, BLOCK);
	return block + skip;
}

/* How much a chunk counts */
static uint32_t amount(int kind, const uint8_t *p, uint32_t size)
{
	uint32_t most = size < 8 ? 0 : 2 * (size - 8);
	return kind == PICTURE ? 1 : !film.amv ? size : le32(p + 12) < most ? le32(p + 12) : most;
}

/* What to do next in the file is looked for this long at a time, in ms: whatever is in there, the keys are to be answered, and what
 * is in memory is to be drawn and heard. */
#define A_MOMENT 10

/* The file is damaged here, or this is just somewhere in it: looks for the next chunk of these kinds (bits) that is followed by
 * another. 0 = not found in so many ms: s is where it goes on */
static int find(int who, struct spot *s, int kinds, uint32_t most)
{
	for (uint32_t t = clock_ms(); s->at < film.size - 8 && !failed; s->at++) {
		if (!(s->at & 1023) && clock_ms() - t > most)
			break;
		const uint8_t *p = look(who, s->at, 8);
		if ((p[2] != 'd' && p[2] != 'w') || !(kinds >> kind(p) & 1))
			continue;
		uint32_t next = behind(s->at, le32(p + 4));
		if (next > s->at && (next < film.size ? kind(look(HOLDER, next, 4)) != DAMAGE : next - film.size < 2))
			return 1;
	}
	return 0;
}

/* Two go through the file, one for the pictures and one for the sound. */
static struct walk {
	struct spot here, to; /* before what it has found, and behind it */
	uint32_t data, size;  /* that */
	int lost;             /* `to` is just somewhere in the file */
} walk[2];

static uint32_t listed; /* the entry in the list of the chunk that the pictures are at, as far as one can tell by counting */

static int at_end(int who) { return walk[who].to.at >= film.size - 8; } /* no sum: a damaged list may lead anywhere below 4 GB */

/* Goes on to the next picture, or to the next sound. 0 = there is none, or it was not found in so many ms. most = 0: only as far as
 * the file is in memory */
static int next(int who, uint32_t most)
{
	struct walk *w = &walk[who];
	struct spot *s = &w->to;
	for (uint32_t t = clock_ms(); s->at < film.size && !failed && clock_ms() - t <= most && (most || in_memory(s->at, 16));) {
		const uint8_t *p = look(who, s->at, 16);
		int k = kind(p);
		uint32_t size = le32(p + 4);
		if (w->lost || k == DAMAGE || size > film.size - s->at) {
			s->at += !w->lost;
			w->lost = !find(who, s, 1 << PICTURE | 1 << SOUND, most);
			if (w->lost)
				break;
		} else if (k == HOLDER) {
			s->at += 12;
		} else {
			struct spot from = *s;
			listed += who == PICTURE;
			if (k <= SOUND)
				s->n[k] += amount(k, p, size);
			s->at = behind(s->at, size);
			if (k == who) {
				w->here = from;
				w->data = from.at + 8;
				w->size = size;
				return 1;
			}
		}
	}
	return 0;
}

/* ---- time, in ms ---- */
static uint32_t sound_ms(uint32_t n) { return ratio(n / film.block * film.samples, 1000, film.hz); }
static uint32_t sound_at(uint32_t ms) { return ratio(ms, film.hz, 1000) / film.samples * film.block; }

static uint32_t length_ms(void) { return length_at(&walk[PICTURE].to); }

static void hear(void);

/* An entry of the list. The window goes there: what is in it is not where the pictures are wanted. */
#define LISTS_AT_ONCE 4096
static const uint8_t *entry(uint32_t i)
{
	uint32_t at = film.list + 16 * i, skip = at % LISTS_AT_ONCE;
	hear();
	return window(2, at - skip, LISTS_AT_ONCE + 16) + skip;
}
static uint32_t place_of(uint32_t i) { return le32(entry(i) + 8) + film.base; }

/* By the list: to the picture, or the sound, before which there are n. 0 = it does not say: s is at its end, if there is one */
static int look_up(struct spot *s, int k, uint32_t n)
{
	uint32_t from = listed, to = listed, t = clock_ms();
	int back = s->n[k] > n;
	if (from >= film.entries || place_of(from) != s->at)
		from = 0, to = film.entries;
	while (from < to) {
		uint32_t half = (from + to) / 2;
		if (place_of(half) < s->at)
			from = half + 1;
		else
			to = half;
	}
	if (back && to && to == film.entries && behind(place_of(to - 1), le32(entry(to - 1) + 12)) != s->at)
		return 0; /* it has ended long before this place */
	while (!failed && (back ? to-- : to < film.entries)) {
		if (clock_ms() - t > 1000) { /* no list for a film */
			film.entries = 0;
			break;
		}
		const uint8_t *p = entry(to);
		int what = kind(p);
		uint32_t size = what == PICTURE ? 1 : le32(p + 12);
		if (back && what <= SOUND)
			s->n[what] -= size < s->n[what] ? size : s->n[what];
		s->at = le32(p + 8) + film.base;
		if (what == k && (back ? s->n[k] <= n : s->n[k] + size > n)) {
			listed = to;
			if (kind(look(k, s->at, 16)) != k) /* it is wrong */
				film.entries = 0;
			return film.entries != 0;
		}
		if (!back) {
			if (what <= SOUND)
				s->n[what] += size;
			to++;
		}
	}
	return 0;
}

/* How far the sound is ahead of the pictures in this file: the mean of its first chunks, as that differs by up to what one of them lasts */
WITH_FILM static int32_t measured(void)
{
	struct walk *w = &walk[film.by];
	int32_t sum = 0, n = 0;
	w->to = film.first, w->lost = 0;
	for (uint32_t t = clock_ms(); n < 8 && clock_ms() - t < 200 && next(film.by, 100);)
		if (film.by == PICTURE || w->here.n[PICTURE]) /* some files begin with more sound */
			sum += (int32_t)(sound_ms(w->here.n[SOUND]) - picture_ms(w->here.n[PICTURE])), n++;
	return n ? sum / n : 0;
}

/* Without a list: about as far as the time says, between here and the beginning or the end. s: before a chunk of the kind film.by.
 * Returns whether it is before one again. */
static int leap(struct spot *s, uint32_t ms)
{
	uint32_t now = picture_ms(s->n[PICTURE]), end = length_ms(), first = ratio(ms, film.rate, film.scale);
	int32_t least = 1 << 30;
	if (ms > now && end > now)
		s->at += (uint32_t)((float)(film.size - s->at) * (float)(ms - now) / (float)(end - now));
	else if (now)
		s->at = film.first.at + (uint32_t)((float)(s->at - film.first.at) * (float)ms / (float)now);
	if (!film.ahead)
		film.ahead = measured();
	/* Which picture this is can only be guessed. So it is the one of the next that has the beginning of a block of sound beside it; some
	 * blocks last seconds. */
	for (uint32_t i = 0; i < 500 && least > 1 && (least > 50 || picture_ms(i) < 300); i++) {
		int32_t t = (int32_t)picture_ms(first + i) + film.ahead;
		uint32_t sound = sound_at(t > 0 ? (uint32_t)t : 0);
		t -= (int32_t)sound_ms(sound);
		if (t < least)
			least = t, s->n[PICTURE] = first + i, s->n[SOUND] = sound;
	}
	if (s->at > film.first.at)
		return find(PICTURE, s, 1 << film.by, 500);
	*s = film.first;
	return 1;
}

/* ---- sound ---- */
#define RING (2 * INBUF) /* sound that waits to be decoded, round and round: half of it in song_in, half here */
static uint8_t more_in[INBUF];
static uint32_t put, taken;    /* how many bytes went in and out */
static uint32_t rest, rest_at; /* of the chunk in work: what is still in the file */
static uint32_t made;          /* samples decoded, from the beginning of the film on */
static int gone;               /* so far without sound: what comes next begins there, what is before that is not wanted */
static uint32_t far;           /* the next sound was looked for until then, and not found; 0 = it was */
static uint32_t patience;      /* 0, or so long it may be looked for */
static int no_more;            /* there is, in the file */
static uint32_t left;          /* ADPCM: samples until the next block */
static int brim;               /* as much as there is room for is wanted: something will take long */

#define A_PIECE ratio(PIECE, film.block, film.samples) /* bytes of the film for a piece */

static uint8_t *ring(uint32_t i) { return (i & INBUF ? more_in : song_in) + i % INBUF; }

/* Takes on what is left of the chunk in work, which goes on there: as much as can be had at once, and as there is room for */
static void take_rest(uint32_t room)
{
	uint32_t n = rest, there = in_memory(rest_at, 1) ? begins + held - rest_at : BLOCK - rest_at % BLOCK;
	if (n > room)
		n = room;
	if (n > INBUF - put % INBUF)
		n = INBUF - put % INBUF;
	if (n > there)
		n = there;
	memcpy(ring(put), look(SOUND, rest_at, 1), n);
	rest -= n;
	rest_at += n;
	put += n;
}

/* The next chunk of sound has been found: how much of it is wanted */
static void take_chunk(const struct walk *w)
{
	uint32_t before = w->here.n[SOUND], skip = 0, from = gone ? made / film.samples * film.block : 0;
	far = 0;
	rest = w->size;
	rest_at = w->data;
	if (!film.amv) {
		if (from > before)
			skip = from - before < rest ? from - before : rest;
		rest_at += skip;
		rest = (rest - skip) / film.block * film.block;
	} else if (rest < 8 || from >= w->to.n[SOUND]) {
		rest = 0;
	} else { /* the head goes with it, its length put right */
		uint32_t many = w->to.n[SOUND] - before;
		const uint8_t *p = look(SOUND, rest_at, 8);
		for (int i = 0; i < 8; i++)
			*ring(put++) = i < 4 ? p[i] : (uint8_t)(many >> 8 * (i - 4));
		rest_at += 8;
		rest = (many + 1) / 2;
	}
	if (gone && rest)
		made = (before + skip) / film.block * film.samples, gone = 0;
}

/* Reads sound on. Unless there is little left, only what the pictures have brought with them. Films may have none for a while, or
 * for the rest of their time: when it has run out it is looked for a moment now and then, and so many pictures ahead at most. */
#define PICTURES_AHEAD 500
static void hear(void)
{
	struct walk *w = &walk[SOUND];
	uint32_t t = clock_ms(), most = patience ? patience : gone ? A_MOMENT : 4 * A_MOMENT;
	while (!no_more && !failed && clock_ms() - t <= most) {
		uint32_t room = RING - (put - taken), at = rest ? rest_at : w->to.at;
		int enough = !brim && (at >= begins || patience) && (room < RING / 2 || RING - room > sound_at(60) + A_PIECE);
		if (room < 16 || (enough && !in_memory(at, 16)))
			return;
		if (rest) {
			take_rest(room);
		} else if (far && gone && (clock_ms() - far < 3 * A_MOMENT || w->to.n[PICTURE] > walk[PICTURE].to.n[PICTURE] + PICTURES_AHEAD)) {
			return;
		} else if (!film.bits || !next(SOUND, enough ? 0 : most)) {
			no_more = !film.bits || at_end(SOUND);
			if (!enough || no_more)
				far = not_0(clock_ms());
			return;
		} else {
			take_chunk(w);
		}
	}
}

#define A_FEW 30 /* pictures that may be gone past on the way */
/* Both go to where the film is at this time. */
static void go(uint32_t ms)
{
	struct spot s = walk[PICTURE].to, from = walk[film.by].here;
	uint32_t first, n = ratio(ms, film.rate, film.scale);
	int found = 1;
	no_more = 1; /* for hear(), until this is done */
	if (n < s.n[PICTURE] / 2) /* nearer to the beginning */
		s = film.first, listed = 0;
	if (!look_up(&s, PICTURE, n)) { /* from a place that is known, and near, the pictures are counted */
		s = n < A_FEW ? film.first : walk[PICTURE].here;
		if (n + 2 - s.n[PICTURE] > A_FEW) /* 2: it may be the next one already */
			s = from, found = leap(&s, ms);
	}
	walk[PICTURE].to = walk[PICTURE].here = s;
	first = listed;
	if (film.entries && !look_up(&s, SOUND, sound_at(ms)) && !film.entries) /* it is wrong: the sound is looked for beside the picture */
		s = walk[PICTURE].to;
	listed = first;
	walk[SOUND].to = walk[SOUND].here = s;
	walk[PICTURE].lost = walk[SOUND].lost = !found;
	put = taken = rest = left = 0;
	no_more = far = 0;
	made = ratio(ms, film.hz, 1000);
	gone = 1;
	patience = 200;
	hear();
	patience = 0;
}

/* ADPCM: each number of 4 bits says how far it goes up or down, in steps that grow and shrink with it. */
static struct { int value, index; } ear[2];
static int16_t step[89];

static void make_steps(void)
{
	static const uint32_t more[3] = { 0x3c8a6687, 0xe64add69, 0x0023d269 }; /* those that are a tenth and one more above the one before */
	for (int i = 0, v = 7; i < 89; i++) {
		step[i] = (int16_t)(v > 32767 ? 32767 : v);
		v += v / 10 + (int)(more[i / 32] >> i % 32 & 1);
	}
}

static int16_t moved(int c, int code)
{
	int size = code & 7, s = step[ear[c].index], d;
	if (film.amv)
		d = (2 * size + 1) * s >> 3;
	else /* the same, but each part is rounded, as the standard has it */
		d = (s >> 3) + (size & 1 ? s >> 2 : 0) + (size & 2 ? s >> 1 : 0) + (size & 4 ? s : 0);
	int v = ear[c].value + (code & 8 ? -d : d), i = ear[c].index + (size < 4 ? -1 : 2 * size - 6);
	ear[c].index = i < 0 ? 0 : i > 88 ? 88 : i;
	return (int16_t)(ear[c].value = v > 32767 ? 32767 : v < -32768 ? -32768 : v);
}

static int byte(void) { return *ring(taken++); }

/* The next samples go to p, and each of these says how many. One that is not packed: */
static inline int plain(int16_t *p, int sides)
{
	for (int c = 0; c < sides; c++) {
		int low = film.bits > 8 ? byte() : 0;
		p[c] = (int16_t)((byte() ^ (film.bits > 8 ? 0 : 128)) << 8 | low);
	}
	return 1;
}

/* The head of a block, which has the first one. In AMV files it has none, but says how many follow: */
static inline int block_head(int16_t *p, int sides)
{
	for (int c = 0; c < sides; c++) {
		int low = byte();
		p[c] = (int16_t)(ear[c].value = (int16_t)(byte() << 8 | low));
		ear[c].index = byte() % 89;
		taken++;
	}
	if (!film.amv) {
		left = film.samples - 1;
		return 1;
	}
	for (int i = 0; i < 32; i += 8)
		left |= (uint32_t)byte() << i;
	return 0;
}

/* Two out of a byte, or one if that is the last of its block: */
static inline int packed_amv(int16_t *p)
{
	int b = byte();
	p[0] = moved(0, b >> 4);
	left--;
	if (!left)
		return 1;
	p[2] = moved(0, b & 15);
	left--;
	return 2;
}

/* Eight, for each side out of four bytes: */
static inline int packed(int16_t *p, int sides)
{
	for (int c = 0; c < sides; c++)
		for (int i = 0; i < 16; i += 4) {
			int b = byte();
			p[i + c] = moved(c, b & 15);
			p[i + 2 + c] = moved(c, b >> 4);
		}
	left -= 8;
	return 8;
}

/* A piece from the ring, for both sides. Returns how many samples: PIECE - 8 or fewer if there were no more */
static int decode(int16_t *to)
{
	int n = 0, sides = (int)film.channels;
	while (n <= PIECE - 8) {
		uint32_t there = put - taken;
		int16_t *p = to + 2 * n;
		if (film.bits != 4) {
			if (there < film.block || !film.bits)
				break;
			n += plain(p, sides);
		} else if (!left) {
			if (there < 8)
				break;
			n += block_head(p, sides);
		} else if (film.amv) {
			if (!there)
				break;
			n += packed_amv(p);
		} else {
			if (there < 4 * film.channels)
				break;
			n += packed(p, sides);
		}
	}
	if (sides == 1)
		for (int i = 0; i < n; i++)
			to[2 * i + 1] = to[2 * i];
	return n;
}

/* The sound: what can be played, and how fast the output has to be for it. */
static void sound_is(const uint8_t *d)
{
	uint32_t f = le16(d), best = ~0u;
	film.channels = d[2];
	film.hz = le32(d + 4);
	film.block = le16(d + 12);
	film.bits = d[14];
	film.samples = 1;
	if (film.amv) {
		film.bits = 4, film.block = film.channels = 1;
	} else if (f == 1 && (film.bits == 8 || film.bits == 16)) {
		film.block = film.channels * film.bits / 8;
	} else if (f == 0x11 && film.bits == 4 && film.channels && film.block >= 8 * film.channels && !(film.block % (4 * film.channels))) {
		film.samples = (film.block / film.channels - 4) * 2 + 1;
	} else {
		film.bits = 0;
	}
	for (uint32_t i = 6; i < 50; i++) { /* the nearest that the output knows */
		uint32_t hz = (i & 1 ? 176400 : 192000) / (i / 2), off = hz > film.hz ? hz - film.hz : film.hz - hz;
		if (audio_divider(hz) && off < best)
			best = off, film.out = hz;
	}
	if (film.channels < 1 || film.channels > 2 || best > film.hz / 32)
		film.bits = 0;
}

/* Behind pictures and sound may be the list of them. */
static void film_list(void)
{
	uint32_t at = film.first.at - 12, size = le32(look(PICTURE, at, 8) + 4);
	at = behind(at, size);
	for (int i = 0; i < 4 && size && at > film.first.at && at < film.size; i++) {
		const uint8_t *p = look(PICTURE, at, 24);
		size = le32(p + 4);
		if (named(p, "idx1")) {
			film.list = at + 8;
			film.entries = (size < film.size - film.list ? size : film.size - film.list) / 16;
			uint32_t to = le32(p + 16); /* its places count from the word "movi", or are those in the file */
			film.base = to > film.first.at && kind(look(PICTURE, to, 4)) != DAMAGE ? 0 : film.first.at - 4;
			break;
		}
		at = behind(at, size);
	}
}
#endif
