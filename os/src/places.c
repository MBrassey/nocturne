/* See places.h. A recording is known by its name and size, in whatever folder it is, and by its storage. */
#include <string.h>
#include "places.h"
#include "app.h"
#include "codec.h"
#include "fs.h"
#include "hw.h"
#include "lang.h"
#include "library.h"
#include "player.h"
#include "settings.h"
#include "ui.h"

/* The last ones, in the same order: the file does not have them before the next save */
struct place latest[LATEST];

static uint32_t sum(const struct place_table *b) { return sum_until(b, sizeof(b->p)); }
static uint32_t size(void) { return (uint32_t)f_size(&song_file); }
static uint32_t grain(void) { return (size() >> 14) + 1; } /* .part counts these */
static uint32_t song_key(void) { return place_key(name_sum(play_name, 32), size(), store_of(song.path)); }

/* the one with this key among n, or 0 */
static struct place *find(struct place *p, int n, uint32_t key)
{
	for (; n; n--, p++)
		if ((p->key ^ key) < 16)
			return p;
	return 0;
}

/* It is the first one now. If it was not there, the last one makes room. */
static void put(struct place *p, int n, struct place now)
{
	const struct place *was = find(p, n - 1, now.key);
	memmove(p + 1, p, was ? (size_t)((const char *)was - (const char *)p) : (size_t)(n - 1) * sizeof(*p));
	*p = now;
}

/* What the file holds; nothing, if it is new or damaged. 0 = it cannot be read now, so nobody knows what would be written over */
static int table_read(struct place_table *b)
{
	FRESULT r = FR_OK;
	UINT n;
	FIL f;
	for (int i = 0; i < 2 && r != FR_NO_FILE; i++) {
		r = own_open(&f, PLACES_OF_SONGS, FA_READ);
		if (r == FR_OK) {
			f_lseek(&f, i * 512);
			r = f_read(&f, b, 512, &n);
		}
		if (r == FR_OK && n == 512 && b->sum == sum(b))
			return 1;
	}
	memset(b, 0, sizeof(*b));
	return r == FR_OK || r == FR_NO_FILE;
}

/* Its folder or its kind says that it is to be listened to like a book. */
static int spoken(void)
{
	uint32_t last = 0; /* four letters */
	for (const uint8_t *s = (const uint8_t *)song.path; *s; s++) {
		if (*s > '-' && *s != '_') /* "Audio books" */
			last = last << 8 | *s | 32; /* small ones */
		if (last == 0x696f626f /* aud iobo ok */ || last == 0x706f6463 /* podc ast */ || last == 0x2e6d3462 /* .m4b */)
			return 1;
	}
	return 0;
}

void place_note(void)
{
	struct place now = { song_key() | set.speed, set.secs, (set.pos + grain() / 2) / grain() };
	int known = !!find(latest, LATEST, now.key);
	if (set.secs < 30 ? set.secs || !known : !known && player_total_secs < 15 * 60 && !spoken())
		return; /* hardly begun, or none of those */
	if (set.secs + 30 > player_total_secs && player_total_secs) /* only the end is missing */
		now.secs = 0;
	put(latest, LATEST, now);
}

void place_recall(void)
{
	struct place_table b;
	uint32_t key = song_key();
	if (player_resume_pos | player_resume_secs)
		return;
	const struct place *p = find(latest, LATEST, key);
	if (!p && table_read(&b))
		p = find(b.p, PLACES_KEPT, key);
	if (!p)
		return;
	put(latest, LATEST, *p); /* place_note() knows it, too */
	p = latest;
	if (!set.speed && (p->key & 15) < TEMPOS)
		set.speed = p->key & 15;
	if (!p->secs)
		return;
	player_resume_secs = p->secs;
	player_resume_pos = p->part * grain();
	char t[16];
	time_str(t, p->secs);
	tr_put(scratch, "From _", t);
	app_say(scratch);
}

AT_SETTINGS void places_save(void)
{
	struct place_table b;
	UINT n;
	FIL f;
	if (!latest[0].key || !table_read(&b)) /* it may be another card by now, with places of its own */
		return;
	uint32_t old = b.sum;
	for (int i = LATEST; i--;)
		if (latest[i].key)
			put(b.p, PLACES_KEPT, latest[i]);
	b.sum = sum(&b);
	player_fill();
	if (b.sum == old || own_open(&f, PLACES_OF_SONGS, FA_WRITE | FA_OPEN_ALWAYS) != FR_OK)
		return;
	FSIZE_t was = f_size(&f);
	for (int i = 0; i < 2; i++)
		write_well(&f, &b, 512, &n);
	f_done(&f, was);
}
