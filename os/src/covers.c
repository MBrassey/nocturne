/* See covers.h. The pictures in sight are kept in memory: four at half size, or a single one at full size. What was made once
 * comes from the file of covers and is there before the tiles are drawn. The rest is done by the parts of coverart.h, a little at a
 * time between other work. */
#include <string.h>
#include "coverart.h"
#include "library.h"
#include "player.h"
#include "gfx.h"
#include "keys.h"
#include "load.h"
#include "fs.h"
#include "app.h"
#include "hw.h"

LISTS_END struct block cover_blocks[CSLOTS * SMALL_BLOCKS];
_Static_assert(COVER_SONG % CSLOTS == CSLOTS - 1, "the cover of a song is the last one: link.ld");
struct covers covers;
uint8_t cover_part, covers_wait;
char covers_line[CSLOTS][16];
const char *cover_of[2];
struct box cover_at;
static uint8_t broken; /* no part can be loaded: the system was started over USB, or its image is damaged. Then only what is remembered is shown */

void covers_drop(void)
{
	cover_part = 0;
	memset(&covers, 0, sizeof(covers)); /* a program may do anything to the file */
}

int cover_there(int i)
{
	const struct slot *s = &covers.slot[(unsigned)i % CSLOTS]; /* it may still be another's */
	return s->entry == i + 1 && s->is == COVER_THERE;
}

/* The two colours are mixed as the place on the display wants it: so there are more shades to be seen than it has. All three parts of
 * a colour at once, with room between them. The corners are round, and what was drawn before shines through at them. A tile that lies
 * half in the light is drawn twice, each time only on its side: nothing outside may be touched. */
void cover_draw(int i, int x, int y)
{
	static const uint8_t bayer[4][4] = { { 0, 8, 2, 10 }, { 12, 4, 14, 6 }, { 3, 11, 1, 9 }, { 15, 7, 13, 5 } };
	int size = covers.size, r = size / 12 + 2;
	int from = g_x0 - x, wide = g_x1 - g_x0;
	const struct block *b = &cover_blocks[(unsigned)i % CSLOTS * SMALL_BLOCKS];
	for (int l = 0; l < size; l++, b -= l & 3 ? size / 4 : 0) {
		uint16_t *line = g_line(y + l);
		int low = l * 2 < size ? l : size - 1 - l, n = l & 3, edge = low < r ? r : 0;
		if (!line) {
			b += size / 4;
			continue;
		}
		line += x;
		for (int at = 0; at < size; b++) {
			uint32_t one = (b->a | (uint32_t)b->a << 16) & 0x7e0f81f, two = ((b->b | (uint32_t)b->b << 16) & 0x7e0f81f) - one;
			uint32_t mix = (b->mix[n * 3 / 2] | (uint32_t)b->mix[n * 3 / 2 + 1] << 8) >> (n & 1) * 4;
			for (int m = 0; m < 4; m++, at++, mix >>= 3) {
				uint32_t c = ((one * 16 + two * cover_mix(mix & 7) + bayer[n][m] * 0x200801u) >> 4) & 0x7e0f81f;
				c |= c >> 16;
				if (at < edge || at >= size - edge)
					c = g_mix(line[at], (uint16_t)c, g_corner(r, at < edge ? at : size - 1 - at, low));
				if ((unsigned)(at - from) < (unsigned)wide)
					line[at] = (uint16_t)c;
			}
		}
	}
}

/* ---------- what is remembered ---------- */

uint32_t cover_check(const void *p, uint32_t bytes, uint32_t sum)
{
	const uint32_t *w = p;
	for (sum ^= 0x32766f63; bytes; bytes -= 4) /* the second version: the first could keep a piece of another cover */
		sum = (sum ^ sum >> 15 ^ *w++) * 0x9e3779b1u;
	return sum;
}

uint32_t cover_key(int i)
{
	const char *dir = cover_of[0], *name = cover_of[1];
	int kind = KINDS;
	if (i < COVER_SONG) {
		dir = ent_dir(i);
		name = ent_name(i);
		kind = browse + (ent_kind(i) & 8); /* there may be a folder "Others" beside the tile */
	}
	return name_sum(dir, 32) * 31 + name_sum(name, 32) + (uint32_t)kind * 2 + (covers.size == SMALL);
}

/* FatFs goes through a long folder, or the table for a large file, in one go. So the song may read on just before each sector of these; but
 * not the recording of the radio, which would write in the midst of it. */
static int beside(const void *from, uint32_t sector)
{
	(void)sector;
	if (!from && !fill_also)
		player_fill();
	return -1;
}

/* The file of covers, if there is one. Looking for it entry by entry, the sound goes on in any folder; and what is opened this way
 * can be written over, but never grow or change in its folder. */
static void open_file(void)
{
	const char *path = own_file("/");
	DIR d;
	covers.open = 0;
	covers.looked = 1;
	if (!path || f_opendir(&d, path) != FR_OK)
		return;
	while (f_readdir(&d, &fno) == FR_OK && fno.fname[0]) {
		wdt_feed();
		player_fill();
		if (same_name(fno.fname, COVER_FILE + 1)) {
			covers.open = f_found(&d, &covers.file) && fno.fsize == COVER_FILE_SIZE;
			covers.file.flag |= FA_WRITE;
			return;
		}
		if ((key_inject = (uint32_t)keys_poll())) { /* which is not kept waiting */
			covers.looked = 0;
			return;
		}
	}
}

void covers_ready(void)
{
	static uint32_t store;
	if (store != store_rev)
		covers.looked = covers.locked = 0;
	store = store_rev;
	if (covers.looked)
		return;
	disk_watch = beside;
	open_file();
	disk_watch = 0;
}

/* into the drawing buffer */
static int get(uint32_t at, UINT n)
{
	UINT br;
	player_fill();
	covers.looked = f_lseek(&covers.file, at) == FR_OK && f_read(&covers.file, strip, n, &br) == FR_OK && br == n; /* else it is opened anew */
	return covers.looked;
}

const struct note *cover_note(uint32_t key)
{
	const struct note *n = (const struct note *)(void *)strip;
	if (covers.open == 1 && get(NOTES_AT(key), 512))
		for (int i = 0; i < WAYS; i++, n++)
			if (n->key == key && n->check == cover_check(n, 12, 0))
				return n;
	return 0;
}

static void remember(struct slot *s, struct block *to)
{
	const struct picture *p = (const struct picture *)(void *)strip;
	const struct note *n;
	for (int q = 0; q < (covers.size == SMALL ? 1 : 4); q++, to += SMALL_BLOCKS) {
		uint32_t key = QUARTER(s->key, q);
		if (!(n = cover_note(key)))
			return;
		uint32_t check = n->check, way = n->way % WAYS;
		s->sum = n->sum;
		s->nth = n->nth;
		s->is = n->there ? COVER_READING : COVER_NONE;
		if (!n->there)
			return;
		if (!get(PICTURE_AT(key, way), sizeof(*p)) || p->note.key != key || p->note.check != cover_check(p->block, sizeof(p->block), check))
			return;
		memcpy(to, p->block, sizeof(p->block));
	}
	s->is = COVER_THERE;
}

/* ---------- what is in sight ---------- */

void covers_look(int top)
{
	int song = top >= COVER_SONG, end = song ? top + 1 : ntiles;
	uint32_t size = song ? cover_at.w : ntiles > 1 ? SMALL : COVER, now = (folder_rev + store_rev) * 128 + size;
	if ((unsigned)top >= COVER_BOOK) { /* no covers. coverbook.c has the place of the wallpaper, too */
		if (top < 0 && cover_part && !app)
			wall_back();
		return;
	}
	if (app_under)
		app_under = 2;
	covers_ready();
	if (covers.list != now) { /* the slots mean something else, or lie differently */
		if (covers.size != size) /* a single one that is larger has the room of all four */
			memset(covers.slot, 0, sizeof(covers.slot));
		covers.list = now;
		for (int k = 0; k < CSLOTS; k++)
			covers.slot[k].entry = 0;
		covers.size = (uint8_t)size;
		covers.job = 0;
	}
	for (int i = top; i < end && i < top + CSLOTS; i++) {
		unsigned n = (unsigned)i % CSLOTS;
		struct slot *s = &covers.slot[n];
		uint32_t key = song || has_cover(i) ? cover_key(i) : 0;
		if (s->entry == i + 1 && s->key == key)
			continue;
		if (covers.job > CSLOTS || covers.job == n + 1) /* what is in sight comes first */
			covers.job = 0;
		covers_wait = 1;
		s->sure = !key;
		if (!key || s->key != key || s->save == AGAIN) {
			s->key = key;
			covers_line[n][0] = 0;
			s->save = 0;
			if (s->entry != i + 1 || s->is != COVER_THERE) /* the next song has often the same: until that is known, it stays */
				s->is = key ? COVER_READING : COVER_NONE;
			if (key && top < COVER_FILM)
				remember(s, &cover_blocks[n * SMALL_BLOCKS]);
		}
		s->entry = (int16_t)(i + 1);
	}
}

#ifdef SIM
const struct cover_part *sim_cover(int which); /* sim.c: what is loaded, and its variables, as on the player */
static const struct cover_part *part;
static int bring(int which) { return (part = sim_cover(which)) != 0; }
#else
extern uint8_t art_wall[], __cover_most[]; /* link.ld */
#define part ((const struct cover_part *)(const void *)art_wall)
static int bring(int which)
{
	static char name[] = "NOCCOVE0APP";
	name[7] = (char)('0' + which);
	return load(name, art_wall, (uint32_t)__cover_most) && part->magic == COVER_MAGIC;
}
#endif

void cover_tell(int top)
{
	if (cover_part == BOOK)
		part->work(~top);
}

int cover_step(int top)
{
	static uint8_t next;
	uint32_t t0 = clock_ms();
	int r = GO;
	covers_look(top);
	if (top < 0 || broken)
		return -1;
	if (!cover_part) { /* something else was there */
		covers.job = 0;
		next = FIND;
	}
	disk_watch = beside;
	do {
		player_fill(); /* nothing begins while the song is short of data */
		if (next != cover_part) {
			cover_part = next;
			if (!bring(next)) {
				broken = 1;
				covers_drop();
				wall_back();
				r = IDLE;
				break;
			}
		}
		r = part->work(top);
		wdt_feed();
		if (r && r <= COVER_PARTS) {
			next = (uint8_t)r;
			r = GO;
		}
	} while (r == GO && clock_ms() - t0 < 30 && !(key_inject = (uint32_t)keys_poll()));
	disk_watch = 0;
	return r - DRAW; /* below 0: nothing to draw */
}
