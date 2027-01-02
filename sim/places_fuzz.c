/* places.c alone, against a plain list that does the same: many songs opened, heard, finished and moved in any order, the file saved
 * with every kind of failure, the power gone in the middle, cards exchanged, and files with anything in them.
 * places_fuzz AMOUNT SEED     AMOUNT: seconds, or so many thousand steps (300x) */
#include <stdio.h>
#include <stdlib.h>
#include "limit.h"
#include "../os/src/places.c"

/* ---------- what the player has around it ---------- */

struct settings set;
struct song song;
FIL song_file;
char play_name[256], scratch[300];
uint32_t player_total_secs, player_resume_pos, player_resume_secs;
int stores = 3;
static int own_writes = 1; /* the built-in storage can be written */
static char said[64];
void app_say(const char *s) { snprintf(said, sizeof(said), "%s", s); }
char *time_str(char *s, uint32_t secs) { return s + sprintf(s, "%u", secs); }
void player_fill(void) {}
int store_of(const char *p) { return p[0] == '1' && p[1] == ':' ? OWN : CARD; }
const char *own_file(const char *name)
{
	static char path[40] = "1:";
	strcpy(path + 2, name);
	return HAS(OWN) && own_writes ? path : HAS(CARD) ? path + 2 : 0;
}
FRESULT own_open(FIL *f, const char *name, BYTE how) { return f_open(f, own_file(name), how); }
uint32_t name_sum(const char *s, int bits)
{
	uint32_t h = 2166136261u;
	(void)bits;
	for (; *s; s++) h = (h ^ (uint8_t)*s) * 16777619u;
	return h;
}
uint32_t sum_until(const void *d, unsigned n)
{
	uint32_t h = 2166136261u;
	for (const uint8_t *p = d; n--; p++) h = (h ^ *p) * 16777619u;
	return h;
}

/* A file in each storage, and one on a card that is not in. `power`: so many more sectors are written, then nothing any more, and it
 * does not say so. */
static struct disk { uint8_t b[4096]; uint32_t n; int there; } disk[STORES + 1];
static int broken, power = -1, writes;
enum { OPENING = 1, READING, HALF, WRITING, SECOND, CLOSING, NKINDS }; /* what fails; HALF: the first half cannot be read */
FRESULT f_open(FIL *f, const TCHAR *path, BYTE mode)
{
	memset(f, 0, sizeof(*f));
	if (!path) return FR_INVALID_DRIVE;
	int s = store_of(path);
	if (!HAS(s) || strcmp(path + (s == OWN ? 2 : 0), "/A02OS.PLC")) abort();
	if (broken == OPENING) return FR_DISK_ERR;
	if (!disk[s].there && !(mode & FA_WRITE)) return FR_NO_FILE;
	if (!disk[s].there && power) disk[s].there = 1, disk[s].n = 0;
	f->obj.id = (WORD)s;
	return FR_OK;
}
FRESULT f_lseek(FIL *f, FSIZE_t to) { f->fptr = to; return FR_OK; }
FRESULT f_read(FIL *f, void *to, UINT n, UINT *got)
{
	int s = f->obj.id;
	uint32_t left = disk[s].n > f->fptr ? disk[s].n - (uint32_t)f->fptr : 0;
	*got = 0;
	if (broken == READING || (broken == HALF && !f->fptr)) return FR_DISK_ERR;
	*got = n < left ? n : left;
	memcpy(to, disk[s].b + f->fptr, *got);
	f->fptr += *got;
	return FR_OK;
}
FRESULT write_well(FIL *f, const void *from, UINT n, UINT *put)
{
	int s = f->obj.id;
	*put = 0;
	if (n != 512 || f->fptr % 512 || f->fptr > 512) abort();
	if (broken == WRITING || (broken == SECOND && f->fptr)) return FR_DISK_ERR;
	writes++;
	if (power && power--) {
		memcpy(disk[s].b + f->fptr, from, n);
		if (disk[s].n < f->fptr + n) disk[s].n = (uint32_t)f->fptr + n;
	} else {
		power = 0;
	}
	f->fptr += *put = n;
	return FR_OK;
}
FRESULT f_done(FIL *f, FSIZE_t was) { (void)f, (void)was; return broken == CLOSING ? FR_DISK_ERR : FR_OK; } /* that must not matter */

/* ---------- the lists ---------- */

struct want { uint32_t id, size; int store, speed; uint32_t secs, pos; }; /* pos: as exactly as the player knows it */
struct list { struct want w[PLACES_KEPT]; int n; };
static struct list now, kept[STORES + 1]; /* what is in memory, and what each file holds */

static uint32_t r(uint32_t n) { return n ? (uint32_t)random() % n : 0; }
#define MUST(ok) do { if (!(ok)) { printf("FAIL  places: line %d, seed %d, after %ld steps\n", __LINE__, seed, steps); exit(1); } } while (0)
static int seed;
static long steps;

static uint32_t key_of(const struct want *w)
{
	char name[32];
	sprintf(name, "song %u.mp3", w->id);
	return (name_sum(name, 32) + w->size * 2 + (uint32_t)w->store) << 4;
}
static int at(const struct list *l, const struct want *w)
{
	int i = 0;
	while (i < l->n && (l->w[i].id != w->id || l->w[i].size != w->size || l->w[i].store != w->store)) i++;
	return i;
}
static void first(struct list *l, struct want w, int most)
{
	int i = at(l, &w);
	if (i == most) i--;
	else if (i == l->n) l->n++;
	memmove(l->w + 1, l->w, (size_t)i * sizeof(w));
	l->w[0] = w;
}

static void same(const struct place *p, int n, const struct list *l)
{
	for (int i = 0; i < n; i++, p++) {
		const struct want *w = &l->w[i];
		if (i >= l->n) { MUST(!p->key); continue; }
		MUST(p->key == (key_of(w) | (uint32_t)w->speed) && p->secs == w->secs);
		MUST(p->part * ((w->size >> 14) + 1) == w->pos);
	}
}
/* the half of a file that counts, or 0 */
static const struct place_table *good(int s)
{
	const struct place_table *b = (const void *)disk[s].b;
	for (uint32_t i = 0; disk[s].there && i < 2; i++)
		if (disk[s].n >= 512 * (i + 1) && b[i].sum == sum(&b[i])) return b + i;
	return 0;
}
static void compare(void)
{
	same(latest, LATEST, &now);
	for (int s = 0; s <= STORES; s++) {
		MUST(!kept[s].n == !good(s));
		if (kept[s].n) same(good(s)->p, PLACES_KEPT, &kept[s]);
	}
}
static int in_file(void) { return own_writes && HAS(OWN) ? OWN : CARD; }
/* after a loss of power the other half can be an older one */
static int alike(int s) { return disk[s].n >= 1024 && !memcmp(disk[s].b, disk[s].b + 512, 512); }

/* What is in the files, and nothing else. */
static void start_again(void)
{
	broken = 0;
	power = -1;
	memset(latest, 0, sizeof(latest));
	now.n = 0;
	compare();
}

static struct want cur; /* the song that plays */
static int wild;        /* the file has not come about here: nothing to compare with */
static uint32_t rate, total, book;

static void open_song(void)
{
	static const char *const dir[] = { "/Music/A", "/Audiobooks", "/AUDIOBOOK/x", "/Music/Podcasts", "/Music/podiocasts", "/Music/iobook" };
	static char path[600];
	uint32_t where = r(6), last = set.speed;
	cur.id = r(90);
	cur.size = 1000 + cur.id % 7 * 91234567u + r(2); /* the same name with two sizes */
	cur.store = (int)r(2);
	rate = cur.size / 16000 + 1;
	total = r(8) ? 1 + cur.size / rate : 0;
	sprintf(play_name, "song %u.mp3", cur.id);
	sprintf(path, "%s%s/%s", cur.store ? "1:" : "", dir[where], play_name);
	song.path = path;
	book = where && where != 4;
	song_file.obj.objsize = cur.size;
	player_total_secs = total = cur.id % 3 ? total / 30 : total;
	set.speed = (uint8_t)(r(3) ? 0 : r(TEMPOS));
	last = set.speed;
	int asked = !r(5), follows = !r(5), to = in_file(), i = at(&now, &cur), here = i < now.n;
	broken = r(12) ? 0 : 1 + (int)r(3);
	if (!here) i = HAS(to) && !(broken == OPENING || broken == READING) ? at(&kept[to], &cur) : kept[to].n;
	if (broken == HALF && !alike(to)) broken = 0;
	player_resume_secs = asked ? 5 + r(100) : 0;
	player_resume_pos = follows ? FROM_START : player_resume_secs;
	uint32_t secs = player_resume_secs, pos = player_resume_pos;
	said[0] = 0;
	place_recall();
	broken = 0;
	if (wild) {
		MUST(set.speed < TEMPOS && player_resume_secs < 1u << 18);
		return;
	}
	if (asked || follows || i == (here ? &now : &kept[to])->n) {
		MUST(player_resume_secs == secs && player_resume_pos == pos && set.speed == last && !said[0]);
		return;
	}
	struct want w = (here ? &now : &kept[to])->w[i];
	first(&now, w, LATEST);
	MUST(set.speed == (last ? last : (uint32_t)w.speed));
	MUST(player_resume_secs == w.secs && !said[0] == !w.secs);
	if (w.secs) {
		char s[64];
		sprintf(s, "From %u", w.secs);
		MUST(!strcmp(s, said) && player_resume_pos == w.pos);
	}
}

static void heard(int end)
{
	set.secs = end ? 0 : r(4) ? r(total + 1) : r(60);
	set.pos = end ? 0 : set.secs * rate < cur.size ? set.secs * rate : cur.size - 1;
	if (!r(4)) set.speed = (uint8_t)r(TEMPOS);
	int known = at(&now, &cur) < now.n;
	uint32_t s = set.secs;
	place_note();
	if (s && s < 30) return; /* hardly begun: as it was */
	if (!known && (!s || (total < 900 && !book))) return;
	cur.speed = set.speed;
	cur.secs = total && s + 30 > total ? 0 : s;
	uint32_t step = (cur.size >> 14) + 1;
	cur.pos = (set.pos + step / 2) / step % 16384 * step;
	first(&now, cur, LATEST);
}

static void save(void)
{
	int to = in_file(), before = writes;
	if (!HAS(to) || !now.n) {
		places_save();
		MUST(writes == before);
		return;
	}
	broken = r(8) ? 0 : 1 + (int)r(NKINDS - 1);
	if ((broken == HALF && !alike(to)) || (broken == READING && !disk[to].there)) broken = 0;
	power = r(12) ? -1 : (int)r(3);
	int cut = power;
	struct list then = kept[to]; /* what else the file knows */
	for (int i = now.n; i--;) first(&then, now.w[i], PLACES_KEPT);
	places_save();
	if (broken == OPENING || broken == READING || broken == WRITING || !cut)
		; /* as it was, and what it holds is not written over while nobody knows it */
	else if (writes > before) /* the first half at least */
		kept[to] = then;
	else
		MUST(good(to) && !memcmp(&then, &kept[to], sizeof(then))); /* nothing new */
	if (broken == OPENING || broken == READING) MUST(writes == before);
	if (cut >= 0) {
		if (!kept[to].n) disk[to].there = 0; /* it was only begun */
		start_again();
		return;
	}
	if (!broken) {
		before = writes;
		places_save();
		MUST(writes == before);
	}
	broken = 0;
	if (!kept[to].n) disk[to].there = 0;
}

/* Anything at all in the file: only what has the right sum counts, and it does no harm. */
static void rubbish(void)
{
	int s = in_file(), other = stores;
	struct place_table b[4];
	stores = 1 << s;
	start_again();
	wild = 1;
	for (int round = 0; round < 4; round++) {
		for (size_t i = 0; i < sizeof(b); i++) ((uint8_t *)b)[i] = (uint8_t)(r(3) ? random() : r(2) * 16);
		open_song();
		for (int i = 0; i < 4; i++) {
			if (r(2)) b[i].p[r(PLACES_KEPT)].key = song_key() | r(16); /* this one is in it, perhaps twice */
			if (r(2)) b[i].sum = sum(&b[i]);
		}
		disk[s].there = 1;
		disk[s].n = r(3) ? 1024 : r(sizeof(b) + 1);
		memcpy(disk[s].b, b, sizeof(b));
		memset(latest, 0, sizeof(latest));
		player_resume_secs = player_resume_pos = set.speed = 0;
		const struct place *p = good(s) ? find(((struct place_table *)good(s))->p, PLACES_KEPT, song_key()) : 0;
		place_recall();
		MUST(player_resume_secs == (p ? p->secs : 0) && set.speed < TEMPOS);
		for (int i = 0; i < 9; i++) {
			set.secs = r(total + 1);
			place_note();
			open_song();
		}
		places_save();
		if (latest[0].key) {
			MUST(good(s) == (void *)disk[s].b && !memcmp(good(s) + 1, good(s), 512));
			for (int i = 0; i < LATEST && latest[i].key; i++) MUST(!memcmp(&good(s)->p[i], &latest[i], sizeof(latest[i])));
		}
	}
	wild = 0;
	stores = other;
	kept[s].n = 0;
	disk[s].there = 0;
	start_again();
}

int main(int argc, char **argv)
{
	long files = 0, cuts = 0, full = 0;
	seed = argc > 2 ? atoi(argv[2]) : 1;
	srandom((unsigned)seed);
	open_song();
	for (unsigned long done = 0; go_on(argc > 1 ? argv[1] : "5", done); done++)
		for (int i = 0; i < 1000; i++, steps++) {
			switch (r(40)) {
			case 0: start_again(); cuts++; open_song(); break;
			case 1: stores = 1 + (int)r(3); own_writes = r(3) != 0; open_song(); break;
			case 2: if (!r(9)) { rubbish(); files++; open_song(); } break;
			case 3: case 4: case 5: case 6: save(); break;
			case 7: { /* another card, unnoticed */
				struct disk d = disk[CARD];
				struct list l = kept[CARD];
				disk[CARD] = disk[STORES], disk[STORES] = d;
				kept[CARD] = kept[STORES], kept[STORES] = l;
				save();
				break;
			}
			case 8: heard(1); break;
			case 9: case 10: case 11: case 12: case 13: case 14: case 15: open_song(); break;
			default: heard(0);
			}
			compare();
			full += kept[in_file()].n == PLACES_KEPT;
		}
	printf("ok    places: seed %d, %ld steps, %ld new starts, %ld files with anything in them, the file full in %ld\n", seed, steps, cuts, files, full);
}
