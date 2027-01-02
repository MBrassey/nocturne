/* Copies, moves and deletes what was chosen in Files (files.h), and undoes what was cut short (filenote.h). */
#include "files.h"
#include "fileui.h"
#include "filewalk.h"
#include "filenote.h"
#include "recapp.h"
#include "style.h"

/* ---------- what is half done ---------- */

enum { RUN, SHOW, MEND, MOVED = APP_OVER };
static uint8_t page;    /* what is on show; MEND: somebody waits for a storage to be put in order; MOVED: nothing more, namejob.c comes next */
static uint32_t since;  /* the last time all was in order */

static int commit(DIR *d, uint32_t place)
{
	FIL f;
	if (f_settle(fs) != FR_OK || (d && f_openat(d, place, &f) != FR_OK))
		return 0;
	if (slots && d && note.folder != d->obj.sclust) { /* `path` leads through it */
		memset(old, 0, sizeof(old));
		memcpy(old, path, cut[deep] < sizeof(file_dir) ? cut[deep] : 0);
		if (!put(old, note.self - note.room, 1))
			return 0;
	}
	note.half = d != 0;
	if (d) {
		note.folder = d->obj.sclust;
		note.place = place;
		note.start = f.obj.sclust;
		note.size = f.obj.objsize;
	}
	note.n = 0;
	note.free = fs->free_clst;
	note.last = fs->last_clst;
	since = clock_ms();
	return head(1);
}

/* Deletes a piece of it. FR_TIMEOUT: there is more. Also after the last one it stays noted until the next commit(): undoing that
 * piece alone leads back to a half file. */
static FRESULT erase(DIR *d, uint32_t place)
{
	static DWORD run[64][2];
	FRESULT r = f_remove(d, place, run, 64);
	return r != FR_TIMEOUT || commit(d, place) ? r : FR_DISK_ERR;
}

/* Is everywhere still what the note says, from before the change or after it? Else a computer has worked with the storage. */
static int as_noted(void)
{
	int ok = 1;
	for (int i = 0; i < note.n && ok; i++) {
		ok = get(old, note.self - 1 - (uint32_t)i) && short_sum(old) == note.was[i];
		if (!ok || drive == OWN)
			continue;
		ok = get(old, note.at[i]);
		uint16_t h = short_sum(old);
		ok = ok && (h == note.was[i] || h == note.is[i] || h == note.next[i]);
	}
	return ok;
}

/* Back to what it was; or, if a computer has worked with it, only the second copy of the table is made the same as the first. 0 = it can't be done */
static int all_back(int ok)
{
	for (int i = 0; i < note.n; i++) {
		uint32_t at = note.at[i], second = fs->n_fats == 2 && at - fs->fatbase < fs->fsize ? fs->fsize : 0;
		if (!ok && !second)
			continue;
		if (!get(old, ok ? note.self - 1 - (uint32_t)i : at) || (ok && !put(old, at, 1)) || (second && !put(old, at + second, 1)))
			return 0;
	}
	return 1;
}

/* What FatFs has in memory is of what was there before. */
static void forget_tables(void)
{
	fs->winsect = (LBA_t)0 - 1;
	fs->wflag = 0;
	fs->fsi_flag |= 1;
	if (note.n || fs->fs_type == FS_FAT32) { /* the others count it themselves, if it is not certain */
		fs->free_clst = note.free;
		fs->last_clst = note.last;
	}
}

/* The file that is only half there goes, also if others have written since. But its folder has to be found by its path, which is in old[]: after a
 * quick format, or when a computer has deleted it, all that is noted here may still look the same. 0 = some of it is left for later */
static int half_goes(void)
{
	DIR d;
	FIL f;
	uint32_t place = note.place, t = clock_ms();
	old[sizeof(file_dir) - 1] = 0;
	fs->fsi_flag |= LATER;
	int ok = f_opendir(&d, (char *)old) == FR_OK && d.obj.sclust == note.folder && f_openat(&d, place, &f) == FR_OK
		&& f.obj.sclust == note.start && f.obj.objsize == note.size && commit(&d, place);
	disk_watch = watch;
	while (ok && erase(&d, place) == FR_TIMEOUT) {
		music();
		if (page != MEND && clock_ms() - t > 2000) /* it is being switched off or on: the rest can wait until Files is opened */
			return 0;
	}
	return 1;
}

/* Undoes what was cut short, if anything was. 0 = it could not be done */
static int undo(void)
{
	if (!get(note.sector, note_at(fs)))
		return 0;
	if (note.magic != FILES_BUSY || note.self != note_at(fs) || note.n > KEEP)
		return 1;
	slots = KEEP;
	uint32_t is = note.sum, first = info(0);
	note.sum = 0;
	if (sum(&note, 512, 1) != is)
		return finish(0);
	int ok = note.info == first && as_noted();
	if (!all_back(ok))
		return 0;
	if (ok && note.half != NOTE_REST) /* else others may have written since */
		forget_tables();
	if (!note.half || note.same != info(1) || !get(old, note.self - note.room))
		return finish(0);
	note.info = first;
	return finish(half_goes() ? 0 : NOTE_REST);
}

static int mend(int s)
{
	int ok = take_over(s) && (store_state[s] = IN_ORDER, undo());
	store_state[s] = ok ? IN_ORDER : HOPELESS;
	return ok;
}

/* ---------- what is on show ---------- */

static uint8_t good, remains;    /* SHOW: all went well; something is to be put in order when the card is back */
static uint8_t unseen;           /* ..it was dark by then: the page waits for whoever comes */
static uint32_t shown_t, seen_t, start_t, paint_t;
static const char *title;
static char text[4 * TEXT_MOST], now[128]; /* what there is to say, up to five sentences; the name of the one it is about */
static char where[TR_ROOM];      /* the storage and folder that something goes to, or how much room there is after deleting */
static char name[256];           /* what the one chosen is called where it goes */
static uint32_t done, there, broken, left; /* files; .. that were there already, that could not be read, that can't be written there */
static uint32_t work_done;       /* job.pieces are all */
static uint32_t whole_t;         /* the whole picture of it was drawn; 0 = it is to be drawn soon */
static uint8_t runs;             /* the name is too long, and runs through its row */

static void show(int p)
{
	page = (uint8_t)p;
	ui_scroll = 0;
	if (p == SHOW) { /* the light says that a long one is done */
		unseen = (uint8_t)dark;
		recapp_light();
	}
	shown_t = seen_t = clock_ms();
	app_draw(0, LCD_H);
}

static void scene(void)
{
	char s[TR_ROOM];
	g_grad(T->bg, T->bg2);
	style_waves();
	ui_status(title, T->dim);
	if (page == MEND) {
		centred(70, "One moment", T->text);
		return;
	}
	if (page == RUN)
		ui_button(3, KEY_Y, &k_back, "Stop");
	if (page == SHOW && !good) {
		ui_button(-3, KEY_Y, &k_play, "OK");
		ended(140, shown_t, SO_SO, file_name, text);
		return;
	}
	runs = (uint8_t)centred(94, now, T->text);
	if (page == SHOW) {
		outcome(58, 33, shown_t, 0);
		centred(113, text, T->dim);
		centred(133, where, T->dim);
		return;
	}
	progress(job.pieces ? (int)((uint64_t)work_done * 4096 / job.pieces) : 0);
	amount(s, job.bytes);
	if (job.files > 1) {
		tr_num(s, "_ of _", done < job.files ? done + 1 : job.files);
		tr_num(s, s, job.files);
	}
	centred(110, s, T->dim);
	centred(126, time_left(s, start_t, work_done, job.pieces) ? s : where, T->dim);
}

/* ---------- doing it ---------- */

enum { START, NEXT, ALLOT, WRITE, CHECK, ERASE, DROP }; /* each has a function below */
static uint8_t stage, stopping;  /* stopping: 2 = as there is no more room */
static FIL from, to;
static uint32_t hash, should;    /* of what was read so far; of all that was written */
static uint8_t attr, emptied;    /* emptied: what goes next is a folder */
static DIR into;                 /* the folder the new file is in, and its place there */
static uint32_t into_at;

/* One more sentence. As everywhere, the last one has no period; what stands between two is up to the language */
static void add(const char *sentence, const char *with)
{
	char *end = strchr(text, 0);
	if (end > text) {
		strcpy(end, tr("_. _") + 1);
		end = strchr(end, '_');
	}
	tr_put(end, sentence, with);
}

static void say(const char *why, const char *more)
{
	text[0] = 0;
	add(why, 0);
	add(more, 0);
}
static const char not_there[] = "Not everything was done";

/* Something could not be written or read. If that was only for a moment, as with a bad contact, there is no reason to alarm anybody: the
 * storage has just been put in order. But if the last job there failed, too, or something else is there than was written, it is not to be
 * trusted. That is remembered in the player: nothing is written to a storage that has just failed, except what puts it in order. */
static void fail(FRESULT r)
{
	uint32_t at = drive == CARD ? job.card : 1;
	int out = (disk_card() != 1 || sd_id != job.card) && (drive == CARD || store_of(file_dir) == CARD);
	disk_watch = 0;
	disk_forget(drive); /* its file system is read anew: what FatFs still wants to write is worth nothing now */
	remains = !mend(drive) || (drive == CARD && sd_id != job.card);
	const char *why = "It stopped halfway", *more = not_there;
	if (out) {
		why = "You took the card out";
		more = remains ? "Put it back in: the player repairs it" : more;
	} else if (remains || file_failed == at || r == FR_INT_ERR) {
		why = "Nothing can be saved there";
		more = "Keep a copy of your files";
	} else {
		file_failed = at;
	}
	say(why, drive == OWN ? or_closed(more) : more); /* if only the player's own storage has closed, Settings says what helps */
	title = "Not finished";
	show(SHOW);
}

/* No more files: the one that is under way is not there yet, and goes. */
static void halt(int why)
{
	stopping = (uint8_t)why;
	if (stage == ALLOT || stage == WRITE || stage == CHECK)
		stage = DROP;
	title = "Stopping";
}

/* "Name (2).mp3", or the next number that is free */
static void other_name(int folder)
{
	static char end[16];
	char *s = strrchr(path, '/') + 1, *dot = folder ? 0 : strrchr(s, '.');
	uint32_t i = 2;
	if (!dot || dot == s || strlen(dot) >= sizeof(end))
		dot = s + strlen(s);
	strcpy(end, dot);
	do {
		char number[12] = " (";
		num_str(number + 2, i++);
		append(number, ")");
		char *to = (folder ? path : s) + 255 - strlen(end) - strlen(number); /* nobody could open a folder with a longer path */
		if (to <= s) { /* no room even for that: a name that no storage takes, and it ends here */
			to = s;
			*number = '*';
		}
		if (to < dot)
			while ((*to & 0xc0) == 0x80)
				to--;
		else
			to = dot;
		strcpy(to, number);
		append(s, end);
		wdt_feed();
	} while (there_is());
}

/* The new file is on the storage as far as it goes; where is its entry? */
static FRESULT find_new(void)
{
	FRESULT r = f_sync(&to);
	return r != FR_OK || into_at != 0xffffffff ? r : f_where(&into, &to, path, &into_at);
}

static void whole_name(char *s) { f_name(&level[deep], s); }

/* The song that is to go on is somewhere else now, or gone. */
static void follow_song(void)
{
	const char *rest = chosen_song();
	if (!rest)
		return;
	path_join(path, job.to, name);
	append(path, rest);
	strcpy(play_name, path_name(path));
	path_up(path);
	if (job.what == JOB_DELETE || strlen(path) >= sizeof(play_dir)) {
		play_name[0] = 0;
		cut_song = 0;
	} else {
		strcpy(play_dir, path);
	}
}

static void tell_number(uint32_t n, const char *of_what)
{
	if (n) {
		char b[12];
		num_str(b, n);
		add(of_what, b);
	}
}

/* What has become of it, and how many there are of each kind */
static void say_what_was_done(void)
{
	static const char done_it[][8] = { "Copied", "Moved", "Deleted" };
	int gone = what == JOB_DELETE;
	char b[TR_ROOM];
	title = stopping ? "Stopped" : done_it[job.what];
	if (job.what == JOB_DELETE) {
		amount(b, (uint64_t)fs->free_clst * (uint32_t)(fs->csize * fs->ssize));
		tr_put(where, "Now _ free", b);
	}
	count_text(b, done);
	if (good && job.files == 1)
		amount(b, job.bytes);
	text[0] = 0;
	if (stopping > 1)
		add("It is full", 0);
	add(good ? "_" : done ? gone ? "_ deleted" : "_ copied" : gone ? "Nothing deleted" : "Nothing copied", b);
	tell_number(left, broken ? "_ could not be read" : "_ left out");
	tell_number(there, "_ were there already");
	if (!good && job.moving)
		add(gone ? "All are in their new place" : "Nothing is lost", 0);
	show(SHOW);
}

static FRESULT over(void)
{
	if (!commit(0, 0)) /* or the last files would be undone, though it says here that they are there */
		return FR_DISK_ERR;
	file_failed = 0;
	finish(0);
	stage = START;
	left += broken;
	if (job.moving && what == JOB_COPY && !stopping && !left) { /* all of it is there: now it goes here */
		what = JOB_DELETE;
		job.moving = THEY_GO;
		return FR_OK;
	}
	good = !stopping && !left && !there;
	strncpy(now, job.what == JOB_DELETE ? file_name : name, sizeof(now) - 1);
	if (good && job.what != JOB_COPY)
		follow_song();
	if (good && app_next == NEXT_APPS(APP_NAMEJOB, -1)) { /* lists and alarms come first: whoever reads that it is done may switch off */
		job.what = JOB_MOVED;
		page = MOVED;
	} else {
		say_what_was_done();
	}
	return FR_OK;
}

/* Moves the one chosen on the same storage, with all that is in it. */
static FRESULT move(int folder)
{
	FRESULT r;
	while ((r = f_moveat(&level[0], at[0], path)) == FR_EXIST)
		other_name(folder);
	deep = 0;
	done = job.files;
	return r;
}

static FRESULT make_folder(void)
{
	FRESULT r;
	while ((r = f_mkdir(path)) == FR_EXIST && !(job.adding && there_is() == FOLDER)) {
		other_name(1);
		cut[deep] = (uint16_t)strlen(path);
	}
	if (r == FR_EXIST)
		return FR_OK;
	return r == FR_OK && attr & (AM_HID | AM_SYS) ? f_chmod(path, attr, AM_HID | AM_SYS) : r;
}

static FRESULT make_file(void)
{
	FRESULT r;
	BYTE how = FA_CREATE_NEW;
	if (f_openat(&level[deep], at[deep], &from) != FR_OK) {
		broken++;
		return FR_OK;
	}
	while ((r = f_open(&to, path, how | FA_WRITE | FA_READ)) == FR_EXIST) {
		if (!job.adding) {
			other_name(0);
		} else if (there_is() == EMPTY) {
			how = FA_CREATE_ALWAYS;
		} else {
			there++;
			return FR_OK;
		}
	}
	if (r == FR_OK) {
		into_at = 0xffffffff;
		stage = ALLOT;
	}
	return r;
}

/* The next file or folder */
static FRESULT next(void)
{
	int w = stopping ? OVER : walk(), top = deep == (w == FOLDER);
	if (w == OVER)
		return over();
	if (w == WRONG)
		return FR_NO_FILE;
	if (w >= NAMELESS) {
		left++;
		return FR_OK;
	}
	if (w != LEFT) {
		strncpy(now, fno.fname, sizeof(now) - 1);
		whole_t = 0;
		attr = fno.fattrib;
		disk_date = (uint32_t)fno.fdate << 16 | fno.ftime;
	}
	if (what == JOB_DELETE) {
		if (w != FOLDER) /* a folder comes after what is in it */
			stage = ERASE;
		emptied = w == LEFT;
		return FR_OK;
	}
	if (w == LEFT || (begun > 1 && broken)) /* what belongs to one that could not be read */
		return FR_OK;
	if (begun > 1) /* what lies there already belongs to one that has gone */
		f_unlink(path);
	FRESULT r = what == JOB_MOVE ? move(w == FOLDER) : w == FOLDER ? make_folder() : make_file();
	if (top && begun < 2)
		strncpy(name, strrchr(path, '/') + 1, sizeof(name) - 1);
	return r;
}

/* These go into the sum, with zeros up to the end of their last sector. How many it are with them */
static UINT summed(uint8_t *buf, UINT n)
{
	UINT m = (n + fs->ssize - 1) / fs->ssize * fs->ssize;
	memset(buf + n, 0, m - n);
	hash = sum(buf, m, hash);
	return m;
}

/* START, as soon as the music has ended, if it has to */
static FRESULT set_out(void)
{
	int s = store_of(what == JOB_DELETE ? file_dir : job.to);
	if (stops(job.what))
		return FR_OK;
	if (s == CARD && (disk_card() != 1 || sd_id != job.card))
		return FR_NO_FILE;
	deep = begun = 0;
	done = 0;
	stage = NEXT;
	return begin(s) ? FR_OK : FR_DISK_ERR;
}

/* ALLOT: all clusters of the new file at first. Then the tables are left alone while it is written. */
static FRESULT allot(void)
{
	FRESULT r;
	FSIZE_t size = f_size(&from), end;
	if (note.n > slots / 2) { /* a long name in a folder that has to grow takes much of it, too */
		r = find_new();
		return r != FR_OK || commit(&into, into_at) ? r : FR_DISK_ERR;
	}
	end = f_tell(&to) + (FSIZE_t)(slots ? (uint32_t)(slots - note.n - 6) : 32) * (uint32_t)(fs->csize * fs->ssize);
	end = end < size ? end : size;
	r = f_lseek(&to, end);
	if (r != FR_OK)
		return r;
	if (f_tell(&to) < end) { /* full, whatever it has said itself */
		fs->free_clst = 0;
		return FR_DENIED;
	}
	if (end < size)
		return FR_OK;
	hash = 1;
	stage = WRITE;
	return f_lseek(&to, 0);
}

/* WRITE: the next piece, and when all of it is there its size */
static FRESULT copy(void)
{
	uint32_t piece;
	uint8_t *buf = room(&piece);
	FSIZE_t size = f_size(&from), has = f_tell(&from);
	FRESULT r;
	UINT n = 0, m;
	if (has == size) {
		if (size)
			to.obj.objsize = to.fptr = size;
		r = f_sync(&to);
		should = hash;
		hash = 1;
		stage = CHECK;
		return r == FR_OK ? f_lseek(&to, 0) : r;
	}
	/* The storages like pieces that begin and end at round numbers. */
	uint32_t first = ((uint32_t)fs->database + (to.obj.sclust - 2) * fs->csize) * fs->ssize, round = 16384 - ((first + (uint32_t)has) & 16383);
	piece = round < piece ? round : piece;
	piece = piece < size - has ? piece : (uint32_t)(size - has);
	if (f_read(&from, buf, piece, &n) != FR_OK || n < piece) {
		broken++;
		stage = DROP;
		return FR_OK;
	}
	m = summed(buf, n);
	work_done += (m + 4095) / 4096 * 3;
	r = f_write(&to, buf, m, &n);
	return r != FR_OK || m == n ? r : FR_DENIED;
}

/* CHECK: did it take what it was given? */
static FRESULT compare(void)
{
	uint32_t most;
	uint8_t *buf = room(&most);
	UINT n = 0;
	FRESULT r = f_read(&to, buf, most, &n);
	if (r != FR_OK)
		return r;
	if (n) {
		summed(buf, n);
		work_done += (n + 4095) / 4096;
		return FR_OK;
	}
	if (hash != should)
		return FR_INT_ERR;
	if ((attr & (AM_RDO | AM_HID | AM_SYS | AM_ARC)) != AM_ARC)
		r = f_chmod(path, attr, AM_RDO | AM_HID | AM_SYS | AM_ARC);
	work_done += 20;
	done++;
	stage = NEXT;
	return r;
}

/* ERASE: a file goes piece by piece. A folder has nothing in it any more */
static FRESULT take_away(void)
{
	FRESULT r = erase(&level[deep], at[deep]);
	work_done++;
	if (r == FR_TIMEOUT)
		return FR_OK;
	done += !emptied; /* only files are counted */
	stage = NEXT;
	return r;
}

/* DROP: what is there of the new file goes again */
static FRESULT drop(void)
{
	FRESULT r = find_new();
	if (r == FR_OK)
		r = erase(&into, into_at);
	if (r == FR_TIMEOUT)
		return FR_OK;
	stage = NEXT;
	return r;
}

/* The next piece. FR_OK, or why it cannot go on */
static FRESULT step(void)
{
	switch (stage) {
	case START: return set_out();
	case NEXT: return next();
	case ALLOT: return allot();
	case WRITE: return copy();
	case CHECK: return compare();
	case ERASE: return take_away();
	default: return drop();
	}
}

static int key(int k);

/* One write to the built-in storage may take two seconds, and a short press of Back that falls into it would not be seen (keys.c).
 * wdt_feed() asks here. */
static uint32_t down_t; /* since when it is down; 0 = it is not, 1 = it was already when this piece of work began */
static uint8_t missed;
static void glance(void)
{
	uint32_t now = clock_ms();
	if (ladder_key() != KEY_BACK) {
		if (down_t > 1 && now - down_t > 20) /* other buttons only pass through this range */
			missed = 1;
		down_t = 0;
	} else if (!down_t) {
		down_t = now | 2;
	}
}

/* The next piece, and what has to come after it */
static void go_on(void)
{
	music();
	calm = 1;
	down_t = 1;
	missed = 0;
	uint32_t *b = bare[!bare[0][1]];
	FRESULT r = !b[1] ? step() : wipe(b) ? FR_OK : FR_DISK_ERR;
	if (missed)
		key(KEY_BACK);
	calm = 0;
	/* What is done is safe from here on. */
	if (r == FR_OK && page == RUN && stage == NEXT && !(bare[0][1] | bare[1][1]) && (note.half || note.n > slots / 2 || clock_ms() - since > 1500))
		r = commit(0, 0) ? FR_OK : FR_DISK_ERR;
	if (r == FR_DENIED && !stopping)
		halt(2);
	else if (r != FR_OK)
		fail(r);
	wdt_feed();
}

/* The card on which something has to be put in order may be back. */
static void repair(void)
{
	if (remains && drive == CARD && sd_id == job.card && HAS(CARD) && store_state[CARD] == CUT_SHORT && mend(CARD)) {
		remains = 0;
		say("The card is fine again", not_there);
		show(SHOW);
	}
}

static int work(void)
{
	uint32_t t = clock_ms();
	if (page == MEND) {
		mend(CARD);
		mend(OWN);
		return APP_OVER;
	}
	if (page != RUN) {
		repair();
		return 0;
	}
	do
		go_on();
	while (page == RUN && stage && clock_ms() - t < 12);
	return page ? page : 1; /* MOVED: it is over */
}

/* ---------- */

static int open(void)
{
	static const char doing[][9] = { "Copying", "Moving", "Deleting" };
	memcpy(&job, scratch, sizeof(job));
	page = SHOW;
	if (app_page == JOB_MEND) { /* nobody sees it */
		mend(CARD);
		mend(OWN);
		return 0;
	}
	app_busy = 1; /* also if it is dark by now */
	if (app_page == JOB_MEND_HERE) {
		app_page = PAGE_MENDED;
		title = "Files";
		page = MEND;
		return 1;
	}
	if (app_page & PAGE_OVER) {
		app_page &= (uint8_t)~PAGE_OVER;
		title = "Stopped";
		say("The alarm rang", not_there);
		return 1;
	}
	app_page = job.folder ? PAGE_FOLDER : PAGE_FILE;
	what = job.what;
	title = doing[what];
	if (job.moving)
		what = JOB_COPY;
	strncpy(now, file_name, sizeof(now) - 1);
	place_text(where, sizeof(where), what == JOB_DELETE ? file_dir : job.to);
	if (stops(job.what))
		app_alone(-1);
	start_t = clock_ms();
	page = RUN;
	feed_also = glance;
	return 1;
}

static int key(int k)
{
	if (page != RUN) {
		unseen = 0;
		return 0;
	}
	if (k == KEY_BACK && !stopping) {
		halt(1);
		app_draw(0, HDR_H);
	}
	return 1;
}

static void tick(void)
{
	app_busy = (uint8_t)work();
	uint32_t ms = clock_ms();
	if (page == SHOW && good) {
		if (ms - seen_t > 500) { /* it was dark: that it is done is to be seen */
			shown_t = ms;
			unseen = 0;
		}
		seen_t = ms;
		if (ms - shown_t < 300)
			app_draw(24, 70);
		else if (ms - shown_t > 2000 && !unseen) /* up to four lines are to be read; any button closes it at once */
			app_busy = APP_OVER;
	} else if (page == RUN && ms - paint_t >= 90) { /* drawing takes time from the work: only when the ring has moved by about half a pixel.. */
		static uint32_t was;
		uint32_t far = done * 1024 + work_done / (job.pieces / 512 + 1);
		if (far != was || ms - whole_t > 900) { /* ..and for the time that is left */
			was = far;
			whole_t = ms;
			app_draw(24, 118);
		} else if (runs) {
			app_draw(92, 20);
		}
		paint_t = clock_ms();
	}
}

/* It is switched off, or an alarm comes: what is half done is undone. */
static void close(void)
{
	feed_also = 0;
	if (page == RUN && stage)
		mend(drive);
	disk_watch = 0;
	disk_date = 0;
	memcpy(scratch, &job, sizeof(job)); /* for namejob.c: others have used that place since */
	make_way(page == RUN);
	page = SHOW;
}

APP_HEAD app_filejob = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };
