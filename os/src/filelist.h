/* What is in the folder on show: its entries in memory, in order. Part of files.c.
 *
 * An entry: its kind, its place in the folder (divided by 32), its size in short, its date, its name. The entries fill the pool from the
 * front; their order, two bytes each, from the back. Of a folder with more than that the ones around a certain one are
 * there, and moving past either end reads it again. */
#define POOL 11700
enum { KIND, PLACE, SIZE = PLACE + 3, DATE_AT = SIZE + 2, NAME = DATE_AT + 2 };
enum { A_FILE = 1, HIDDEN = 2, NEW = 4 }; /* KIND. NEW: the row behind all others that makes a new folder. It has this for a name: */
static const char last_name[] = "\xf4\x8f\xbf\xbf"; /* no letter comes after that one */
static uint16_t pool[POOL / 2];
static uint32_t used;
static int n, before, after;    /* entries here, and how many come before and after them */
static BRIEF char low[NAME + 256], high[NAME + 256]; /* the nearest of those */
static BRIEF char want[NAME + 256]; /* the entry it is about, or something like it: read_folder() comes next */
static char path[256];          /* the folder */
static WORD volume;             /* the storage it was read from, as long as that is not started anew */
static int damaged;             /* it could not be read to its end */

static char *ent(int i) { return (char *)pool + pool[POOL / 2 - 1 - i]; }
static uint32_t length(const char *e) { return NAME + strlen(e + NAME) + 1; }
static uint32_t place_of(const char *e)
{
	const uint8_t *p = (const uint8_t *)e + PLACE;
	return (p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16) * 32;
}

/* folders first */
static ALSO(FOLDER) int cmp(const char *a, const char *b)
{
	int d = (a[KIND] & A_FILE) - (b[KIND] & A_FILE);
	if (!d)
		d = name_cmp(a + NAME, b + NAME);
	return d ? d : memcmp(a + PLACE, b + PLACE, 3);
}

/* Entry i is one of those beyond the end from now on. */
static ALSO(FOLDER) void drop(int i, char *limit)
{
	char *e = ent(i);
	uint32_t at = (uint32_t)(e - (char *)pool), len = length(e);
	memcpy(limit, e, len);
	used -= len;
	n--;
	memmove(e, e + len, used - at);
	for (int j = 0; j < n; j++) {
		uint16_t *x = &pool[POOL / 2 - 1 - j];
		if (j >= i)
			*x = x[-1];
		if (*x > at)
			*x = (uint16_t)(*x - len);
	}
}

static ALSO(FOLDER) void add(const char *e, uint32_t len)
{
	int lo = 0, hi = n;
	memcpy((char *)pool + used, e, len);
	while (lo < hi) {
		int m = (lo + hi) / 2;
		if (cmp(e, ent(m)) < 0)
			hi = m;
		else
			lo = m + 1;
	}
	uint16_t *x = &pool[POOL / 2 - 1 - lo];
	memmove(&pool[POOL / 2 - 1 - n], &pool[POOL / 2 - n], (size_t)(n - lo) * 2);
	*x = (uint16_t)used;
	used += len;
	n++;
}

/* fno as an entry */
static ALSO(FOLDER) uint32_t make(char *e, uint32_t place)
{
	uint64_t size = fno.fsize;
	uint32_t ten = 0;
	for (; size > 999; ten++)
		size = (size + 5) / 10;
	size |= ten << 10;
	e[KIND] = (char)((fno.fattrib & AM_DIR ? 0 : A_FILE) | (fno.fattrib & (AM_HID | AM_SYS) || fno.fname[0] == '.' ? HIDDEN : 0));
	memcpy(e + PLACE, &place, 3);
	memcpy(e + SIZE, &size, 2);
	memcpy(e + DATE_AT, &fno.fdate, 2);
	strcpy(e + NAME, fno.fname);
	return length(e);
}

/* What can be opened: a folder, or a file for the player or one of the programs. Returns 1 + its kind, or 0 */
static int opens(const char *e)
{
	for (int k = MUSIC; k < KINDS; k++)
		if (!(e[KIND] & A_FILE) || is_kind(k == MUSIC ? music_in(path) : k, e + NAME))
			return 1 + k;
	return version_name(e + NAME) ? 1 + KINDS : 0; /* a new version of the system: updateapp.c */
}

static ALSO(FOLDER) uint64_t size_of(const char *e)
{
	uint32_t v = (uint8_t)e[SIZE] | (uint32_t)(uint8_t)e[SIZE + 1] << 8;
	uint64_t size = v & 1023;
	for (v >>= 10; v; v--)
		size *= 10;
	return size;
}

/* Is fno to be seen? Not what this system keeps for itself, nor a computer. at: 1 = at the top of the player's own storage, where the maker's
 * system has left its lists; 2 = and the folder beside them has nothing in it. */
static const char beside[] CONST(FOLDER) = "1:/Customize Playlist";
static const char unseen[] CONST(FOLDER) = OWN_FILES "System Volume Information\0" "$RECYCLE.BIN\0" "FOUND.00\0" ".Trash\0"
	".Spotlight-V100\0" ".fseventsd\0" "._\0";
static ALSO(FOLDER) int shown(int at)
{
	const char *name = fno.fname, *dot = strrchr(name, '.');
	return !among(unseen, name) && !(at && dot && same_name(dot, ".LIB")) && !(at > 1 && same_name(name, beside + 3));
}

static int below; /* so many of the entries here come before `want` */

/* One more: to its place, or only counted, if there is no room for all and it lies beyond either end of those that are here */
static ALSO(FOLDER) void take_in(const char *e, uint32_t len)
{
	if (before && cmp(e, low) < 0) {
		before++;
		return;
	}
	if (after && cmp(e, high) > 0) {
		after++;
		return;
	}
	while (used + len + 2 * (uint32_t)(n + 1) > sizeof(pool)) { /* the end that is further from `want` makes room */
		int out;
		if (below > n - below) {
			drop(0, low);
			below--;
			out = cmp(e, low) < 0;
			before += 1 + out;
		} else {
			drop(n - 1, high);
			out = cmp(e, high) > 0;
			after += 1 + out;
		}
		if (out)
			return;
	}
	below += cmp(e, want) < 0;
	add(e, len);
}

/* Behind all others the row that makes a new folder */
static ALSO(FOLDER) void add_last(char *e)
{
	memset(e, 0, NAME);
	e[KIND] = A_FILE | NEW;
	strcpy(e + NAME, last_name);
	while (used + NAME + sizeof(last_name) + 2 * (uint32_t)(n + 1) > sizeof(pool)) {
		drop(0, low);
		before++;
		below--;
	}
	add(e, NAME + sizeof(last_name));
}

/* Reads the folder. The row to be chosen is that of `want`, or of what comes in its place. */
static PART(FOLDER) void read_folder(void)
{
	HERE(FOLDER);
	static BRIEF char e[NAME + 256];
	uint32_t seen = 0;
	DIR d;
	int at = strcmp(path, "1:/") ? 0 : f_opendir(&d, beside) == FR_OK && f_readdir(&d, &fno) == FR_OK && !fno.fname[0] ? 2 : 1;
	FRESULT r = HAS(store) ? f_opendir(&d, path) : FR_NOT_READY;
	volume = r == FR_OK ? d.obj.id : 0;
	n = before = after = below = 0;
	used = 0;
	while (r == FR_OK && (r = f_readdir(&d, &fno)) == FR_OK && fno.fname[0]) {
		wdt_feed();
		player_fill();
		if (++seen == 1000)
			ui_message_now("Reading");
		if (shown(at) && (!picking || fno.fattrib & AM_DIR)) /* where to? Into a folder */
			take_in(e, make(e, f_place(&d) / 32));
	}
	damaged = r != FR_OK;
	if (!damaged && !picking && !after && writable(store))
		add_last(e);
	seen_rev = store_rev;
	rows = n + (picking != 0);
	sel = below < n ? below : n - 1;
	sel = sel < 0 || (picking && !want[NAME]) ? 0 : sel + (picking != 0);
	items = -1;
	inners = 0;
}

/* `want` stands for a folder or file of this name */
static void wanted(int kind, const char *name)
{
	want[KIND] = (char)kind;
	memset(want + PLACE, 0, 3);
	strcpy(want + NAME, name);
}
