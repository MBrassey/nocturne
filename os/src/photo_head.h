/* Photos: what a file has, what is to be read of it for what is wanted, and which small pictures are made ahead. This part is in memory
 * before every pass over a file. */

#define OURS static
#define CHUNK 512
#define SCANS 10
#include "jpeg.h"
#define ORIGIN 0
#define DATED

/* The day that is written there as year, month and day, with or without something between them; as folders have it. 0 = that is none */
ALSO(HEADS) static int date(const char *p)
{
	int n[3] = { 0, 0, 0 };
	for (int i = 0; i < 8; i++, p++) {
		if (i && !(i & 1) && i > 2 && *p && (unsigned)(*p - '0') > 9)
			p++;
		if ((unsigned)(*p - '0') > 9)
			return 0;
		n[i < 4 ? 0 : i / 2 - 1] = n[i < 4 ? 0 : i / 2 - 1] * 10 + *p - '0';
	}
	return n[0] < 1980 || n[0] > 2099 || (unsigned)(n[1] - 1) > 11 || (unsigned)(n[2] - 1) > 30 ? 0 : (n[0] - 1980) << 9 | n[1] << 5 | n[2];
}
#include "jpeg_head.h"

/* Corrections of numbers need to know which are not 0: there is room in the heap for a row of this colour. */
#define KNOWN 1280 /* 80 blocks */
#define STAY 0
#define LONG 0
static ALWAYS int remembers(const struct comp *c) { return c->n > 2 && c->wide <= KNOWN / 16; }

/* Are there scans that matter behind the ones we know? */
ALSO(HEADS) static int jpeg_more(void)
{
	int all = 0;
	for (int i = 0; i < j.nscan; i++)
		for (int k = 0; k < j.scan[i].n; k++) {
			int c = j.scan[i].which[k] & 3;
			all |= (!j.progressive || j.comp[c].n == 1) << c;
		}
	return all != (1 << j.ncomp) - 1;
}

ALSO(HEADS) static void skip_scan(void)
{
	was_ff = 0;
	stage = SKIP;
}

/* All of them, then: 0 = these are all */
ALSO(HEADS) static int find_scans(void)
{
	if (kind != JPEG || listed || small || !jpeg_more())
		return 0;
	listed = 1;
	skip_scan();
	return 1;
}

/* The file is known as far as it is needed: how to make the view of it. The small picture inside may have black bars or
 * lack an edge: it is made large enough to cover the picture. */
ALSO(HEADS) static void jpeg_begin(void)
{
	float fx = (float)now.tw / j.w, fy = (float)now.th / j.h;
	if (small)
		fx = fy = fx > fy ? fx : fy;
	org_x += ((int)(fx * j.w) - now.tw) / 2;
	org_y += ((int)(fy * j.h) - now.th) / 2;
	j.single = j.scan[0].n == j.ncomp && !j.progressive;
	j.rgb = j.ncomp == 3 && !j.jfif && (j.adobe ? j.adobe == 1 : j.comp[0].id == 'R');
	j.rows = (uint16_t)((j.h + 8 * j.vmax - 1) / (8 * j.vmax));
	j.high = (uint32_t)(fy * 524288 * j.vmax) + 1;
	for (struct comp *c = j.comp; c < j.comp + j.ncomp; c++) {
		c->wide = (uint16_t)((j.w * c->h + 8 * j.hmax - 1) / (8 * j.hmax));
		c->high = (uint16_t)((j.h * c->v + 8 * j.vmax - 1) / (8 * j.vmax));
		c->sx = (uint32_t)(fx * 524288 * j.hmax / c->h) + 1;
		c->sy = (uint32_t)(fy * 524288 * j.vmax / c->v) + 1;
		uint32_t one = c == j.comp ? 66000 : 80000; /* colour may be a little less sharp */
		c->n = c->sx <= one ? 1 : c->sx <= one * 2 ? 2 : c->sx <= one * 4 ? 4 : 8;
	}
	for (struct scan *s = j.scan; s < j.scan + j.nscan; s++) {
		int c = s->which[0] & 3, n = j.comp[c].n;
		s->group = (uint8_t)(s->n > 1 ? 0 : s->ss > highest(n) || (s->ss && s->ah && !remembers(&j.comp[c])) ? 255 : c + 1);
		memset(s->at, 0, sizeof(s->at));
		s->at[0].at = s->data << 3;
	}
	for (int i = 1; j.nscan == 1 && i < 21 && j.seen[i].at && j.seen[i].row * j.high <= (uint32_t)org_y << 16; i++)
		j.only.at[0] = j.seen[i];
}

/* ---------- the next pass ---------- */

static ALWAYS int is_gif(void) { return kind == MORE && other.is_gif; }
static ALWAYS int is_whole(const struct copy *c) { return c->w == c->tw && c->h == c->th; }

/* The next eight rows of `now` from `was` instead of the file */
ALSO(HEADS) static void borrow(void)
{
	int next = was.at, wide = across(&was), y = now.n / across(&now) * 2048;
	uint32_t sx = ((uint32_t)now.tw << 16) / was.tw + 1, sy = ((uint32_t)now.th << 16) / was.th + 1;
	acc_clear(0, 0, 128);
	for (int i = 0; i < was.n; i++) {
		int xs[9], ys[9];
		int16_t px[64];
		in_at = (uint32_t)next * 8 + 8;
		next = behind(next);
		for (int n = 0; n < 9; n++) {
			xs[n] = (int)((uint32_t)(was.x + i % wide * 8 + n) * sx >> 8);
			ys[n] = (int)((uint32_t)(was.y + (was.from + i / wide) * 8 + n) * sy >> 8) - y;
		}
		if (ys[8] <= 0 || ys[0] >= 2048)
			continue;
		for (int k = 0; k < 3; k++) {
			unpack(px, was.level);
			px[0] = (int16_t)(px[0] + (k ? 0 : 2048)); /* as in the file: 128 below what it stands for */
			to_pixels(px, 14);
			add(k, xs, 8, ys, 8, px);
		}
		SPENT(38000);
		wdt_feed();
	}
	seal();
}

/* A small picture shows all of the photo and covers a field of 48 x 53 pixels, as it is seen, or a larger one of the grid; but it is not larger
 * than the file. */
static ALWAYS int small_wide(void) { return many ? ((LCD_W + 1) / nx - 1) * 8 / 7 : 48; }
static ALWAYS int small_high(void) { return many ? 141 / ny * 8 / 7 : 53; }
ALSO(HEADS) static void small_size(int w, int h, int o)
{
	int wide = o & 4 ? small_high() : small_wide(), high = o & 4 ? small_wide() : small_high(), tw = w, th = h;
	if (w * high > h * wide ? h > high : 0) {
		th = high;
		tw = (w * high + h / 2) / h;
	} else if (w * high <= h * wide && w > wide) {
		tw = wide;
		th = (h * wide + w / 2) / w;
	}
	if (tw > ACROSS) {
		th = (h * ACROSS + w / 2) / w;
		tw = ACROSS;
	}
	if (th > ACROSS) {
		tw = (w * ACROSS + h / 2) / h;
		th = ACROSS;
	}
	memset(&now, 0, sizeof(now));
	now.w = (uint8_t)(now.tw = (uint16_t)(tw + !tw));
	now.h = (uint8_t)(now.th = (uint16_t)(th + !th));
	now.at = now.end = many ? 0 : aside == nth ? LAST : SMALL_ONES;
	upto = many ? (uint16_t)(POOL / (nx * ny)) : (uint16_t)(now.at + SMALL_MOST);
	if (aside != nth && upto > kept_at)
		upto = kept_at;
	now.level = FINE + 8;
}

/* Too small to go on from: this one gives a first look, but the whole photo is made before a part of it. */
ALSO(HEADS) static int is_poor(const struct copy *c) { return !c->n || c->tw * 4 < (view.tw >> nearer) * 3; }

/* The next pass over the picture that is known: a better one, or for another view. What there is stays in sight until that
 * covers it: `was` takes it, in fewer bits. That is always all of the picture, so there is something to see wherever one goes;
 * the pass that makes the first such copy goes on whatever is wanted meanwhile. This may take a while: one step at a time. */
ALSO(HEADS) static void begin(void)
{
	stage = READY;
	if (aside) {
		if (is_gif() || (!many && was.end > SMALL_ONES)) { /* one of them needs all the memory. Or the photo on show has more than its share: it
			                                          * was the only one until a card went in */
			stage = KEEP;
			return;
		}
		small_size(full_w, full_h, exif_o);
	} else if (it.w != full_w || it.h != full_h || it.day != day || it.held != exif_o || it.anim != is_gif()) {
		stage = MEET;
		return;
	} else {
		upto = photos > 1 && !nearer ? SMALL_ONES : POOL;
		if (now.n && is_whole(&now)) {
			if (!is_full(&now)) {
				if (is_poor(&was))
					stage = WORK;
				else /* it has forgotten what lies above that */
					borrow();
				return;
			}
			if (now.end > POOL / 3) {
				cut.by = (uint16_t)(4 + (now.end - POOL / 3) / 500);
				return;
			}
			was = now;
			was.at = (uint16_t)(upto - now.end);
			memmove(pool + was.at, pool, now.end);
		}
		now = view;
		if (nearer && is_poor(&was)) {
			now.tw = now.w = (uint8_t)(now.tw >> nearer);
			now.th = now.h = (uint8_t)(now.th >> nearer);
			now.x = now.y = 0;
		}
		now.level = FINE;
	}
	org_x = now.x;
	org_y = now.y;
	if (kind == JPEG)
		jpeg_begin();
	if ((was.n || aside) && find_scans()) /* there is something to look at already: no rough one in between */
		return;
	unit = -1;
	fresh = lost = 1;
	stage = WORK;
}

/* ---------- step by step ---------- */

/* One step towards the next pass over the file */
PART(HEADS) static void heads(void)
{
	HERE(HEADS);
	switch (stage) {
	case TAKE:
		if (!now.w)
			small_size(it.w, it.h, it.held);
		borrow();
		if (is_full(&now))
			stage = KEEP;
		return;
	case READY:
		begin();
		return;
	case NEXT: /* a pass is complete */
		stage = DONE;
		if (small) {
			small = 0;
			memset(&j, 0, sizeof(j));
			stage = HEAD;
		} else if (!find_scans() && now.tw != view.tw) {
			stage = READY; /* that was the whole picture: now the part of it */
		}
		return;
	case SKIP:
		if (skip())
			stage = LIST;
		return;
	}
	if (!j.pos) {
		uint8_t b[2];
		int digit = 0;
		clear_heap();
		for (const char *p = away ? fno.fname : file_name; *p && !day; p++) { /* many a name says when, too */
			day = (uint16_t)(digit ? 0 : date(p));
			digit = (unsigned)(*p - '0') < 10;
		}
		get(0, b, 2);
		if (b[0] != 0xff || b[1] != 0xd8) {
			stage = failed ? HEAD : OTHER;
			return;
		}
		kind = JPEG;
	}
	int r = segment();
	if (!r)
		return;
	if (stage == LIST) {
		if (r > 0)
			skip_scan();
		else
			begin();
		return;
	}
	if (small) {
		if (j.nscan && (j.w > j.h) == (full_w > full_h)) {
			begin();
		} else {
			small = 0;
			memset(&j, 0, sizeof(j));
		}
		return;
	}
	if (!j.nscan) {
		fail(j.odd ? j.odd : DAMAGED);
		return;
	}
	full_w = j.w;
	full_h = j.h;
	if (thumb > 1 && (aside || (!now.n && is_poor(&was) && (uint32_t)full_w * full_h > 1200000))) {
		memset(&j, 0, sizeof(j));
		j.pos = thumb;
		thumb = 1;
		small = 1;
		return;
	}
	begin();
}
