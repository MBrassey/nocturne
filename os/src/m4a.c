/* MPEG-4 files with AAC inside (.m4a, and the sound of .mp4). They are made of boxes within boxes. The sound lies in chunks of
 * some blocks each, not always one after the other: pictures or text may be in between. Tables tell where each begins and how many
 * blocks it has; where a block in it ends, decoding shows. The tables can be long, so they are read a little ahead, while song_file
 * goes on with the sound. How long each block is they say, too: that is only looked up to begin in the middle, and when a block
 * cannot be decoded. */
#include <string.h>
#include "codec.h"
#include "bits.h"
#include "aac.h"
#include "player.h"
#pragma GCC diagnostic ignored "-Wmultichar"

#define CHUNKS 16

static struct {
	FIL runs_file, places_file, sizes_file; /* each goes only forward: back, all of a long file's clusters would be counted again */
	uint32_t place[CHUNKS], blocks[CHUNKS]; /* the next chunks: numbers `taken` to `ready` of those read, going round */
	uint32_t taken, ready;
	uint32_t left; /* blocks to come from the chunk being played */
	uint32_t block;   /* the number of the next one, counted from the beginning of the song */
	int look;         /* where that is has to be looked up, */
	uint32_t damaged; /* for so many in a row could not be decoded. 0 = to begin there */
	int lost;         /* reading the tables failed */
	/* where the tables are, and how many entries they have */
	uint32_t places, chunks, wide;    /* of chunks; bytes of each entry */
	uint32_t runs, nruns;             /* of runs of chunks that have the same number of blocks */
	uint32_t sizes, nsizes, all_same; /* of blocks; not 0 = all have this size and there is no table */
	/* what comes next in them */
	uint32_t chunk, run, first, from, until, each; /* from chunk `from`, which begins with block `first`, until `until`: `each` blocks in each */
} m;

/* n bytes at a place in the file. After a failure the card is started anew, and open files are lost: the player opens the song
 * again. Not here, for this may run while the card is being started. */
static int look(FIL *f, uint32_t at, void *to, uint32_t n)
{
	UINT br;
	for (int again = 0; again < 2; again++, *f = song_file)
		if (f_lseek(f, at) == FR_OK && f_read(f, to, n, &br) == FR_OK)
			return br == n;
	m.lost = 1;
	return 0;
}

/* ---------- which chunks come next ---------- */

/* The next run, from its entry and what follows it. 0 = it makes no sense: there are no more then */
static int next_run(const uint8_t *b)
{
	m.first += (m.until - m.from) * m.each;
	m.from = m.until;
	m.each = be32(b + 4);
	m.until = ++m.run == m.nruns ? m.chunks : be32(b + 12) - 1;
	if (m.until <= m.chunks)
		return 1;
	m.until = m.from;
	m.run = m.nruns;
	return 0;
}

/* Goes to the next chunk once one is used up. If it is not in memory, song.jump says where; if not even that is known yet,
 * m.left stays 0. */
static void onward(void)
{
	while (!m.left && !song.jump) {
		if (m.taken == m.ready) {
			if (m.chunk >= m.chunks)
				song.jump = song.end;
			return;
		}
		uint32_t to = m.place[m.taken % CHUNKS], from = song.pos - song.fill;
		m.left = m.blocks[m.taken++ % CHUNKS];
		if (to >= from && to <= song.pos)
			song_used(to - from);
		else
			song.jump = to;
	}
}

/* Reads on in the tables. If they make no sense, they end there. 0 = reading failed */
static int read_on(void)
{
	uint8_t b[8 * CHUNKS / 2];
	uint32_t n = m.chunks - m.chunk;
	if (n > CHUNKS / 2)
		n = CHUNKS / 2;
	if (n && m.ready - m.taken < CHUNKS - n) { /* the one being played stays */
		int ok = look(&m.places_file, m.places + m.chunk * m.wide, b, n * m.wide);
		for (uint32_t i = 0; i < n && ok; i++) {
			ok = m.wide == 4 || !be32(b + 8 * i); /* what lies beyond 4 GB is left out */
			while (ok && m.chunk >= m.until) {
				uint8_t r[16];
				ok = m.run < m.nruns && look(&m.runs_file, m.runs + 12 * m.run, r, m.run + 1 < m.nruns ? 16 : 12) && next_run(r);
			}
			if (ok) {
				m.place[m.ready % CHUNKS] = be32(b + (i + 1) * m.wide - 4);
				m.blocks[m.ready % CHUNKS] = m.each;
				m.chunk++;
				m.ready++;
			}
		}
		if (m.lost)
			return 0;
		if (!ok)
			m.chunks = m.chunk;
	}
	onward();
	return 1;
}

static int m4a_whole(void) { return m.left && !m.look && !song.jump && (song.fill >= AAC_MOST || song.pos >= song.end); }

static int m4a_frame(int16_t *to)
{
	if (!m.left || m.look || song.jump)
		return -1;
	if (song.fill < AAC_MOST && song.pos < song.end)
		return 0;
	uint32_t n = aac_block(to, song.fill < AAC_MOST ? song.fill : AAC_MOST);
	if (!n) {
		m.look = 1;
		m.damaged++;
		return -1;
	}
	m.left--;
	m.block++;
	m.damaged = 0;
	song_used(n);
	onward();
	return AAC_BLOCK;
}

/* Where the next block is: behind those before it in its chunk. song.end = not known */
static uint32_t place(void)
{
	uint32_t i = (m.taken - 1) % CHUNKS, at = m.place[i], n = m.blocks[i] - m.left, block = m.block - n;
	if (m.all_same)
		return at + n * m.all_same;
	while (n) {
		uint32_t k = n < INBUF / 4 ? n : INBUF / 4;
		if (block + k > m.nsizes || !look(&m.sizes_file, m.sizes + 4 * block, song_in, 4 * k))
			return song.end;
		for (uint32_t j = 0; j < k; j++)
			at += be32(song_in + 4 * j);
		block += k;
		n -= k;
	}
	return at;
}

/* Finds the chunk with that block, which is the next one then: 0 = there is none */
static int go_to(uint32_t want)
{
	uint32_t have = 0, used = 0, n;
	m.taken = m.ready = m.left = song.jump = 0;
	aac_silence();
	if (want < m.first)
		m.run = m.first = m.from = m.until = 0;
	while (m.until <= m.from || (m.run < m.nruns && want - m.first >= (uint64_t)(m.until - m.from) * m.each)) { /* the run it is in, */
		if (m.run == m.nruns)
			return 0;
		if (used + 16 > have) { /* a film has a hundred thousand of them: many at a time */
			have = 12 * (m.nruns - m.run);
			have = have < INBUF ? have : INBUF;
			used = 0;
			if (!look(&m.runs_file, m.runs + 12 * m.run, song_in, have))
				return 0;
		}
		if (!next_run(song_in + used))
			return 0;
		used += 12;
	}
	n = m.each ? (want - m.first) / m.each : 0; /* the chunk, */
	if (n >= m.until - m.from)
		n = m.until - m.from - 1;
	m.chunk = m.from + n;
	uint32_t block = m.first + n * m.each;
	m.left = 1; /* no steps yet */
	if (!read_on() || !m.ready || !m.blocks[0])
		return 0;
	m.taken = 1;
	n = want - block; /* and how far into it */
	if (n >= m.blocks[0])
		n = m.blocks[0] - 1;
	m.left = m.blocks[0] - n;
	m.block = block + n;
	uint64_t before = (uint64_t)m.block * AAC_BLOCK; /* the time is always exact */
	song.base = (uint32_t)(before / song.hz);
	song.played = (uint32_t)(before % song.hz);
	return 1;
}

static uint32_t m4a_find(uint32_t t)
{
	m.block = (uint32_t)((uint64_t)t * song.hz / AAC_BLOCK);
	m.look = 1;
	m.damaged = 0;
	return song.start; /* m4a_more() knows better */
}

static int m4a_more(void)
{
	int ok = 1;
	m.lost = 0;
	if (m.damaged > 100) { /* there is no sound to be found */
		m.look = m.left = 0;
		m.taken = m.ready;
		m.chunks = m.chunk;
	} else if (m.look) {
		if (!m.damaged)
			ok = go_to(m.block);
		/* The same one again, for the one before may have ended elsewhere. If it is damaged itself, further and further on. */
		for (uint32_t n = m.damaged; n > 1 && m.left; n--) {
			m.block++;
			song.played += AAC_BLOCK;
			if (!--m.left) {
				song.jump = 0;
				read_on();
			}
		}
		uint32_t at = ok && m.left ? place() : song.end;
		if (m.lost)
			return 0;
		m.look = 0;
		song.jump = at;
	}
	return read_on();
}

/* ---------- the boxes ---------- */

/* what follows the head of a description with this number, 0 = it is another */
static const uint8_t *inside(const uint8_t *p, int number)
{
	if (*p++ != number)
		return 0;
	while (*p++ & 0x80)
		;
	return p;
}

/* From the description of a track, 256 bytes with zeros behind its end: the number of its rate, -1 = not AAC-LC. Sets
 * song.channels and song.kbps. */
static int described(const uint8_t *p)
{
	uint32_t bit = 0;
	if (be32(p + 12) != 'mp4a')
		return -1;
	for (int i = 0; be32(p) != 'esds'; i++, p++)
		if (i == 180)
			return -1;
	if (!(p = inside(p + 8, 3)) || !(p = inside(p + 3, 4)) || (*p != 0x40 && *p != 0x67))
		return -1;
	uint32_t average = be32(p + 9);
	if (!(p = inside(p + 13, 5)))
		return -1;
	int kind = (int)take(p, &bit, 5), rate = (int)take(p, &bit, 4), channels = (int)take(p, &bit, 4);
	if (kind == 5 || kind == 29) { /* HE-AAC: the second rate is that with the high tones */
		if (take(p, &bit, 4) == 15)
			bit += 24;
		kind = (int)take(p, &bit, 5);
	}
	if (kind != 2 || channels > 2 || !aac_hz(rate) || take(p, &bit, 1))
		return -1;
	song.channels = channels ? (uint32_t)channels : 2;
	song.kbps = average / 1000;
	return rate;
}

static int m4a_open(void)
{
	uint8_t b[256];
	uint32_t size = (uint32_t)f_size(&song_file), len, head, text = 0;
	int rate = -1, found = 0; /* found: all of a track with sound */
	memset(&m, 0, sizeof(m));
	/* Those that only hold others are stepped into, the rest are looked at and skipped. */
	for (uint32_t at = 0, count = 0; at < size - 8 && count < 1000; at += len, count++) {
		uint32_t of = text, kind, n;
		memset(b, 0, 16);
		if (!look(&song_file, at, b, size - at < 16 ? 8 : 16))
			return 0;
		len = be32(b);
		kind = be32(b + 4);
		head = len == 1 ? 16 : 8;
		if (!len && kind != 'mdat') { /* the end of a list, as QuickTime writes it */
			len = 4;
			continue;
		}
		if (len < 2)
			len = len && !be32(b + 8) ? be32(b + 12) : size - at;
		if (len < head || len > size - at)
			break;
		n = len - head < sizeof(b) - 16 ? len - head : sizeof(b) - 16;
		text = 0;
		switch (kind) {
		case 0xa96e616d: /* (c)nam: the title */
		case 0xa9415254: /* (c)ART: the artist */
			text = kind;
			/* fall through */
		case 'moov': case 'mdia': case 'minf': case 'stbl': case 'udta': case 'ilst':
			len = head;
			continue;
		case 'meta': /* QuickTime's has no version */
			len = be32(b + 8) ? head : head + 4;
			continue;
		case 'trak':
			found = rate >= 0 && m.places;
			if (!found) {
				m.places = 0;
				rate = -1;
			}
			len = head;
			continue;
		case 'moof': /* in pieces, each with tables of its own: not known here */
			return 0;
		case 'stsd': case 'stsc': case 'stsz': case 'stco': case 'co64':
			if (found)
				continue;
			break;
		case 'data':
			if (of)
				break;
			/* fall through */
		default:
			continue;
		}
		memset(b, 0, sizeof(b));
		if (!look(&song_file, at + head, b, n))
			return 0;
		at += head;
		len -= head;
		if (kind == 'data' && n > 8) {
			if (of == 0xa96e616d)
				tag_text(player_title, sizeof(player_title), b + 8, n - 8);
			else
				tag_text(player_artist, sizeof(player_artist), b + 8, n - 8);
		} else if (kind == 'stsd') {
			rate = described(b);
		} else if (kind == 'stsc') {
			m.nruns = be32(b + 4);
			if (m.nruns > 1 << 18) /* a day of film has fewer: it is not to take long */
				m.nruns = 1 << 18;
			m.runs = at + 8;
			m.runs_file = song_file;
		} else if (kind == 'stsz') {
			m.all_same = be32(b + 4);
			m.nsizes = be32(b + 8);
			m.sizes = at + 12;
			m.sizes_file = song_file;
		} else if (kind == 'stco' || kind == 'co64') {
			m.chunks = be32(b + 4);
			m.wide = kind == 'co64' ? 8 : 4;
			m.places = at + 8;
			m.places_file = song_file;
		}
	}
	if (rate < 0 || !m.places || !m.chunks || !m.nruns)
		return 0;
	aac_begin(rate);
	song.hz = aac_hz(rate);
	song.end = size;
	song.exact = 1;
	player_total_secs = (uint32_t)((uint64_t)m.nsizes * AAC_BLOCK / song.hz);
	m4a_find(0);
	return 1;
}

const struct codec codec_m4a = { 1500, m4a_open, m4a_whole, m4a_frame, m4a_find, 1, m4a_more };
