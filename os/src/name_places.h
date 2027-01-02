/* The places where songs, films and books were left are kept by name and size, or by a sum of both: they go along with a new name, and those of
 * songs also from one storage to the other. Part of namejob.c. */

/* Each of these files has sectors that count by themselves. */
static void in_one(const char *name, int (*change)(void *))
{
	FIL f;
	UINT n;
	if (lost || !name || !can_write(store_of(name)))
		return;
	if (f_open(&f, name, FA_READ | FA_WRITE) != FR_OK)
		return;
	for (uint32_t at = 0; f_read(&f, old, 512, &n) == FR_OK && n == 512; at += 512) {
		music();
		if (!change(old))
			continue;
		hush(store_of(name));
		if (f_lseek(&f, at) != FR_OK || f_write(&f, old, 512, &n) != FR_OK)
			break;
	}
	f_done(&f, f_size(&f));
}
static void in_file(const char *name, int (*change)(void *))
{
	name = own_file(name);
	in_one(name, change);
	in_one(other_file(name), change);
}

static uint32_t name_was, name_is; /* sums */

/* The places in songs are in two files, with two tables in each. They are in memory meanwhile: a folder that goes to the other storage may
 * have a thousand songs. */
enum { TABLES = 4 };
static struct place_table *const kept = (struct place_table *)full;
static int table;
static int take_table(void *sector)
{
	if (table < TABLES)
		memcpy(&kept[table++], sector, sizeof(*kept));
	return 0;
}
static int put_table(void *sector)
{
	struct place_table *t = sector;
	const struct place_table *now = &kept[table];
	if (table++ >= TABLES || t->sum != sum_until(t, sizeof(t->p)) || !memcmp(t->p, now->p, sizeof(t->p)))
		return 0;
	memcpy(t->p, now->p, sizeof(t->p));
	t->sum = sum_until(t, sizeof(t->p));
	return 1;
}

/* This song was known by its old name there, or by the storage that it came from, unless it is still in `path`, too: it was stopped then. */
static void of_song(void)
{
	uint32_t before = place_key(name_was, size, store_of(was)), now = place_key(name_is, size, store_of(is));
	int gone = !GOES;
	for (int i = -1; i < table; i++) {
		struct place *p = i < 0 ? latest : kept[i].p;
		for (int n = i < 0 ? LATEST : PLACES_KEPT; n--; p++)
			if ((p->key ^ before) < 16 && (gone || (gone = !there(path))))
				p->key = now | (p->key & 15);
	}
}

/* It has come from the other storage */
static void has_come(const char *p)
{
	if (!player_supported(p) || !before(path, p))
		return;
	name_was = name_is = name_sum(path_name(path), 32);
	size = (uint32_t)fno.fsize;
	of_song();
}

static void in_files_of_songs(int (*change)(void *))
{
	table = 0;
	in_file(PLACES_OF_SONGS, change);
}

static int in_films(struct places *t)
{
	int n = 0;
	for (int i = 0; i < FILMS; i++)
		if (t->of[i].film == film_key(name_was, size)) {
			t->of[i].film = film_key(name_is, size);
			n++;
		}
	return n;
}

/* In their file there is also the path of the last one: Videos opens there */
static int in_film_file(void *sector)
{
	struct places *t = sector;
	char *path = (char *)(t + 1);
	int n = t->sum == places_sum(t) ? in_films(t) : 0, room = 512 - (int)sizeof(*t), folder = (int)strlen(file_dir);
	if (n)
		t->sum = places_sum(t);
	path[room - 1] = 0;
	if (n && !memcmp(path, file_dir, (size_t)folder) && !strcmp(path_name(path), file_name) && folder + (int)strlen(job.to) + 2 <= room)
		path_join(path, file_dir, job.to);
	return n;
}

static int of_book(struct head *h)
{
	if (h->name != name_was || h->size != size)
		return 0;
	h->name = name_is;
	return 1;
}
static int in_books(void *sector)
{
	struct book_record *t = sector;
	if (t->sum != record_sum(t) || !of_book(&t->h))
		return 0;
	t->sum = record_sum(t);
	return 1;
}

/* All that has gone to the other storage: its songs are known by their storage, too. Films and books are not. */
static void places_there(void)
{
	FIL f;
	in_files_of_songs(take_table);
	if (job.folder) {
		through(is, 0, has_come);
	} else if (f_open(&f, is, FA_READ) == FR_OK) {
		fno.fsize = f_size(&f);
		has_come(is);
	}
	in_files_of_songs(put_table);
}

static void places_too(void)
{
	name_was = name_sum(file_name, 32);
	name_is = name_sum(job.to, 32);
	if (player_supported(file_name)) {
		in_files_of_songs(take_table);
		of_song();
		in_files_of_songs(put_table);
	}
	if (is_kind(VIDEOS, file_name)) {
		in_films(&places);
		in_file(PLACES_FILE, in_film_file);
	}
	if (is_kind(BOOKS, file_name)) {
		for (int i = 0; i < KEPT; i++)
			of_book(&books_kept.book[i].h);
		in_file(BOOK_PLACES, in_books);
	}
}
