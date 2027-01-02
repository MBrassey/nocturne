/* Goes through all folders of both storages, and writes down what is there: a walk, and for each song that is new a note (bigtabs.h). Part of
 * bigapp.c, and with what reads the names of songs (libtags.h) one of its parts that take turns in memory.
 *
 * Each folder and song is compared with the walk of last time, where they follow each other in the same order. While nothing differs, nothing
 * is written. What comes behind its end is added there: so the first walk can be left at any time, and the next one soon gets to where that
 * ended. If something differs before, a second file is begun with what was the same up to there, and is the one that counts when the walk is
 * over. If that is left unfinished, the next walk is compared with it first, and goes on with it in the same way.
 *
 * No file here is ever made shorter: exFAT has the clusters free before the folder knows of it, and were the power to go just then, both this
 * file and what is written later would have them. So a shorter walk ends with an entry without a note, and behind it is what was there before. It
 * may be met if a walk is left unfinished; but what an entry says is true as long as there are the same notes, so nothing comes of that.
 *
 * What a walk refers to is on the card before it: first the notes are written, then the walk. */

#define DEEP 12 /* levels of folders */
#define PLACED (1u << 31) /* in an entry of the walk: this is a folder, whose songs follow */
#define SECOND 1          /* of the two files: the one that is begun when something differs */
#define ENTRIES 128       /* of the walk are collected before they are written */

static struct walk {
	struct level {           /* a folder that it is in */
		uint32_t cluster, size;
		uint32_t at;         /* there it goes on */
		uint32_t first;      /* + 1: there the first folder in it is; 0 = there is none */
		uint16_t end;        /* so long is its path */
		uint8_t stat, down;  /* down = its songs are done, now come those in its folders */
	} level[DEEP + 1];
	DIR in;                  /* the folder of the last level.. */
	int deep, kind;          /* ..which is this one, and the songs that count there: music_in() */
	int store;               /* the next storage */
	uint32_t songs, folders, sum;
	uint32_t n;              /* the entry that comes next, with those that are not written yet */
	uint32_t pos;            /* in the old walk: what is expected next */
	uint32_t begin, matched; /* there the songs of this folder begin, 0 = it was not there; so many of them have been met */
	uint32_t path_sum, folder; /* of this folder: its sum, and its note once a song in it was met */
	uint32_t before;         /* the note of the song before, if it has kept it. Else its album is in `last` */
	uint32_t copy, copied;   /* so much of the old walk belongs into the second file; and is there */
	uint32_t turn;           /* of the first one, * 2, + 1 = it is complete (bigtabs.h) */
	uint32_t note_size;      /* so long the file of the notes is.. */
	uint32_t noted, fresh;   /* ..and so much is still to be written: bytes of notes, entries of the walk */
	uint8_t with, two;       /* which file it is compared with, and to which it writes */
	uint8_t writes;          /* it differs from that */
	uint8_t lost;            /* the place of this folder in the old walk has to be looked for */
	uint8_t bad;             /* the card failed, or is full */
	struct excerpt old;
	FIL file[2];
	uint8_t last[NAME_ENTRY]; /* the album of the song before: its key, and whose it is */
	char path[256];
	uint32_t entries[ENTRIES][2];
	uint8_t notes[4096];
	uint8_t window[2048];
} *const w = (void *)pool;
_Static_assert(sizeof(struct walk) <= sizeof(pool), "walk");

/* 0 = the walk ends before it */
ALSO(TAGS) static const uint32_t *old_entry(uint32_t i)
{
	const uint32_t *p = (const void *)excerpt_at(&w->old, i * 8, 8);
	w->bad |= !p && i * 8 < w->old.size;
	return p && p[1] ? p : 0;
}

/* A file that begins with SIGN, and its turn. If it is not there: turn = 0 leaves it at that, and any other makes a new one of this turn.
 * 0 = it is not there, or cannot be written. This one is always in memory, as the part is full */
static uint32_t open_signed(FIL *f, const char *path, uint32_t turn)
{
	uint32_t head[2] = { 0 };
	UINT n;
	if (f_open(f, path, FA_READ | FA_WRITE | FA_OPEN_ALWAYS * !!turn) != FR_OK || f_read(f, head, sizeof(head), &n) != FR_OK)
		return 0;
	if (head[0] == SIGN && head[1])
		return head[1];
	head[0] = SIGN;
	head[1] = turn;
	return turn && f_open(f, path, FA_READ | FA_WRITE | FA_CREATE_ALWAYS) == FR_OK && write_well(f, head, sizeof(head), &n) == FR_OK && sync_well(f)
		? turn : 0;
}

/* Which of the two is compared: the second one as long as it is right, for it is newer. Two parts do that, so it is in both */
static inline __attribute__((always_inline)) void compare(int which)
{
	w->old = (struct excerpt){ .file = &w->file[which], .in = w->window, .room = sizeof(w->window), .size = (uint32_t)f_size(&w->file[which]) & ~7u,
		.reads = 1 << 30 };
	w->with = (uint8_t)which;
}

/* Everything from the start. 0 = nothing can be written. The part that goes through the folders is full, so this one is where there is room */
PART(PAGE) static int begin_walk(void)
{
	HERE(PAGE);
	memset(w, 0, offsetof(struct walk, entries));
	w->deep = -1;
	w->n = w->pos = 1; /* the first entry is the head */
	if (!open_signed(&my.note_file, NOTES_FILE, 1))
		return 0;
	w->note_size = my.notes.size = ((uint32_t)f_size(&my.note_file) + 3) & ~3u;
	uint32_t turn[2];
	for (int i = 0; i < 2; i++) {
		if (w->note_size == 8) /* without them it says nothing */
			f_unlink(walk_file(i));
		turn[i] = open_signed(&w->file[0], walk_file(i), 0);
	}
	my.walk = turn[1] > turn[0]; /* the newer one; if that was left unfinished it is the second one */
	int second = turn[0] && turn[1] && !(turn[my.walk] & 1);
	my.walk ^= second;
	w->turn = open_signed(&w->file[0], walk_file(my.walk), 2);
	compare(second && open_signed(&w->file[SECOND], walk_file(my.walk + 1), 0));
	return w->turn > 0;
}

/* ---------- what is written ---------- */

ALSO(TAGS) static int put_at(FIL *f, uint32_t at, const void *from, uint32_t n)
{
	UINT done;
	return f_lseek(f, at) == FR_OK && write_well(f, from, n, &done) == FR_OK && done == n;
}

ALSO(TAGS) static int put_notes(void)
{
	uint32_t n = w->noted;
	if (n && !put_at(&my.note_file, w->note_size, w->notes, n))
		return 0;
	w->noted = 0;
	my.notes.size = w->note_size += n;
	return 1;
}

/* All that has been collected. 0 = it cannot be written */
PART(TAGS) static int put_all(void)
{
	FIL *f = &w->file[w->two];
	uint32_t n = w->fresh;
	HERE(TAGS);
	if (!put_notes())
		return 0;
	if (n && (!sync_well(&my.note_file) || !put_at(f, (w->n - n) * 8, w->entries, n * 8) || !sync_well(f)))
		return 0;
	w->fresh = 0;
	return 1;
}

/* From here on it is another walk than the one it is compared with */
ALSO(TAGS) static void differs(void)
{
	w->writes = 1;
	if (w->with == SECOND) { /* this one was left unfinished: what it does not have comes from the last whole one, if that has it */
		w->two = 1;
		compare(0);
		w->pos = 1;
		w->begin = 0;
		w->lost = 1;
	} else if (old_entry(w->n)) {
		w->two = 1;
		w->copy = w->n * 8;
		w->copied = 8;
		const uint32_t turn = (w->turn | 1) + 1;
		w->bad |= !open_signed(&w->file[SECOND], walk_file(my.walk + 1), 2) || !put_at(&w->file[SECOND], 4, &turn, 4);
	}
}

/* The next entry of the walk */
ALSO(TAGS) static void emit(uint32_t mark, uint32_t ref)
{
	const uint32_t is[2] = { mark, ref }, *was;
	w->sum += check(is, sizeof(is));
	++*(ref & PLACED ? &w->folders : &w->songs);
	if (!w->writes) {
		was = old_entry(w->n);
		if (was && !memcmp(was, is, sizeof(is))) {
			w->n++;
			return;
		}
		differs();
	}
	memcpy(w->entries[w->fresh++], is, sizeof(is));
	w->n++;
}

/* A note: of the song in `tag`, or of the folder. Returns its place */
ALSO(TAGS) static uint32_t write_note(uint32_t mark, int song)
{
	if (w->noted > sizeof(w->notes) - NOTE - NAMES * NAME - 256 - 4 && !put_notes()) {
		w->bad = 1;
		w->noted = 0;
	}
	struct note *p = (void *)(w->notes + w->noted);
	char *s = p->text;
	memset(p, 0, NOTE);
	p->mark = mark;
	if (song) {
		p->number = (uint16_t)((tag.number[1] & 15) << 12 | (int)least(tag.number[0], 4095));
		p->folder = w->folder;
		memcpy(p->owner, w->last + NAME_KEY, 8);
		for (int f = ARTIST; f < NAMES; f++) {
			strcpy(s, name(f));
			s += strlen(s) + 1;
		}
	}
	strcpy(s, song ? fno.fname : w->path);
	s += strlen(s) + 1;
	while ((s - (char *)p) % 4)
		*s++ = 0;
	uint32_t n = (uint32_t)(s - (char *)p);
	p->bytes = (uint16_t)(n | (song ? tag.number[VARIOUS] : PLACE));
	p->check = check(&p->mark, n - 4);
	w->noted += n;
	return (w->note_size + w->noted - n) / 4;
}

/* ---------- what was there last time ---------- */

/* Where the old walk has this folder; 0 = it is new. Most follow each other as they did. Others are found by the table of folders. If that is not
 * of this walk, as something happened before new ones were made, it helps to look a little further. */
ALSO(TAGS) static uint32_t old_folder(void)
{
	const uint32_t *p;
	uint32_t i = w->pos, k;
	if (w->writes && !w->two) /* behind its end: nothing is left there */
		return 0;
	if ((p = old_entry(i)) && p[0] == w->path_sum && p[1] & PLACED)
		return i;
	k = edge4(PATHS, 0, ix.t[PATHS].n, 0, w->path_sum, 0);
	const uint8_t *is = at(PATHS, k);
	if (big4(is) == w->path_sum) {
		k = big4(is + 4);
		if ((p = old_entry(k)) && p[0] == w->path_sum && p[1] & PLACED)
			i = k;
	}
	for (k = 0; k < 4096 && (p = old_entry(i)); k++, i++)
		if (p[0] == w->path_sum && p[1] & PLACED) { /* two paths may have the same sum */
			const struct note *note = note_of(p[1] & ~PLACED);
			return note && !strcmp(note->text, w->path) ? i : 0;
		}
	return 0;
}

/* The first song of a folder has been met: the folder comes before it */
ALSO(TAGS) static void enter(void)
{
	uint32_t i = old_folder();
	if (!i && w->with == SECOND) {
		differs();
		i = old_folder();
	}
	w->lost = 0;
	w->folder = i ? old_entry(i)[1] & ~PLACED : write_note(w->path_sum, 0);
	w->begin = i ? w->pos = i + 1 : 0;
	w->matched = w->before = 0;
	memset(w->last, 255, sizeof(w->last)); /* no name is like that */
	emit(w->path_sum, w->folder | PLACED);
}

/* The note of the song of this folder that has this mark; 0 = it is new. It is looked for from the last one on, and once around if some
 * were left out. */
ALSO(TAGS) static uint32_t known(uint32_t mark)
{
	uint32_t i;
	if (w->lost && (i = old_folder()))
		w->begin = w->pos = i + 1;
	w->lost = 0;
	i = w->pos;
	if (w->begin)
		do {
			const uint32_t *p = old_entry(i++);
			if (!p || p[1] & PLACED) {
				if (w->pos - w->begin == w->matched)
					break;
				i = w->begin;
			} else if (p[0] == mark) {
				w->pos = i;
				w->matched++;
				return p[1];
			}
		} while (i != w->pos);
	return 0;
}

/* ---------- going through the folders ---------- */

/* Reading has failed there: at a song, or at a place in a folder. After that everything begins again from what is on the card already, as the card may only
 * have lost its contact for a moment. But if it is the same place three times in a row, nobody can read that, and the next walk leaves it out. It goes on for
 * as long as that helps: only what has not come further than all before counts as one of the tries that are left. mark = 0: it was nothing of this, but the
 * song that plays could not be read, and no file is open any more */
ALSO(TAGS) static void failed(uint32_t mark)
{
	w->bad = 1;
	if (w->n > my.furthest) {
		my.furthest = w->n;
		my.tries = 0;
	}
	if (!mark)
		return;
	if (my.sick != mark)
		my.sickly = 0;
	my.sick = mark;
	if (++my.sickly == 3 && my.nevers < NEVER) {
		my.never[my.nevers++] = mark;
		my.furthest = 0;
		my.tries = my.sickly = 0;
	}
}

ALSO(TAGS) static uint32_t *hopeless(uint32_t mark)
{
	for (int i = 0; i < my.nevers; i++)
		if (my.never[i] == mark)
			return &my.never[i];
	return 0;
}

/* Goes on in the folder of this level. 0 = the card failed */
ALSO(TAGS) static int go_on(void)
{
	struct level *l = &w->level[w->deep];
	w->path[l->end] = 0;
	w->path_sum = name_sum(w->path, 32);
	w->kind = music_in(w->path);
	w->in.obj.sclust = l->cluster;
	w->in.obj.objsize = l->size;
	w->in.obj.stat = l->stat;
	FRESULT r = f_goto(&w->in, l->at);
	if (r == FR_INT_ERR) /* behind its end */
		w->in.sect = 0;
	return r == FR_OK || r == FR_INT_ERR;
}

/* What a new song says about itself goes to `tag`, or what its file is called if nobody can read it. 0 = it could not be read, and is new again next time */
ALSO(TAGS) static int ask(int there, uint32_t mark)
{
	char folder[NAME] = "";
	uint8_t key[NAME_KEY];
	strncpy(folder, strrchr(w->path, '/') + 1, NAME - 1);
	my.lists.have = 0; /* its place in memory is needed */
	no_names();
	if (hopeless(mark))
		there = 0, file.obj.fs = 0;
	look_into(folder);
	if (there && f_lseek(&file, 0) != FR_OK) {
		failed(file.err ? mark : 0);
		return 0;
	}
	COUNT(1);
	name_key(key, name(BAND));
	whose(le32(key));
	return 1;
}

/* The album of the song in `tag` goes to `last`: beside the song before it an album is the same one, whoever plays it */
ALSO(TAGS) static void its_album(void)
{
	uint8_t key[NAME_KEY];
	name_key(key, name(ALBUM));
	if (!memcmp(w->last, key, NAME_KEY))
		return;
	memcpy(w->last, key, NAME_KEY);
	name_key(key, name(ARTIST));
	uint32_t maker[2] = { le32(key), __builtin_bswap32(check(key, NAME_KEY)) };
	if (tag.number[VARIOUS])
		memset(maker, 0, 8);
	memcpy(w->last + NAME_KEY, maker, 8);
}

/* A song has been met. What tells it from others: its name, folder, size, and of its time what is the same in all parts of the world.
 * One that is known keeps its note. Only if it came behind another song last time, its album may be somebody else's now */
ALSO(TAGS) static void one_song(void)
{
	const uint32_t is[4] = { name_sum(fno.fname, 32), w->path_sum, (uint32_t)fno.fsize, (uint32_t)(fno.ftime >> 5 & 63) % 15 << 8 | (fno.ftime & 31) };
	uint32_t mark = check(is, sizeof(is)), ref, next;
	int there = f_found(&w->in, &file); /* now, as others are opened before it is read */
	if (!w->folder)
		enter();
	next = w->pos + 1;
	ref = known(mark);
	if (!ref && w->with == SECOND) {
		differs();
		next = 0;
		ref = known(mark);
	}
	if (!ref || w->pos != next || (!w->before && w->last[0] != 255)) {
		if (w->before) {
			names_of(w->before);
			name_key(w->last, name(ALBUM));
			memcpy(w->last + NAME_KEY, my.note.owner, 8);
		}
		if (!ref || !names_of(ref)) {
			ref = 0;
			if (!ask(there, mark))
				return;
		}
		its_album();
		if (ref && memcmp(my.note.owner, w->last + NAME_KEY, 8))
			ref = 0;
	}
	w->before = ref; /* 0 = it gets another note */
	emit(mark, ref ? ref : write_note(mark, 1));
	uint32_t *is_one = hopeless(mark);
	if (is_one && put_all()) /* from now on it has a note, and nobody asks it again. There may be more of them than `never` has room for */
		*is_one = my.never[--my.nevers];
}

/* A folder has been met, and its songs come now */
ALSO(TAGS) static void go_in(void)
{
	if (w->deep == DEEP || strlen(w->path) + strlen(fno.fname) > 253 || !f_found(&w->in, &file))
		return;
	for (int i = 0; i <= w->deep; i++)
		if (w->level[i].cluster == file.obj.sclust) /* on a damaged card one may be inside itself */
			return;
	w->level[w->deep].at = w->in.sect ? w->in.dptr : ~0u;
	path_join(w->path, w->path, fno.fname);
	w->level[++w->deep] = (struct level){ .cluster = file.obj.sclust, .size = (uint32_t)file.obj.objsize, .stat = file.obj.stat, .end = (uint16_t)strlen(w->path) };
	w->folder = 0;
	w->bad |= !go_on();
}

/* The next entry of a folder. 0 = that was all */
ALSO(TAGS) static int step(void)
{
	struct level *l = &w->level[w->deep];
	if (w->deep < 0) { /* the next storage: the player's own is always there and comes first */
		if (w->store == STORES)
			return 0;
		strcpy(w->path, w->store ? "/" : "1:/");
		int is = w->store++ ? CARD : OWN;
		if (!HAS(is) || (f_opendir(&w->in, w->path) != FR_OK && is == OWN))
			return 1;
		w->deep = 0;
		w->level[0] = (struct level){ .end = (uint16_t)strlen(w->path) };
		w->folder = 0;
		w->bad |= !go_on();
		return 1;
	}
	player_fill();
	uint32_t here = w->in.dptr, mark = w->path_sum ^ here;
	FRESULT r = FR_OK;
	*fno.fname = 0;
	if (!hopeless(mark)) /* else what follows in this folder is not to be had */
		r = f_readdir(&w->in, &fno);
	if (r != FR_OK) {
		failed(r == FR_INVALID_OBJECT ? 0 : mark);
		return 1;
	}
	if (!*fno.fname) { /* that was the last one: now what is in its folders, or back to the one that it is in */
		if (!l->down && l->first) {
			l->down = 1;
			l->at = l->first - 1;
			w->bad |= !go_on();
		} else if (--w->deep >= 0) {
			w->bad |= !go_on();
		}
	} else if (belongs(&w->in, w->kind)) {
		if (!(fno.fattrib & AM_DIR)) {
			if (!l->down && player_supported(fno.fname)) /* a playlist is no song */
				one_song();
		} else if (w->in.obj.sclust || !same_name(fno.fname, REC_DIR + 1)) { /* memos are no songs */
			if (l->down)
				go_in();
			else if (!l->first)
				l->first = here + 1;
		}
	}
	return 1;
}

/* What was found so far is on the card, for whoever makes the tables. 0 = it cannot be written */
ALSO(TAGS) static int put_down(void)
{
	my.songs = w->songs;
	my.folders = w->folders;
	my.sum = w->sum;
	return put_all();
}

/* All folders have been gone through. The file becomes what it should be, and the return value says whether the tables are of these songs */
ALSO(TAGS) static int walk_over(void)
{
	FIL *f = &w->file[w->two | w->with];
	if (!put_down())
		return FAILED;
	const uint32_t end[2] = { 0 };
	if (f_size(f) > w->n * 8 && (w->writes || old_entry(w->n)) && !put_at(f, w->n * 8, end, 8))
		return FAILED;
	if (w->two | w->with) /* the second one counts now */
		w->turn = (w->turn | 1) + 1, my.walk ^= 1;
	if (!(w->turn & 1)) {
		w->turn |= 1;
		if (!put_at(f, 4, &w->turn, 4))
			return FAILED;
	}
	if (!sync_well(f))
		return FAILED;
	f_close(f);
	return ix.whole && ix.songs == w->songs && ix.folders == w->folders && ix.sum == w->sum ? SAME : OTHERS;
}

/* The next piece of the walk. 0 = it is over, and my.walked says how that ended */
PART(TAGS) static int walk_on(void)
{
	HERE(TAGS);
	if (w->copied < w->copy) {
		uint32_t n = least(w->copy - w->copied, 1024);
		const uint8_t *p = excerpt_at(&w->old, w->copied, n);
		w->bad |= !p || !put_at(&w->file[SECOND], w->copied, p, n);
		w->copied += n;
	} else if (!step()) {
		my.walked = (uint8_t)walk_over();
		return 0;
	} else if (w->writes && !w->two && w->songs >= FIRST && w->songs / 8 >= ix.songs) { /* it takes long: meanwhile there is something to look at */
		my.walked = put_down() ? SOME : FAILED;
		return 0;
	} else if (w->fresh > ENTRIES - 4 && !put_all()) {
		w->bad = 1;
	}
	if (w->bad)
		my.walked = FAILED;
	return !w->bad;
}
