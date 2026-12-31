/* Covers: decides what is to be done next, finds the picture that stands for a folder, and learns what it has if it is a JPEG.
 * See coverart.h.
 *
 * The pictures that come into question have an order (nth): the files of the folder that are called like covers; the first of its
 * songs by name, then the others as they lie there; and if it has no songs, the same for the folders in it. Of all that were
 * looked at, and of the one that was taken, a sum of names, sizes and dates is remembered. So nothing has to be opened to see
 * that a cover from the file of covers is still the right one: the same way leads to the same sum.
 *
 * The photos beside the folders are a tile, too: "Others". It has the first of them, at the top from all places for photos.
 *
 * For a single song it is the picture in it, or else the cover file beside it; for a film, what coverfilm.c finds in it. */
#define OWNER
#include "coverget.h"
#include "settings.h"
#include "app.h"
#include "fs.h"
#include "ui.h"
#define exif_o art.turned
enum { RARE = 1, PRINTING };
#include "jpeg_head.h"

enum { GOOD = COVER_PARTS + 1, NOTHING, SAME, FAILED, LATER }; /* work() below: it is there, there is none, it is as it was, the storage
                                                                * failed, or something sounds */
#define OWN_PICTURE 1         /* nth of a song that is looked at for itself; */
#define DEEP 3                /* folders in folders */
#define MOST_FOLDERS 16       /* that are looked into for one tile, */
#define MOST_SONGS 100        /* and songs in each of them */
#define SONG 16               /* of others: 256 for each folder before, then this for the first song; below it: which name of a cover */
#define NONE 0xffff
#define FILM_RESTS 300        /* ms after the last button: who only passes over a film is not kept waiting for its picture */
#define MOST_BYTES (64u << 20) /* of a JPEG */
#define MIX 16777619u

static struct level {
	DIR dir;
	uint32_t first, mark;     /* of what counts here the first by name: where it begins, and its sum */
	uint8_t songs, some;      /* that is songs, not folders; there are any */
} level[DEEP], *l;
static uint8_t folders, songs, best; /* looked into; looked at in this one; the name of the best file for a cover here */
static uint8_t alone;         /* it is for a song, or a film */
static uint8_t others;        /* it is for the photos beside the folders: only those count, */
static int8_t at;             /* and they are looked for in this one of the places (source() in library.h) */
static uint8_t kind;          /* what the folder is looked at for (library.h) */
static char name[256];        /* the first so far.. */
static FIL found;             /* ..and what it is; for a folder this has what a DIR needs */

/* ---------- the pictures inside songs ---------- */

static uint8_t b[32];         /* what was read last */
static int reads;             /* so many more are allowed: any file comes to an end */
static struct source taken;   /* the picture that was found, */
static uint8_t front;         /* and it is the front, not the back or the singer: that is all, then */

static int have(uint32_t at, UINT n)
{
	static uint32_t t;
	if (clock_ms() - t > 8) {
		wdt_feed();
		t = clock_ms();
	}
	return !front && --reads > 0 && pieces_read < 40 && get(at, b, n) == n; /* that much is read at once: 60 ms */
}

static void holds(int how, uint32_t at, uint32_t n)
{
	memset(art.stop, 0, sizeof(art.stop));
	art.is = (struct source){ .base = at, .size = n, .how = (uint8_t)how };
	art.turned = 0;
}

/* A picture begins somewhere in these n bytes, behind a few words about it. kind: 3 is the front */
static void picture(uint32_t at, uint32_t n, uint32_t kind)
{
	int most = (int)get(at, in, sizeof(in));
	if (front || (taken.size && kind != 3))
		return;
	for (int i = 0; i + 4 <= most; i++) {
		uint32_t w = le32(in + i);
		if ((w & 0xffffff) != 0xffd8ff && w != TEXT4(0x89, 'P', 'N', 'G'))
			continue;
		taken = art.is;
		front = kind == 3;
		if (taken.how) {
			taken.begin = at + (uint32_t)i;
		} else {
			taken.base = at + (uint32_t)i;
			taken.size = n - (uint32_t)i;
		}
		return;
	}
}

static uint32_t size7(const uint8_t *p) { return (uint32_t)(p[0] & 0x7f) << 21 | (p[1] & 0x7f) << 14 | (p[2] & 0x7f) << 7 | (p[3] & 0x7f); }

/* The tags ID3v2 that begin at o; returns where they end */
static uint32_t id3(uint32_t o)
{
	uint32_t all = art.is.size;
	while (have(o, 10) && !memcmp(b, "ID3", 3) && b[3] - 2u < 3) {
		uint32_t v = b[3], flags = b[5], at = o + 10, end = at + size7(b + 6), head = v == 2 ? 6 : 10;
		o = end + (flags & 0x10 ? 10 : 0);
		if (flags & 0x80 && v < 4) {
			holds(ZEROS, at, end - at);
			end -= at;
			at = 0;
		}
		if (flags & 0x40 && v > 2 && have(at, 4)) /* more about the tag itself */
			at += v == 4 ? size7(b) : be32(b) + 4;
		while (at < end && have(at, head) && *b) {
			uint32_t plain = v == 2 ? be32(b + 2) & 0xffffff : be32(b + 4), n = v == 4 ? size7(b + 4) : plain;
			int is = !memcmp(b, v == 2 ? "PIC" : "APIC", v == 2 ? 3 : 4), bits = v == 4 ? b[9] : 0;
			at += head;
			if (plain != n && (plain & 0x80808080 || (have(at + n, 1) && *b && (*b < 'A' || *b > 'Z'))))
				n = plain; /* a well-known mistake */
			if (is) {
				uint32_t k = bits & 1 ? 4 : 0; /* begins with its length */
				if (bits & 2)
					holds(ZEROS, at + k, n - k);
				memset(b, 0, sizeof(b));
				get(bits & 2 ? 0 : at + k, b, sizeof(b) - 2); /* the kind stands behind a word that ends with 0 */
				picture(bits & 2 ? 0 : at + k, n - k, b[v == 2 ? 4 : 2 + strlen((char *)b + 1)]);
				if (bits & 2)
					holds(PLAIN, 0, all);
			}
			at += n;
		}
		holds(PLAIN, 0, all);
	}
	return o;
}

static void flac(uint32_t at)
{
	uint32_t h;
	do {
		if (!have(at, 8))
			return;
		h = be32(b);
		if ((h >> 24 & 127) == 6)
			picture(at + 8, (h & 0xffffff) - 4, be32(b + 4));
		at += 4 + (h & 0xffffff);
	} while (!(h >> 31));
}

static void mpeg4(uint32_t at)
{
	while (have(at, 16)) {
		uint32_t n = be32(b), kind = le32(b + 4), head = n == 1 ? 16 : 8;
		if (n == 1) /* a long one says so behind this */
			n = be32(b + 12);
		if (kind == TEXT4('d', 'a', 't', 'a')) { /* the others are passed over with all that is in them */
			picture(at + 16, n - 16, 3);
			return;
		}
		if (kind == TEXT4('m', 'e', 't', 'a'))
			head = le32(b + 8) ? 8 : 12;
		else if (kind != TEXT4('m', 'o', 'o', 'v') && kind != TEXT4('u', 'd', 't', 'a') && kind != TEXT4('i', 'l', 's', 't') && kind != TEXT4('c', 'o', 'v', 'r'))
			head = n;
		if (head < 8)
			return;
		at += head;
	}
}

static uint32_t half(int i) { return b[i] | (uint32_t)b[i + 1] << 8; }

static void asf(void)
{
	uint32_t at = 30, end = le32(b + 16);
	while (at < end && have(at, 26)) {
		uint32_t kind = le32(b), n = le32(b + 16), left = half(24), i = at + 26;
		int more = kind == 0x44231c94; /* two lists of the same, with other heads */
		if (kind == 0x5fbf03b5) { /* there are others in it */
			at += 46;
			continue;
		}
		if (n < 24)
			return;
		if (more || kind == 0xd2d0a440)
			while (left-- && have(i, more ? 32 : 24)) {
				uint32_t words = half(more ? 4 : 0), size = more ? le32(b + 8) : 0;
				int is = words == 22 && b[more ? 18 : 8] == 'P' && b[more ? 20 : 10] == 'i'; /* WM/Picture */
				i += words + (more ? 12 : 2);
				if (!more && have(i, 4)) {
					size = half(2);
					i += 4;
				}
				if (is && have(i, 1))
					picture(i, size, *b);
				i += size;
			}
		at += n;
	}
}

/* Ogg: what the pages have, one after the other: 30 bytes about the sound, "\3vorbis", the program that made it, and the comments */
static void ogg(uint32_t at)
{
	static const char is[] = "METADATA_BLOCK_PICTURE=";
	uint32_t from = at, all = art.is.size;
	holds(PAGES, from, all);
	at = 37;
	if (!have(at, 4) || !have(at += 4 + le32(b), 4))
		return;
	at += 4;
	for (uint32_t left = le32(b), n; left-- && have(at, 32); at += 4 + n) {
		int i = 0;
		n = le32(b);
		while (is[i] && !((is[i] ^ b[4 + i]) & 0xdf))
			i++;
		if (is[i])
			continue;
		holds(PAGES | LETTERS, from, at + 4 + n);
		art.is.skip = at + 27;
		if (have(0, 4))
			picture(4, 0, be32(b));
		holds(PAGES, from, all);
	}
}

static void riff(uint32_t at)
{
	while (have(at, 8)) {
		uint32_t n = le32(b + 4);
		if ((le32(b) & 0xffffdfdf) == TEXT4('I', 'D', '3', ' '))
			id3(at + 8);
		at += 8 + n + (n & 1);
		if (n > art.is.size)
			return;
	}
}

/* APEv2, behind the sound */
static void ape(uint32_t end)
{
	if (have(end - 128, 3) && !memcmp(b, "TAG", 3))
		end -= 128;
	if (!have(end - 32, 32) || memcmp(b, "APETAGEX", 8))
		return;
	uint32_t at = end - le32(b + 12), left = le32(b + 16);
	while (left-- && have(at, 32)) { /* the length, 4 bytes, the name, 0 */
		uint32_t n = le32(b), k = 8;
		int is = !memcmp(b + 8, "Cover Art (", 11), kind = b[19] == 'F' ? 3 : 0;
		while (k < 264 && have(at + k, 1) && *b)
			k++;
		at += k + 1;
		if (is)
			picture(at, n, (uint32_t)kind);
		at += n;
	}
}

/* art.file is a song: 1 = there is a picture in it, and that is what get() gives from now on */
static int song_picture(void)
{
	uint32_t all = f_size(&art.file) < 0xffffffff ? (uint32_t)f_size(&art.file) : 0xffffffff, at;
	taken.size = front = 0;
	reads = 400;
	pieces_read = 0;
	holds(PLAIN, 0, all);
	at = id3(0);
	if (!taken.size && have(at, 20)) {
		uint32_t kind = le32(b);
		if (kind == TEXT4('f', 'L', 'a', 'C'))
			flac(at + 4);
		else if (kind == TEXT4('O', 'g', 'g', 'S'))
			ogg(at);
		else if (kind == TEXT4('R', 'I', 'F', 'F'))
			riff(at + 12);
		else if (le32(b + 4) == TEXT4('f', 't', 'y', 'p'))
			mpeg4(at);
		else if (kind == 0x75b22630)
			asf();
		else /* only these have one at their end: for a large file that is a long way */
			ape(all);
	}
	holds(PLAIN, 0, 0);
	art.is = taken;
	return taken.size;
}

/* ---------- the way to it ---------- */

static int film(const struct slot *s) { return s->entry > COVER_FILM; }

/* art.file is another one: nothing of it has been read */
static void forget(void) { memset(art.piece, 0, sizeof(art.piece)); }

/* Another one, then. */
static int another(void)
{
	if (film(task()))
		return NOTHING;
	art.from = art.nth + 1;
	art.stage = START;
	return GO;
}

/* The next in the order. GO: it is not wanted; LOOK: it is to be looked at; SAME: it is the one that is known */
static int candidate(uint32_t nth, uint32_t mark)
{
	const struct slot *s = task();
	art.nth = (uint16_t)nth;
	art.sum = (art.sum ^ mark) * MIX + nth;
	if (art.known && nth >= s->nth) {
		if (nth == s->nth && art.sum == s->sum)
			return SAME;
		art.known = 0; /* everything from the beginning */
		art.from = art.tries = 0;
		art.stage = START;
		return GO;
	}
	return nth < art.from ? GO : LOOK;
}

/* a sum of what tells the entry just read from others */
static uint32_t mark_of(void)
{
	return ((name_sum(fno.fname, 32) ^ (uint32_t)fno.fsize) * MIX ^ ((uint32_t)fno.fdate << 16 | fno.ftime)) * MIX;
}

/* 0 = a cover is not called like this; the lowest number counts most */
static int cover_name(void)
{
	static const char list[] = "COVER.BMP\0COVER.JPG\0COVER.JPEG\0FOLDER.JPG\0FOLDER.JPEG\0FRONT.JPG\0FRONT.JPEG\0ALBUM.JPG\0ALBUM.JPEG\0"
		"COVER.PNG\0FOLDER.PNG\0FRONT.PNG\0ALBUM.PNG\0";
	int i = 1;
	for (const char *p = list; *p; p += strlen(p) + 1, i++)
		if (same_name(p, fno.fname))
			return i;
	return 0;
}

/* Is the entry just read a song (or a photo) of this folder, or a folder to look into? */
static int one_of_them(void)
{
	const char *end = strrchr(fno.fname, '.');
	if (fno.fname[0] == '.' || fno.fattrib & (AM_HID | AM_SYS) || alone)
		return 0;
	if (fno.fattrib & AM_DIR)
		return !others && l < level + DEEP - 1;
	return fno.fsize && kind <= PHOTOS && is_kind(kind, fno.fname) && (kind == MUSIC || upper(end[1]) != 'G'); /* no GIF */
}

/* The next folder with photos of "Others": at the top there are several, else it is the one on show. 0 = that was the last */
static int place_on(void)
{
	while (others && ++at < (at_top() ? SOURCES : 1)) {
		const char *d = at_top() ? source(PHOTOS, at) : cwd;
		if (HAS(store_of(d)) && f_opendir(&l->dir, d) == FR_OK)
			return 1;
	}
	return 0;
}

/* `found` is the folder to go into. */
static int enter(void)
{
	l->dir.obj = found.obj;
	if (f_readdir(&l->dir, 0) != FR_OK)
		return FAILED;
	l->songs = l->some = 0;
	best = SONG;
	folders++;
	art.stage = WALK;
	return GO;
}

/* art.file is a song that comes into question. */
static int try_song(uint32_t nth, uint32_t mark)
{
	forget();
	int r = candidate(nth, mark);
	if (r != LOOK)
		return r;
	if (kind != MUSIC)
		holds(PLAIN, 0, (uint32_t)f_size(&art.file));
	else if (!song_picture())
		return GO;
	art.stage = LOOK;
	return GO;
}

/* `found` is the next song or folder that counts, with this sum. */
static int next(uint32_t mark)
{
	if (l->songs) {
		art.file = found;
		return try_song((uint32_t)folders << 8 | (uint32_t)(SONG + songs++), mark);
	}
	art.sum = (art.sum ^ mark) * MIX;
	l++;
	l->dir = l[-1].dir;
	return enter();
}

/* on the way to the folder, or to the song in it */
static int path(const char *is, uint32_t mark)
{
	if (!fno.fname[0])
		return FAILED;
	if (strcmp(fno.fname, is))
		return GO;
	f_found(&l->dir, &found);
	if (!alone)
		return enter();
	art.file = found;
	if (film(task())) {
		forget();
		return FILM;
	}
	found.obj = l->dir.obj;
	int r = enter(); /* should it have no picture */
	return r ? r : try_song(OWN_PICTURE, mark);
}

/* All of the folder has been seen: the file that is called like a cover counts, or the songs. */
static int seen(void)
{
	if (best < SONG) {
		int r = candidate((uint32_t)folders << 8 | best, 0);
		if (r == LOOK) {
			holds(PLAIN, 0, (uint32_t)f_size(&art.file));
			art.stage = LOOK;
			r = GO;
		}
		return r;
	}
	songs = 0;
	art.stage = ON;
	at = -1;
	if (!place_on() && f_readdir(&l->dir, 0) != FR_OK)
		return FAILED;
	return l->some && l->first ? next(l->mark) : GO;
}

/* One entry of a folder further. First all are seen, then, if none of the files is a cover, those that count once more. */
static int walk(const char *is)
{
	if (f_readdir(&l->dir, &fno) != FR_OK)
		return FAILED;
	uint32_t mark = mark_of();
	int more = fno.fname[0], folder = fno.fattrib & AM_DIR ? 1 : 0, n;
	if (art.stage == WALK && l == level && more && more != '.' && !(fno.fattrib & (AM_HID | AM_SYS)) && (folder || is_kind(kind ? kind : KINDS, fno.fname)))
		art.count[folder] += art.count[folder] < 65535;
	if (art.stage == PATH)
		return path(is, mark);
	if (art.stage == WALK) {
		if (!more)
			return place_on() ? GO : seen();
		if (!folder && !others && (n = cover_name())) {
			art.sum += mark * (uint32_t)n; /* in whatever order they come */
			if (n < best && (folders << 8 | n) >= art.from) {
				best = (uint8_t)n;
				f_found(&l->dir, &art.file);
				forget();
			}
			return GO;
		}
		if (!one_of_them() || (folder && l->songs))
			return GO;
		if (!folder && !l->songs)
			l->some = 0; /* folders do not count any more */
		l->songs = !folder;
		if (l->some && name_cmp(fno.fname, name) >= 0)
			return GO;
		l->some = 1;
		strcpy(name, fno.fname);
		f_found(&l->dir, &found);
		l->first = found.obj.sclust;
		l->mark = mark;
		return GO;
	}
	if (!more || (l->songs ? songs >= MOST_SONGS : folders >= MOST_FOLDERS)) { /* that was all here */
		if (!more && place_on())
			return GO;
		if (l > level) {
			l--;
			return GO;
		}
		int r = candidate(NONE, 0);
		return r == LOOK ? NOTHING : r;
	}
	if (folder == l->songs || !one_of_them() || !f_found(&l->dir, &found) || found.obj.sclust == l->first)
		return GO;
	return next(mark);
}

/* ---------- what a JPEG has ---------- */

static uint16_t full_w, full_h; /* the small picture that cameras put inside is looked at; the size of the large one. Or 0 */

/* How to make the cover of it: as large as it needs to be, cut to a square around its middle. 0 = nothing would be seen */
static int lay_out(void)
{
	int side = covers.size, least = j.w < j.h ? j.w : j.h, most = j.w < j.h ? j.h : j.w;
	if (full_w) { /* the small picture may have black bars */
		int fits = (int)(full_w > full_h ? (uint32_t)most * full_h / full_w : (uint32_t)most * full_w / full_h);
		least = fits < least ? fits : least;
	}
	if (!least || most / least > 99)
		return 0;
	float f = (float)side / (float)least;
	org_x = ((int)(f * j.w) - side) / 2;
	org_y = ((int)(f * j.h) - side) / 2 + 1; /* see coverdraw.h */
	j.single = j.scan[0].n == j.ncomp && !j.progressive;
	j.rgb = j.ncomp == 3 && !j.jfif && (j.adobe ? j.adobe == 1 : j.comp[0].id == 'R');
	j.rows = (uint16_t)((j.h + 8 * j.vmax - 1) / (8 * j.vmax));
	j.high = (uint32_t)(f * 524288 * j.vmax) + 1;
	for (struct comp *c = j.comp; c < j.comp + j.ncomp; c++) {
		c->wide = (uint16_t)((j.w * c->h + 8 * j.hmax - 1) / (8 * j.hmax));
		c->high = (uint16_t)((j.h * c->v + 8 * j.vmax - 1) / (8 * j.vmax));
		c->sx = (uint32_t)(f * 524288 * j.hmax / c->h) + 1;
		c->sy = (uint32_t)(f * 524288 * j.vmax / c->v) + 1;
		uint32_t one = c == j.comp ? 33000 : 66000; /* two for each new pixel, or for colour one */
		c->n = c->sx <= one ? 1 : c->sx <= one * 2 ? 2 : c->sx <= one * 4 ? 4 : 8;
	}
	return 1;
}

/* Is all known that matters at this size? Later scans of a progressive file only make it finer. */
static int enough(void)
{
	for (int c = 0; c < j.ncomp; c++) {
		int have = -1;
		for (int i = 0; i < j.nscan; i++)
			for (int k = 0; k < j.scan[i].n; k++)
				if ((j.scan[i].which[k] & 3) == c && !j.scan[i].ah && j.scan[i].ss <= have + 1 && j.scan[i].se > have)
					have = j.scan[i].se;
		if (have < highest(j.comp[c].n))
			return 0;
	}
	return 1;
}

/* The next piece of the file. If it is large and has a small picture inside, that is enough. */
static int head(void)
{
	int r = segment();
	if (failed)
		return FAILED;
	if (!r)
		return GO;
	if (r > 0 && thumb > 1 && !full_w && (uint32_t)j.w * j.h > 1200000) {
		full_w = j.w;
		full_h = j.h;
		memset(&j, 0, sizeof(j));
		j.pos = thumb;
		return GO;
	}
	if (!j.nscan || (full_w && (j.w > j.h) != (full_w > full_h)) || !lay_out()) {
		if (!full_w)
			return another();
		full_w = 0;
		thumb = 1;
		memset(&j, 0, sizeof(j));
		return GO;
	}
	if (r > 0 && !enough()) {
		was_ff = 0;
		art.stage = SKIP;
		return GO;
	}
	for (struct scan *s = j.scan; s < j.scan + j.nscan; s++) {
		int c = s->which[0] & 3;
		s->group = (uint8_t)(s->n > 1 ? 0 : s->ss > highest(j.comp[c].n) || (s->ss && s->ah) ? 255 : c + 1);
		memset(s->at, 0, sizeof(s->at));
		s->at[0].at = s->data << 3;
	}
	return JPEG;
}

/* art.is is a picture: of which kind? */
static int look(void)
{
	memset(b, 0, sizeof(b));
	get(0, b, sizeof(b));
	if (failed)
		return FAILED;
	if (b[0] == 0xff && b[1] == 0xd8) {
		memset(&j, 0, sizeof(j));
		thumb = full_w = 0;
		art.stage = HEAD;
		return GO;
	}
	if (b[0] == 'B' && b[1] == 'M')
		return MORE;
	if (le32(b) == TEXT4(0x89, 'P', 'N', 'G'))
		return nothing_sounds() ? PNG : LATER;
	return another();
}

/* ---------- what is to be done ---------- */

/* art.unseen becomes the next folder that is not in sight and has no cover in the file yet: 0 = there is none, or not now */
static int ahead(int top)
{
	struct slot *s = &art.unseen;
	if (covers.size != SMALL || covers.open != 1 || covers.locked || art.done >= ntiles || top >= COVER_SONG || save_later() || !lists_spare(SMALL_BYTES))
		return 0;
	int i = (art.first + art.done) % ntiles;
	if (s->entry == i + 1 && (!s->sure || s->save))
		return 1;
	if (s->entry == i + 1 || (i >= top && i < top + CSLOTS) || !has_cover(i) || cover_note(cover_key(i))) {
		art.done++;
		return 0;
	}
	memset(s, 0, sizeof(*s));
	s->entry = (int16_t)(i + 1);
	s->key = cover_key(i);
	return 1;
}

/* What is in sight comes first, and each cover is kept as soon as there is a file for them. Then that file is made, then the covers of
 * the other folders, so that they are there when they come into sight. */
static int begin(int top)
{
	if (art.list != (folder_rev ^ MINE)) {
		art.list = folder_rev ^ MINE;
		art.first = top;
		art.done = art.unseen.entry = art.looked = 0;
	}
	for (int n = 0; n <= 2 * CSLOTS; n++) {
		int k = n < 2 * CSLOTS ? n % CSLOTS : CSLOTS;
		covers.job = (uint8_t)(k + 1);
		struct slot *s = task();
		if (s->save == WHEN_QUIET && nothing_sounds()) {
			s->is = COVER_READING;
			s->save = s->sure = 0;
		}
		int i = s->entry - 1, save = s->save == SAVE && !covers.locked && (covers.open == 1 ? !save_later() : n >= CSLOTS && !sounding());
		if (k == CSLOTS) {
			covers_wait = 0;
#ifdef SIM
			extern int sim_covers; /* sim.c: until there is nothing left to do for those in sight */
			sim_covers = 0;
#endif
			if (!ahead(top))
				break;
			save = s->save;
		} else if (i < top || i >= top + CSLOTS || (s->sure && !save)) {
			continue;
		}
		art.begin = 1;
		if (save)
			return KEEP;
		art.known = s->is != COVER_READING;
		art.from = art.known ? s->nth : 0;
		art.tries = 0;
		art.stage = START;
		return GO;
	}
	covers.job = 0;
	return IDLE;
}

/* So much is in the folder: songs, or what else is looked for, or if there are none, folders. */
static void tell(char *to)
{
	static const char *const of[KINDS + 1] = { " songs", " photos", " videos", " books", " folders" };
	uint32_t n = art.count[0] ? art.count[0] : art.count[1];
	num_str(to, n);
	char *end = to + strlen(to);
	strcpy(end, of[art.count[0] ? browse : KINDS]);
	if (covers.size == SMALL && g_width(&f_body, to) > BESIDE_W) /* the sign says what it is */
		*end = 0;
	if (n < 2) /* "1 song"; an empty one says nothing */
		to[n * (strlen(to) - 1)] = 0;
}

/* It is settled for this folder. */
static int settle(int how)
{
	struct slot *s = task();
	covers.job = 0;
	s->sure = 1;
	if (s != &art.unseen && how != FAILED && s->entry <= COVER_SONG)
		tell(covers_line[s - covers.slot]);
	if (how == SAME) /* only a wide tile says how much is in it */
		return ntiles < 3 || (ntiles & 1 && s->entry == ntiles) ? DRAW + s->entry - 1 : GO;
	s->save = how == LATER ? WHEN_QUIET : how == FAILED ? AGAIN : film(s) ? 0 : SAVE;
	if (s == &art.unseen && s->save != SAVE)
		s->save = 0; /* the next one */
	if (how == FAILED && s->is == COVER_THERE)
		return GO;
	s->nth = art.nth;
	s->sum = art.sum;
	s->is = how == GOOD ? COVER_THERE : COVER_NONE;
	return s == &art.unseen ? GO : DRAW + s->entry - 1;
}

/* A little of the way from the folder to its picture. */
static int find(void)
{
	int i = task()->entry - 1, r;
	switch (art.stage) {
	case START: /* again after each picture that is no good, whichever part has found that: each time the folder is read from its beginning */
		if (art.tries++ > 3)
			art.from = NONE;
		l = level;
		folders = 0;
		art.sum = 0;
		art.stage = PATH;
		art.pieces = 1;
		art.count[0] = art.count[1] = 0;
		alone = i >= COVER_SONG;
		if (film(task()) && art.from) /* its picture was no good */
			return NOTHING;
		kind = (uint8_t)(alone ? MUSIC : browse);
		others = !alone && ent_kind(i) != K_DIR;
		at = -1;
		if (others ? !place_on() : f_opendir(&l->dir, alone ? cover_of[0] : ent_dir(i)) != FR_OK)
			return FAILED;
		found.obj = l->dir.obj;
		return others ? enter() : GO;
	case LOOK:
		return look();
	case HEAD:
		return head();
	case SKIP:
		if (skip())
			art.stage = HEAD;
		return j.pos > MOST_BYTES ? another() : GO;
	case MADE:
		return GOOD;
	case LOST:
		return FAILED;
	case WAITS:
		return LATER;
	default:
		r = walk(alone ? cover_of[1] : ent_name(i));
		player_fill();
		return r;
	}
}

static int work(int top)
{
	if (top >= COVER_BOOK) {
		art.begin = 1;
		return BOOK;
	}
	if (!covers.job)
		return begin(top);
	if (film(task()) && art.stage == START && clock_ms() - hand_t < FILM_RESTS)
		return IDLE;
	failed = 0;
	int r = find();
	if (failed)
		r = FAILED;
	if (r >= GOOD)
		return settle(r);
	if (r != GO) { /* another part makes it, over the one that is there */
		art.begin = 1;
		task()->is = COVER_READING;
	}
	return r;
}

COVER_HEAD(cover_find) = { COVER_MAGIC, work };
