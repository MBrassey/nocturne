/* The radio's list of stations as it is in its file: whatever is in there, what comes out of it are stations; a list that is written
 * is the same when it is read again; and when the power goes away while it is written, it is the old one or the new one. */
#include <stdio.h>
#include <stdlib.h>
#include "../src/radioapp.c"

struct settings set;
uint32_t store_rev;
int stores, tape_on;
const char *khz_str(char *b, uint32_t khz) { sprintf(b, "%u.%u MHz", khz / 1000, khz / 100 % 10); return b; }
static int fails, tests;
#define CHECK(ok, ...) do { tests++; if (!(ok)) { fails++; printf("FAIL %s:%d ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static uint32_t seed = 1;
static uint32_t dice(uint32_t n) { seed = seed * 1664525u + 1013904223u; return (seed >> 8) % n; }

/* in memory of just this length, so that a step too far is noticed */
static void read_list(const char *text, size_t n)
{
	char *p = malloc(n + 1);
	memcpy(p, text, n);
	p[n] = 0;
	nstations = 0;
	stations_from(p);
	arrange();
	free(p);
}

static int sound(void)
{
	if (nstations < 0 || nstations > STATIONS || nshown > nstations)
		return 0;
	for (int i = 0; i < nstations; i++) {
		const struct station *s = &stations[i];
		int n = 8;
		if (freq(s) < 760 || freq(s) > 1080 || strong(s) > 4 || station_at(STATION_KHZ(s)) != s)
			return 0;
		if (!s->name[0]) {
			for (int k = 0; k < 8; k++)
				n -= !s->name[k];
			if (n)
				return 0;
			continue;
		}
		for (int k = 0; k < 8; k++) {
			uint8_t c = (uint8_t)s->name[k];
			if (c < ' ' || (c >= 0x7f && c < 0xa0))
				return 0;
		}
	}
	return 1;
}

static size_t written(char *to)
{
	char *p = to;
	for (int i = 0; i < nstations; i++)
		p = line_of(p, &stations[i]);
	return (size_t)(p - to);
}

static int same_again(void)
{
	static char text[sizeof(page.text)];
	static struct station was[STATIONS];
	int n = nstations;
	memcpy(was, stations, sizeof(was));
	size_t len = written(text);
	if (len + 32 > sizeof(page.text)) /* with the line above them */
		return 0;
	read_list(text, len);
	if (n != nstations)
		return 0;
	for (int i = 0; i < n; i++) {
		char a[20], b[20];
		radio_letters(a, was[i].name, 8); /* spaces around a name are not kept */
		radio_letters(b, stations[i].name, 8);
		if (a[0] != '+' && (was[i].at != stations[i].at || strcmp(a, b))) { /* after "+ " a name can be taken for the strength */
			printf("%u %x '%s' became %u %x '%s'\n", freq(&was[i]), was[i].at, a, freq(&stations[i]), stations[i].at, b);
			return 0;
		}
	}
	return 1;
}

static void one(const char *what, const char *text, int n, int khz, int stars, const char *name)
{
	char b[20];
	read_list(text, strlen(text));
	struct station *s = station_at((uint32_t)khz);
	radio_letters(b, s ? s->name : "", 8);
	CHECK(nstations == n && (!n || (s && !!(s->at & FAVOURITE) == stars && !strcmp(b, name))), "%s: %d stations, '%s'", what, nstations, b);
	CHECK(sound() && same_again(), "%s", what);
}

/* ---------- the file: what is kept of it if the power goes away after so many sectors ---------- */

static struct { char data[8192]; uint32_t size; int there, writes; } disk;
static int broken, on_card; /* it cannot be read for now; the player's own storage is closed, so it is on the card */
static int power = -1; /* sectors until then; -1 = it stays */
static uint32_t room = sizeof(disk.data); /* no file gets longer than that */
static int changed_there; /* and that is not noted yet */
static int stops(void) { disk.writes++; return power < 0 ? 0 : !power || !power--; }

const char *own_file(const char *name) { static char path[40] = "1:"; strcpy(path + 2, name); return path + 2 * on_card; }
FRESULT f_open(FIL *f, const TCHAR *path, BYTE mode)
{
	if (strcmp(path, on_card ? "/Radio.txt" : "1:/Radio.txt")) { /* the other storage is only asked if there is no list where it belongs. It has none */
		CHECK(!strcmp(path, on_card ? "1:/Radio.txt" : "/Radio.txt") && mode == FA_READ && (!disk.there || !disk.size), "%s", path);
		return FR_NO_FILE;
	}
	if (!disk.there && !(mode & FA_OPEN_ALWAYS))
		return FR_NO_FILE;
	if (!disk.there && !stops())
		disk.there = 1;
	f->obj.objsize = disk.size;
	f->fptr = 0;
	return FR_OK;
}
FRESULT f_read(FIL *f, void *to, UINT n, UINT *got)
{
	*got = n < f_size(f) - f->fptr ? n : (UINT)(f_size(f) - f->fptr);
	memcpy(to, disk.data + f->fptr, *got);
	return broken ? FR_DISK_ERR : FR_OK;
}
FRESULT f_lseek(FIL *f, FSIZE_t to)
{
	f->fptr = to < room ? to : room;
	if (f->fptr > f->obj.objsize) {
		f->obj.objsize = f->fptr;
		changed_there = 1;
	}
	return FR_OK;
}
FRESULT f_write(FIL *f, const void *from, UINT n, UINT *done)
{
	CHECK(!(n % 1024) && !(f->fptr % 1024) && f->fptr + n <= sizeof(disk.data), "whole sectors, also where they have 1024 bytes");
	n = n < room - f->fptr ? n : (UINT)(room - f->fptr);
	changed_there = 1;
	for (UINT i = 0; i < n; i += 512)
		if (!stops())
			memcpy(disk.data + f->fptr + i, (const char *)from + i, 512);
	*done = n;
	return f_lseek(f, f->fptr + n);
}
FRESULT f_sync(FIL *f)
{
	if (changed_there && !stops())
		disk.size = (uint32_t)f_size(f);
	changed_there = 0;
	return FR_OK;
}
FRESULT f_truncate(FIL *f) { f->obj.objsize = f->fptr; changed_there = 1; return FR_OK; }
FRESULT f_close(FIL *f) { return f_sync(f); }
void player_fill(void) { }

/* a list as the file has it, in text */
static void from_file(char *to)
{
	nstations = stations_new = 0;
	store_rev++;
	list_read();
	CHECK(sound() && !stations_new, "as it is read");
	to[written(to)] = 0;
}

static void any_list(void)
{
	nstations = 0;
	for (int n = (int)dice(STATIONS + 1); n; n--) {
		struct station s = { .at = (uint16_t)((760 + dice(321)) | dice(5) << 11 | (dice(4) ? 0 : FAVOURITE)) };
		for (int k = 0, len = (int)dice(9); k < len; k++)
			s.name[k] = (char)('A' + dice(26)); /* no spaces at the ends, which are not kept */
		for (int k = 7; s.name[0] && k && !s.name[k]; k--)
			s.name[k] = ' ';
		put(&s);
	}
	arrange();
}

static void power_cuts(void)
{
	static char old[4097], new[4097], now[4097], next[4097];
	stores = 1 << OWN;
	for (int round = 0; round < 600 && fails < 9; round++) {
		int kind = round % 3, steps = 0, olds = 0; /* no file yet; one from a computer; one of ours */
		memset(&disk, 0, sizeof(disk));
		any_list();
		stations_new = 1;
		list_write(); /* what the storage held there earlier: another file of ours */
		disk.size = disk.there = 0;
		if (kind) {
			any_list();
			disk.there = 1;
			disk.size = (uint32_t)written(disk.data);
		}
		from_file(old);
		if (kind == 2) {
			stations_new = 1;
			list_write();
			from_file(now);
			CHECK(disk.size == 2 * COPY && !strcmp(old, now), "the same as from a computer");
		}
		any_list();
		new[written(new)] = 0;
		typeof(disk) was = disk;
		struct station all[STATIONS];
		int n = nstations;
		char letter = mark;
		memcpy(all, stations, sizeof(all));
		for (int cut = 0; cut <= steps; cut++) {
			disk = was;
			mark = letter;
			memcpy(stations, all, sizeof(all));
			nstations = n;
			stations_new = 1;
			power = cut;
			disk.writes = 0;
			list_write();
			power = -1;
			steps = disk.writes;
			from_file(now);
			int is_new = !strcmp(now, new);
			CHECK(is_new || !strcmp(now, old), "round %d, after %d of %d sectors: %s\nold: %s\nnew: %s", round, cut, steps, now, old, new);
			CHECK(is_new || cut < steps, "all is written");
			olds += !is_new;
			any_list();
			next[written(next)] = 0;
			stations_new = 1;
			list_write();
			from_file(now);
			CHECK(!strcmp(now, next), "round %d: the next one after that", round);
		}
		CHECK(steps == 10 + !kind && (olds || !strcmp(old, new)), "%d sectors", steps);
	}
}

/* The storage is full, before both copies are there: what it held there earlier, another file of ours, does not become part of the list. */
static void no_room(void)
{
	static char old[4097], new[4097], now[4097];
	stores = 1 << OWN;
	for (int round = 0; round < 200 && fails < 9; round++) {
		int kind = round % 2; /* no file yet; one from a computer */
		memset(&disk, 0, sizeof(disk));
		any_list();
		stations_new = 1;
		list_write();
		disk.size = disk.there = 0;
		if (kind) {
			any_list();
			disk.there = 1;
			disk.size = (uint32_t)written(disk.data);
		}
		from_file(old);
		any_list();
		new[written(new)] = 0;
		uint32_t was = disk.size, least = (was + 1023) / 1024;
		room = (least + dice(4 - least)) * 1024;
		int one_fits = !was && room >= COPY;
		stations_new = 1;
		list_write();
		room = sizeof(disk.data);
		CHECK(disk.size == (one_fits ? COPY : was), "round %d: %u bytes became %u", round, was, disk.size);
		from_file(now);
		CHECK(!strcmp(now, one_fits ? new : old), "round %d, no room: %s\nold: %s\nnew: %s", round, now, old, new);
	}
}

/* a list that cannot be read for a moment is not written over with what is known without it */
static void bad_contact(void)
{
	static char old[4097], now[4097];
	for (on_card = 0; on_card < 2; on_card++) {
		stores = on_card ? 1 << CARD : 1 << OWN;
		memset(&disk, 0, sizeof(disk));
		any_list();
		changed();
		from_file(old);
		typeof(disk) was = disk;
		broken = 1;
		nstations = 0;
		store_rev++;
		list_read();
		any_list();
		changed();
		list_write();
		CHECK(disk.size == was.size && disk.writes == was.writes && !memcmp(disk.data, was.data, sizeof(was.data)), "nothing was written");
		broken = 0;
		from_file(now);
		CHECK(old[0] && !strcmp(old, now), "and there it is again");
		any_list();
		now[written(now)] = 0;
		changed();
		from_file(old);
		CHECK(!strcmp(old, now), "from then on it is saved again");
	}
	on_card = 0;
}

int main(void)
{
	static const char good[] = "Radio stations. * = favorite\r\n* 101.9 ++++ NIGHT FM\r\n* 95.1 ++ Zo\xc3\xa9 \xc3\x9c" "ber\r\n88.3 +++ WAVE 88\r\n91.5 ++\r\n107.1 + 107.1\r\n76.0\r\n";
	one("as it is written", good, 6, 101900, 1, "NIGHT FM");
	one("accents", good, 6, 95100, 1, "Zo\xc3\xa9 \xc3\x9c" "ber");
	one("a name that is a number", good, 6, 107100, 0, "107.1");
	one("no name", good, 6, 91500, 0, "");
	one("nothing", "", 0, 0, 0, "");
	one("by hand", "101.9 Night", 1, 101900, 0, "Night");
	one("with a comma, tabs and too long a name", "\xef\xbb\xbf*\t101,90\tNight Radio FM\n", 1, 101900, 1, "Night Ra");
	one("a name with a plus", "88.3 +FM\n91.5 ++++ +FM\n", 2, 91500, 0, "+FM");
	one("..without a strength", "88.3 +FM\n91.5 ++++ +FM\n", 2, 88300, 0, "+FM");
	one("lines as other systems end them", "88.3 A\r91.5 B\n\n\r\n99 C", 3, 99000, 0, "C");
	one("letters that it does not have", "88.3 \xd0\x9c\xe6\x97\xa5\xf0\x9f\x98\x80 1\n", 1, 88300, 0, "??? 1");
	one("half a letter", "88.3 A\xc3", 1, 88300, 0, "A?");
	one("what is no station", "hello\n12.5 a\n108.1 b\n75.9 c\n4294967384.3 d\n-1\n. 5\n88.3.4 e\n", 1, 88300, 0, ".4 e");
	one("twice, and what is known of it comes together", "88.3 ++\n* 88.3 Wave\n88.3 +++ Sun\n", 1, 88300, 1, "Wave");
	{
		static char many[60 * 40];
		size_t n = 0;
		for (int i = 0; i < 60; i++) {
			snprintf(many + n, 60, "%s%d.%d %.*s N%d\n", i == 59 ? "* " : "", 88 + i / 10, i % 10, 1 + i % 4, "++++", i);
			n += strlen(many + n);
		}
		read_list(many, n);
		CHECK(nstations == STATIONS && station_at(93900) && !station_at(88000) && station_at(88300) && sound(), "of too many the strongest stay, and favourites");
		CHECK(shown[0] < STATIONS && stations[shown[0]].at & FAVOURITE && freq(&stations[shown[1]]) < freq(&stations[shown[2]]), "their order");
	}
	set.region = AMERICA;
	read_list("88.3\n88.4\n76.5\n107.9\n", 20);
	CHECK(nstations == 4 && nshown == 2, "only those of the region are on show, the others are kept");
	set.region = JAPAN;
	arrange();
	CHECK(nshown == 3, "and there they are");
	set.region = ANYWHERE;

	static const char letters[] = "0123456789012345678901234567890123456789..,,**++++  \t\r\n\n\n\nAbz-\xc3\xbc\xc2\xa0\xff\x80\xe6\x97\xa5";
	for (int i = 0; i < 400000 && fails < 9; i++) {
		static char text[1200];
		size_t n = 1 + dice(i % 9 ? 300 : 1100);
		int kind = i % 3;
		for (size_t k = 0; k < n; k++)
			text[k] = kind == 1 ? letters[dice(sizeof(letters) - 1)] : kind ? (char)dice(256) : good[k % (sizeof(good) - 1)];
		for (int k = (int)dice(20); !kind && k; k--) { /* a good list that was damaged */
			size_t from = dice((uint32_t)n), to = dice((uint32_t)n), len = dice(30);
			if (dice(2) && from + len < n && to + len < n)
				memmove(text + to, text + from, len);
			else
				text[from] = (char)(dice(2) ? dice(256) : (uint32_t)letters[dice(sizeof(letters) - 1)]);
		}
		read_list(text, n);
		CHECK(sound(), "after text %d", i);
		CHECK(same_again(), "text %d is another when it is written", i);
	}
	power_cuts();
	no_room();
	bad_contact();
	printf(fails ? "stations_test: %d FAILED\n" : "stations_test: all passed (%d)\n", fails ? fails : tests);
	return fails != 0;
}
