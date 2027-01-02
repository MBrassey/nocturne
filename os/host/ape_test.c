/* The parts of the APE decoder that are written in assembler, on an emulated Cortex-M4: whatever numbers they get, they must come to
 * the same results as the plain C that the simulator runs, which codec_test.py compares with ffmpeg. */
#define TEST
#include "../src/ape.c"
#include "arm.h"

#define APART __attribute__((aligned(4), section(".xtra"))) /* not where the stack is */
struct song song;
FIL song_file;
uint8_t song_in[INBUF + AFTER] APART;
uint32_t codec_mem[CODEC_MEM / 4] APART, codec_more[CODEC_MORE / 4] APART;
char player_title[128], player_artist[40];
uint8_t codec_place[16], ape_end[16]; /* nothing asks here what is behind the decoder */
uint32_t player_total_secs;
void tag_id3(void) {}
void tag_text(char *dst, int cap, const uint8_t *p, uint32_t len) { (void)dst; (void)cap; (void)p; (void)len; }
FRESULT f_lseek(FIL *f, FSIZE_t to) { (void)f; (void)to; return FR_DISK_ERR; }
FRESULT f_read(FIL *f, void *to, UINT n, UINT *br) { (void)f; (void)to; (void)n; (void)br; return FR_DISK_ERR; }

static uint32_t any(uint32_t n) /* below n */
{
	static uint32_t r = 1;
	r ^= r << 13;
	r ^= r >> 17;
	r ^= r << 5;
	return r % n;
}

/* A block of numbers of up to so many bits, now and then with many zeros, all in one direction, or one up and one down */
static void numbers_like(int32_t *x, uint32_t n, uint32_t bits)
{
	uint32_t way = any(4);
	memset(x, 0, (BLOCK + 4) * sizeof(*x));
	for (uint32_t i = 0; i < n; i++) {
		int32_t v = (int32_t)(any(1u << bits) - (1u << bits >> 1));
		x[i] = way == 0 && any(4) ? 0 : (way == 1 && v < 0) || (way == 2 && (v < 0) == (int)(i & 1)) ? -v : v;
	}
}

/* 40 blocks of a frame through a filter, and through its plain form. close: some taps are where they leave their 16 bits */
static int filters_same(uint32_t size, uint32_t shift, uint32_t kind, uint32_t bits, int close)
{
	static struct past ring[2][2 * 256 / 4 + 2] APART;
	static int16_t tap[2][256] APART;
	static int32_t x[2][BLOCK + 4] APART;
	struct filter f[2];
	for (int k = 0; k < 2; k++) {
		filter_new(&f[k], size, shift, tap[k], ring[k] + 1);
		filter_start(&f[k]);
		f[k].kind = kind;
		f[k].half = kind == WIDE ? 0 : 1u << (shift - 1);
	}
	for (uint32_t block = 0; block < 40; block++) {
		uint32_t n = block < 39 ? BLOCK : 1 + any(BLOCK);
		numbers_like(x[0], n, bits);
		memcpy(x[1], x[0], sizeof(x[0]));
		for (uint32_t i = 0; close && !any(4) && i < size; i++)
			if (any(3))
				tap[0][i] = tap[1][i] = (int16_t)((any(2) ? 32767 : -32768) + (int)any(81) - 40);
		filter(&f[0], x[0], n);
		plainly(&f[1], x[1], (n + 3) & ~3u);
		if (memcmp(x[0], x[1], sizeof(x[0])) || memcmp(tap[0], tap[1], size * 2) || (kind != OLD && f[0].average != f[1].average))
			return 0;
	}
	return 1;
}

/* A block through the last step, and through its plain form: 1 = it went the quick way, 0 = not, -1 = there is a difference */
static int block_same(uint32_t n, int ways, int wide)
{
	static int16_t out[2][2 * BLOCK] APART;
	static struct way before, after;
	struct way *w = &a.way[wide];
	a.ways = ways;
	a.wide = wide;
	before = *w;
	int went = quickly(out[0], n);
	after = *w;
	*w = before;
	int good = samples(out[1], n);
	if (went ? !good || a.ways != ways || memcmp(&after, w, sizeof(after)) || memcmp(out[0], out[1], n * 4) : memcmp(&after, &before, sizeof(after)))
		return -1;
	if (!good) /* too loud: from the beginning */
		memset(a.way, 0, sizeof(a.way));
	return went;
}

/* 60 blocks. ways, wide: what is known of the sums. Returns how many went the quick way, or -1 */
static int last_same(uint32_t bits, int ways, int wide, int limit)
{
	int quick = 0;
	memset(a.way, 0, sizeof(a.way));
	for (int block = 0; block < 60; block++) {
		numbers_like(m->x[0], BLOCK, bits);
		numbers_like(m->x[1], BLOCK, bits);
		struct side *s = &a.way[wide].side[any(2)];
		if (!any(8)) { /* close to where a tap has no room, a difference, or the last sample */
			int i = (int)any(18), end = i < 9 ? limit : 32768;
			*(i < 9 ? &s->tap[i] : &s->past[i < 13 ? i - 9 : 4]) = (any(2) ? end : -end) + (int)any(501) - 250;
		} else if (a.bits == 24 && any(2)) { /* loud, and with large taps: 32 bits are not enough for the sums */
			s->tap[any(9)] = (int)any(8001) - 4000;
			s->past[any(4)] = (int)any(1 << 25) - (1 << 24);
			s->past[4] = (int)any(1 << 24) - (1 << 23);
		}
		int went = block_same(any(4) ? BLOCK : 1 + any(BLOCK), ways, wide);
		if (went < 0)
			return -1;
		quick += went;
	}
	return quick;
}

/* The largest sums there can be, and numbers that lead back from there to what a sample may be. Results as above.
 * The first channel is the difference of two samples of 24 bits, less 31/32 of the one before: nearly 26 bits, and the difference of
 * two such numbers nearly 27. The second channel is the middle of them, with half of that. The lower halves of the numbers are summed
 * up on their own: at every second try it is these that are as large as can be, and all add up. */
static int large_same(int ways, int wide, int limit)
{
	static int32_t v[2][BLOCK] APART;
	int quick = 0;
	for (int k = 0; k < 200; k++) {
		struct side *s = a.way[wide].side;
		memset(a.way, 0, sizeof(a.way));
		for (int c = 0; c < 2; c++)
			for (int i = 0; i < 5; i++) {
				int v = (any(2) ? 1 : -1) * (int)((66060284u >> c >> i / 4) - any(any(2) ? 9 : 1 << 24));
				s[c].past[i] = k & 1 ? (v & ~0xffff) + (any(2) ? 0x7fff : 0x8000) : v;
			}
		for (int c = 0; c < 2; c++)
			for (int i = 0; i < 9; i++) {
				int v = s[i < 4 ? c : !c].past[i < 4 ? 4 - i : 8 - i];
				s[c].tap[i] = sign(k & 1 ? (int16_t)v : v) * (limit - BLOCK - 1);
			}
		for (int c = 0; c < 2; c++) {
			static struct way w;
			w = a.way[wide];
			m->x[c][0] = 0;
			carefully(&w, v, 1, wide);
			m->x[c][0] = (int32_t)(any(201) - 100u - (uint32_t)v[c][0]);
		}
		int went = block_same(1, ways, wide);
		if (went < 0)
			return -1;
		quick += went;
	}
	return quick;
}

__attribute__((used)) void main(void)
{
	static const uint8_t sizes[][2] = { { 16, 11 }, { 64, 11 }, { 32, 10 }, { 0, 13 } }; /* 0 = 256 */
	static const char *const kinds[] = { "filters since version 3.98", "filters before it", "filters with sums of 64 bits" };
	for (uint32_t kind = NEW; kind <= WIDE; kind++) {
		int good = 1;
		for (uint32_t s = 0; s < 4; s++)
			for (uint32_t bits = 2; bits < 24; bits++)
				good &= filters_same(sizes[s][0] ? sizes[s][0] : 256, sizes[s][1], kind, bits, bits % 3 == 0);
		check(good, kinds[kind]);
	}
	for (uint32_t i = 0; i < 256; i++)
		m->crc[i] = any(0xffffffff);
	song.channels = a.channels = 2;
	a.version = 3990;
	static const struct { uint8_t bits, ways, wide; int limit; const char *name; } last[] = { /* limit: for the taps */
		{ 16, KNOWN, 0, 32768, "the last step with 16 bits" }, { 24, SAME, 0, 4096, "with 24 bits" },
		{ 24, KNOWN, 0, 32768, "with 24 bits and sums of 32" }, { 24, KNOWN, 1, 4096, "with 24 bits and sums of 64" } };
	for (uint32_t k = 0; k < 4; k++) {
		int went = 0, n = 0, top = last[k].bits - 3; /* the loud ones often need both ways in turn */
		a.bits = last[k].bits;
		for (uint32_t i = 0; i < 60 && n >= 0; i++, went += n)
			n = last_same(i < 30 ? 2 + i % (uint32_t)(top + 2) : (uint32_t)top + i % 5, last[k].ways, last[k].wide, last[k].limit);
		check(n >= 0 && went > 500, last[k].name);
		if (k > 1)
			check(large_same(last[k].ways, last[k].wide, last[k].limit) == 200, "and the largest sums");
		if (last[k].limit < 32768)
			check(large_same(last[k].ways, last[k].wide, 32768) == 0, "larger taps go the other way");
	}
	end("Monkey's Audio");
}
