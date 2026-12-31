/* Copies, moves and deletes what was chosen in Files. See files.h.
 *
 * A card may be pulled out and the battery may be empty at any moment. So whatever is changed in the tables and folders of a
 * storage is noted there first (below), and either it is all done or the next start undoes it. */
#include <stddef.h>
#include "files.h"
#include "fileui.h"
#include "filewalk.h"
#include "recapp.h"
#include "diskio.h"
#include "bits.h"

/* ---------- the note ---------- */

/* From one moment at which the file system is in order to the next, the old contents of all sectors that change are kept in
 * front of the tables (note_at()): the first one before this head, the next before that. The head is written before each change
 * and says what the sector holds before and after it. If one of them holds something else at the next start, a computer has
 * worked with the storage meanwhile, and the note is worth nothing any more. */
enum { KEEP = 44 };
static union {
	struct {
		uint32_t magic, sum, self, info; /* its own sector; what a computer changes whenever it writes: of the system's first ones */
		uint32_t free, last;             /* clusters, as FatFs counts them */
		uint32_t folder, spare, place, start; /* a file that is only half there, if `half`: folder, its entry, where it begins */
		uint64_t size;
		uint8_t spare2, half, n, room;   /* half: NOTE_REST = there is nothing else to be done. room: sectors in front of this one, for the
		                                  * old contents and, in the first, for the path of `folder` */
		uint16_t was[KEEP], is[KEEP], next[KEEP];
		uint32_t at[KEEP];
		uint32_t same;                   /* of the system's first sector what a computer does not change: is it still this one? */
	};
	uint8_t sector[1024];
} note;
_Static_assert(offsetof(__typeof__(note), same) == 492 && offsetof(__typeof__(note), half) == NOTE_HALF, "older notes");
static uint8_t old[1024] __attribute__((aligned(4)));
static uint8_t drive, calm; /* it; nothing else is under way: the music may read its file */
static WORD id;         /* its file system's number. A song that cannot read on has the card started anew, and that may be another one */
enum { LATER = 0x40 }; /* in fs->fsi_flag, a bit that FatFs does not know: with it the storage is told only at the end how much is free */
static int slots;       /* how many sectors there is room for; 0 = none, and it has to go without */
static uint32_t since;  /* the last time all was in order */
enum { RUN, SHOW, MEND };
static uint8_t page;    /* what is on show; MEND: somebody waits for a storage to be put in order */

static uint16_t short_sum(const uint8_t *p)
{
	uint32_t h = sum(p, fs->ssize, 1);
	return (uint16_t)(h ^ h >> 16);
}

/* Reads one sector (n = 0) or writes n, past the watch below: a song on the same storage must not read on while FatFs is about to write
 * what is in its window. */
static int past(void *p, uint32_t sector, uint32_t n)
{
	int (*was)(const void *, uint32_t) = disk_watch;
	if (fs->id != id)
		return 0;
	disk_watch = 0;
	int ok = (n ? disk_write(drive, p, sector, n) : disk_read(drive, p, sector, 1)) == RES_OK;
	disk_watch = was;
	return ok;
}
static int get(void *p, uint32_t sector) { return past(p, sector, 0); }
static int put(void *p, uint32_t sector, uint32_t n) { return past(p, sector, n); }

static int head(int busy)
{
	if (!slots)
		return 1;
	note.magic = busy ? FILES_BUSY : 0;
	note.sum = 0;
	note.sum = sum(&note, 512, 1);
	return put(note.sector, note.self, 1);
}

static uint32_t info(int same)
{
	uint32_t h = 1;
	for (uint32_t i = 0; i < 2; i++) {
		if (i && (same || fs->fs_type != FS_FAT32)) /* there the second sector says how full it is */
			break;
		get(old, (uint32_t)fs->volbase + i);
		if (same) /* "in use, not clean" of the three systems, and how full it is */
			old[37] = old[65] = old[106] = old[107] = old[112] = 0;
		h = sum(old, fs->ssize, h);
	}
	return h;
}

/* memory that the controllers reach, and that is free between two pictures or two songs */
static uint8_t *room(uint32_t *n)
{
	*n = song_file.obj.fs ? 4096 : 16384;
	return song_file.obj.fs ? (uint8_t *)strip : (uint8_t *)codec_mem;
}

/* Sector s is going to be what FatFs has in its window. The answers are for diskio.c: -1 = go on. */
static int keep(uint32_t s)
{
	uint16_t next = short_sum(fs->win);
	int i = 0;
	while (i < note.n && note.at[i] != s)
		i++;
	if (i == note.n) {
		if (i > slots - 8 && fs->fs_type == FS_EXFAT && s < fs->database)
			return -1; /* nobody asks there what follows a cluster that is marked free elsewhere */
		if (i == slots || !get(old, s) || !put(old, note.self - 1 - (uint32_t)i, 1))
			return RES_ERROR;
		note.at[i] = s;
		note.was[i] = note.is[i] = short_sum(old);
		note.n++;
	} else if (drive == OWN || note.is[i] == next) { /* that storage is slow, and no computer gets hold of it alone */
		return -1;
	}
	note.next[i] = next;
	if (!head(1))
		return RES_ERROR;
	note.is[i] = next;
	return -1;
}

/* The song reads on. */
static void music(void)
{
	wdt_feed();
	player_fill();
}

/* A folder's new cluster has to be wiped, up to half a megabyte. FatFs needs only the beginning for its first entries. The rest is done
 * between its calls, where the song can read on, and before all counts as in order: from this sector on, so many. Two of them, as a folder
 * may grow while another one is made in it. */
static uint32_t bare[2][2];
static int wipe(uint32_t *b)
{
	uint32_t n;
	uint8_t *zero = room(&n);
	memset(zero, 0, n);
	n /= fs->ssize;
	n = n < b[1] ? n : b[1];
	b[0] += n;
	b[1] -= n;
	return put(zero, b[0] - n, n);
}

/* diskio.c asks before anything is written, and tells (from: 0) when a sector is about to be read. */
static int watch(const void *from, uint32_t s)
{
	static uint32_t fed;
	if (!from) { /* looking for free clusters may take long */
		if (calm && clock_ms() - fed > 15) {
			music();
			fed = clock_ms();
		}
		return -1;
	}
	if (fs->id != id)
		return RES_ERROR;
	if (from != fs->win)
		return -1;
	if (fs->wflag)
		return slots ? keep(s) : -1;
	if (s < fs->database) /* the second copy of the table */
		return -1;
	if ((s - (uint32_t)fs->database) % fs->csize == 0) { /* it is wiped sector by sector: large pieces at the first one are much faster */
		uint32_t *b = bare[bare[0][1] > 0];
		b[0] = s;
		b[1] = fs->csize;
		do
			if (!wipe(b))
				return RES_ERROR;
		while (b[1] && !slots); /* nothing would undo it */
	}
	return RES_OK;
}

/* All is in order on the storage: from here on this is what is gone back to. If d: except for the file at this place of the folder,
 * which is only half there and goes then. */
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

/* the sectors in front of the tables that nobody uses */
static void find_room(void)
{
	uint32_t low = (uint32_t)fs->volbase + (fs->fs_type == FS_EXFAT ? 24 : 13);
	note.self = note_at(fs);
	slots = 0;
	if (fs->fs_type < FS_FAT32) { /* the gap before the partition, if no other lies there */
		low = 1;
		if (!fs->volbase || !get(old, 0))
			return;
		for (int i = 446 + 8; i < 510; i += 16) {
			uint32_t from = le32(old + i);
			if (from && from < fs->volbase)
				return;
		}
	}
	if (note.self <= low)
		return;
	uint32_t n = note.self - low, i = 0;
	n = n < KEEP ? n : KEEP;
	/* Is it empty, or our own from an earlier time? */
	if (!get(old, note.self))
		return;
	const uint32_t *w = (uint32_t *)old;
	if (w[2] != note.self || (w[0] && w[0] != FILES_BUSY)) {
		memset(note.sector, 0, sizeof(note));
		uint16_t none = short_sum(note.sector);
		note.self = note_at(fs);
		while (i <= n && get(old, note.self - i) && short_sum(old) == none) {
			music();
			i++;
		}
		n = i ? i - 1 : 0;
	} else {
		uint8_t was = old[offsetof(__typeof__(note), room)]; /* 0 = an older note */
		n = was && was < n ? was : n;
	}
	note.room = (uint8_t)n;
	slots = n < (fs->fs_type == FS_EXFAT ? KEEP : 17) ? 0 : (int)n - 1;
}

static int take_over(int s)
{
	DIR d;
	drive = (uint8_t)s;
	disk_watch = 0;
	if (f_opendir(&d, s ? "1:/" : "/") != FR_OK)
		return 0;
	fs = d.obj.fs;
	id = fs->id;
	return 1;
}

/* From here on every change is noted. */
static int begin(int s)
{
	DWORD n;
	FATFS *f;
	if (!take_over(s) || f_getfree(s ? "1:" : "", &n, &f) != FR_OK)
		return 0;
	find_room();
	note.info = info(0);
	note.same = info(1);
	note.folder = 1; /* none */
	fs->fsi_flag |= LATER;
	disk_watch = watch;
	music();
	return commit(0, 0);
}

/* The end: the storage says itself again how much is free, and the note is done with, but for the rest. 0 = that could not be written */
static int finish(int half)
{
	disk_watch = 0;
	fs->fsi_flag &= (BYTE)~LATER;
	int ok = f_settle(fs) == FR_OK;
	note.half = (uint8_t)half;
	ok = ok && head(half);
	disk_date = 0;
	store_rev++;
	return ok;
}

/* Undoes what was cut short, if anything was. 0 = it could not be done */
static int undo(int s)
{
	DIR d;
	FIL f;
	if (!get(note.sector, note_at(fs)))
		return 0;
	if (note.magic != FILES_BUSY || note.self != note_at(fs) || note.n > KEEP)
		return 1;
	slots = KEEP;
	uint32_t is = note.sum, first = info(0);
	note.sum = 0;
	int sound = sum(&note, 512, 1) == is, ok = sound && note.info == first;
	for (int i = 0; i < note.n && ok; i++) {
		ok = get(old, note.self - 1 - (uint32_t)i) && short_sum(old) == note.was[i];
		if (!ok || s == OWN)
			continue;
		ok = get(old, note.at[i]);
		uint16_t h = short_sum(old);
		ok = ok && (h == note.was[i] || h == note.is[i] || h == note.next[i]);
	}
	/* Back to what it was. If a computer has worked with it, only the second copy of the table is made the same as the first. */
	for (int i = 0; i < note.n && sound; i++) {
		uint32_t at = note.at[i], second = fs->n_fats == 2 && at - fs->fatbase < fs->fsize ? fs->fsize : 0;
		if ((ok || second) && (!get(old, ok ? note.self - 1 - (uint32_t)i : at) || (ok && !put(old, at, 1)) || (second && !put(old, at + second, 1))))
			return 0;
	}
	if (ok && note.half != NOTE_REST) { /* else others may have written since */
		fs->winsect = (LBA_t)0 - 1;
		fs->wflag = 0;
		fs->fsi_flag |= 1;
		if (note.n || fs->fs_type == FS_FAT32) { /* the others count it themselves, if it is not certain */
			fs->free_clst = note.free;
			fs->last_clst = note.last;
		}
	}
	/* The file that is only half there goes, also if others have written since. But its folder has to be found by its path: after a
	 * quick format, or when a computer has deleted it, all that is noted here may still look the same. */
	if (sound && note.half && note.same == info(1) && get(old, note.self - note.room)) {
		uint32_t place = note.place, t = clock_ms();
		old[sizeof(file_dir) - 1] = 0;
		note.info = first;
		fs->fsi_flag |= LATER;
		ok = f_opendir(&d, (char *)old) == FR_OK && d.obj.sclust == note.folder && f_openat(&d, place, &f) == FR_OK
			&& f.obj.sclust == note.start && f.obj.objsize == note.size && commit(&d, place);
		disk_watch = watch;
		while (ok && erase(&d, place) == FR_TIMEOUT) {
			music();
			if (page != MEND && clock_ms() - t > 2000) /* it is being switched off or on: the rest can wait until Files is opened */
				return finish(NOTE_REST);
		}
	}
	return finish(0);
}

static int mend(int s)
{
	int ok = take_over(s) && (store_state[s] = IN_ORDER, undo(s));
	store_state[s] = ok ? IN_ORDER : HOPELESS;
	return ok;
}

/* ---------- what is on show ---------- */

static uint8_t good, remains;    /* SHOW: all went well; something is to be put in order when the card is back */
static uint8_t unseen;           /* ..it was dark by then: the page waits for whoever comes */
static uint32_t shown_t, seen_t, start_t, paint_t;
static const char *title;
static char text[160], now[128]; /* what there is to say; the name of the one it is about */
static char where[64];           /* the storage and folder that something goes to, or how much room there is after deleting */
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
	char s[32];
	g_grad(T->bg, T->bg2);
	ui_status(title, T->dim);
	if (page == MEND) {
		centred(70, "One moment...", T->text);
		return;
	}
	if (page == RUN)
		ui_button(3, KEY_Y, &k_back, "Stop");
	if (page == SHOW && !good) {
		ui_button(-3, KEY_Y, &k_play, "OK");
		ended(140, shown_t, SO_SO, file_name, text);
		return;
	}
	centred(94, now, T->text);
	runs = g_width(&f_body, now) > LCD_W - 12;
	if (page == SHOW) {
		outcome(58, 33, shown_t, 0);
		centred(113, text, T->dim);
		centred(133, where, T->dim);
		return;
	}
	progress(job.pieces ? (int)((uint64_t)work_done * 4096 / job.pieces) : 0);
	amount(s, job.bytes);
	if (job.files > 1) {
		num_str(s, done < job.files ? done + 1 : job.files);
		append(s, " of ");
		num_str(s + strlen(s), job.files);
	}
	centred(110, s, T->dim);
	centred(126, time_left(s, start_t, work_done, job.pieces) ? s : where, T->dim);
}

/* ---------- doing it ---------- */

enum { START, NEXT, ALLOT, WRITE, CHECK, ERASE, DROP };
static uint8_t stage, stopping;  /* stopping: 2 = as there is no more room */
static FIL from, to;
static uint32_t hash, should;    /* of what was read so far; of all that was written */
static uint8_t attr, emptied;    /* emptied: what goes next is a folder */
static DIR into;                 /* the folder the new file is in, and its place there */
static uint32_t into_at;

static __attribute__((noinline)) void say(const char *why, const char *then) { append(strcpy(text, why), then); }
static const char not_there[] = " Not everything was done.";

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
	if (out) {
		say("You took the card out.", remains ? " Put it back in: the player repairs it." : not_there);
	} else if (remains || file_failed == at || r == FR_INT_ERR) {
		say("Nothing can be saved there.", " Keep a copy of your files.");
	} else {
		say("It stopped halfway.", not_there);
		file_failed = at;
	}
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
		size_t n = (size_t)(dot - s), most = 255 - strlen(end) - strlen(number);
		if (n > most)
			for (n = most; (s[n] & 0xc0) == 0x80; n--) {}
		strcpy(s + n, number);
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
	size_t n = chosen_song();
	if (!n)
		return;
	const char *rest = play_dir + (strlen(play_dir) < n ? strlen(play_dir) : n);
	if (job.what == JOB_DELETE || strlen(job.to) + strlen(name) + strlen(rest) + 2 > sizeof(play_dir)) {
		play_name[0] = 0;
		cut_song = 0;
	} else if (strlen(play_dir) < n) { /* it is the song itself */
		strcpy(play_dir, job.to);
		strcpy(play_name, name);
	} else {
		strcpy(path, rest);
		path_join(play_dir, job.to, name);
		append(play_dir, path);
	}
}

static void say_where(const char *dir)
{
	const char *folder = strrchr(dir, '/') + 1;
	strcpy(where, store_of(dir) ? "Built-in" : "SD card");
	if (*folder)
		strncpy(strchr(append(where, ": "), 0), folder, sizeof(where) - 11);
}

static void tell_number(uint32_t n, const char *of_what)
{
	if (n) {
		num_str(text + strlen(text), n);
		append(text, of_what);
	}
}

static FRESULT over(void)
{
	static const char *const done_it[] = { "Copied", "Moved", "Deleted" };
	if (!commit(0, 0)) /* or the last files would be undone, though it says here that they are there */
		return FR_DISK_ERR;
	file_failed = 0;
	finish(0);
	stage = START;
	left += broken;
	if (job.moving && what == JOB_COPY && !stopping && !left) { /* all of it is there: now it goes here */
		what = JOB_DELETE;
		return FR_OK;
	}
	good = !stopping && !left && !there;
	strncpy(now, job.what == JOB_DELETE ? file_name : name, sizeof(now) - 1);
	if (good && job.what != JOB_COPY)
		follow_song();
	title = stopping ? "Stopped" : done_it[job.what];
	strcpy(text, stopping > 1 ? "It is full. " : "");
	if (!good && !done)
		append(text, "Nothing");
	else if (job.files == 1 && good)
		amount(text, job.bytes);
	else
		count_text(text + strlen(text), done);
	if (job.what == JOB_DELETE) {
		strcpy(where, "Now ");
		amount(where + 4, (uint64_t)fs->free_clst * fs->csize * fs->ssize);
		append(where, " free");
	}
	if (!good) {
		append(text, what == JOB_DELETE ? " deleted. " : " copied. ");
		tell_number(left, broken ? " could not be read. " : " left out. ");
		tell_number(there, " were there already. ");
		if (job.moving)
			append(text, what == JOB_DELETE ? "All are in their new place." : "Nothing is lost.");
	}
	show(SHOW);
	return FR_OK;
}

/* The next file or folder */
static FRESULT next(void)
{
	FRESULT r = FR_OK;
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
	if (w == LEFT || (begun > 1 && broken)) /* the marks of a recording that could not be read */
		return FR_OK;
	if (begun > 1) /* marks that lie there already belong to one that has gone */
		f_unlink(path);
	if (what == JOB_MOVE) {
		while ((r = f_moveat(&level[0], at[0], path)) == FR_EXIST)
			other_name(w == FOLDER);
		deep = 0;
		done = job.files;
	} else if (w == FOLDER) {
		while ((r = f_mkdir(path)) == FR_EXIST) {
			if (job.adding && there_is() == FOLDER)
				return FR_OK;
			other_name(1);
			cut[deep] = (uint16_t)strlen(path);
		}
		if (r == FR_OK && attr & (AM_HID | AM_SYS))
			r = f_chmod(path, attr, AM_HID | AM_SYS);
	} else {
		if (f_openat(&level[deep], at[deep], &from) != FR_OK) {
			broken++;
			return FR_OK;
		}
		BYTE how = FA_CREATE_NEW;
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
	}
	if (top && begun < 2)
		strncpy(name, strrchr(path, '/') + 1, sizeof(name) - 1);
	return r;
}

/* The next piece. FR_OK, or why it cannot go on */
static FRESULT step(void)
{
	FRESULT r = FR_OK;
	uint32_t most;
	UINT n = 0, m;
	uint8_t *buf = room(&most);
	FSIZE_t size = f_size(&from);
	switch (stage) {
	case START: {
		int s = store_of(what == JOB_DELETE ? file_dir : job.to);
		if (stops(job.what)) /* until it has ended */
			return FR_OK;
		if (s == CARD && (disk_card() != 1 || sd_id != job.card))
			return FR_NO_FILE;
		deep = begun = 0;
		done = 0;
		stage = NEXT;
		return begin(s) ? FR_OK : FR_DISK_ERR;
	}
	case NEXT:
		return next();
	case ALLOT: { /* All of its clusters at first: then the tables are left alone while it is written. */
		if (note.n > slots / 2) { /* a long name in a folder that has to grow takes much of it, too */
			r = find_new();
			return r != FR_OK || commit(&into, into_at) ? r : FR_DISK_ERR;
		}
		FSIZE_t end = f_tell(&to) + (FSIZE_t)(slots ? (uint32_t)(slots - note.n - 6) : 32) * fs->csize * fs->ssize;
		end = end < size ? end : size;
		r = f_lseek(&to, end);
		if (r != FR_OK)
			return r;
		if (f_tell(&to) < end) { /* full, whatever it has said itself */
			fs->free_clst = 0;
			return FR_DENIED;
		}
		if (end == size) {
			hash = 1;
			stage = WRITE;
			r = f_lseek(&to, 0);
		}
		return r;
	}
	case WRITE:
		if (f_tell(&from) < size) {
			/* The storages like pieces that begin and end at round numbers. */
			uint32_t first = ((uint32_t)fs->database + (to.obj.sclust - 2) * fs->csize) * fs->ssize, piece = 16384 - ((first + (uint32_t)f_tell(&from)) & 16383);
			piece = piece < most ? piece : most;
			piece = piece < size - f_tell(&from) ? piece : (uint32_t)(size - f_tell(&from));
			if (f_read(&from, buf, piece, &n) != FR_OK || n < piece) {
				broken++;
				stage = DROP;
				return FR_OK;
			}
			m = (n + fs->ssize - 1) / fs->ssize * fs->ssize; /* the last sector as a whole */
			memset(buf + n, 0, m - n);
			hash = sum(buf, m, hash);
			work_done += (m + 4095) / 4096 * 3;
			r = f_write(&to, buf, m, &n);
			return r != FR_OK || m == n ? r : FR_DENIED;
		}
		if (size)
			to.obj.objsize = to.fptr = size;
		r = f_sync(&to);
		should = hash;
		hash = 1;
		stage = CHECK;
		return r == FR_OK ? f_lseek(&to, 0) : r;
	case CHECK: /* Did it take what it was given? */
		r = f_read(&to, buf, most, &n);
		if (r != FR_OK)
			return r;
		if (n) {
			m = (n + fs->ssize - 1) / fs->ssize * fs->ssize;
			memset(buf + n, 0, m - n);
			hash = sum(buf, m, hash);
			work_done += (n + 4095) / 4096;
			return FR_OK;
		}
		if (hash != should)
			return FR_INT_ERR;
		if ((attr & (AM_RDO | AM_HID | AM_SYS | AM_ARC)) != AM_ARC)
			r = f_chmod(path, attr, AM_RDO | AM_HID | AM_SYS | AM_ARC);
		work_done += 20;
		break;
	case ERASE:
		r = erase(&level[deep], at[deep]);
		work_done++;
		done -= emptied && r != FR_TIMEOUT; /* only files are counted */
		break;
	default: /* DROP: what is there of the new file goes again */
		r = find_new();
		if (r == FR_OK)
			r = erase(&into, into_at);
		done--;
	}
	if (r == FR_TIMEOUT) {
		done += stage == DROP;
		return FR_OK;
	}
	done++;
	stage = NEXT;
	return r;
}

static int key(int k);

/* One write to the built-in storage may take two seconds, and a short press of Back that falls into it would not be seen (keys.c).
 * wdt_feed() asks here. */
static uint32_t down_t; /* since when it is down; 0 = it is not, 1 = it was already when this piece of work began */
static uint8_t missed;
static void glance(void)
{
	uint32_t v = REG(PMU_BASE + 0x64) & 0x3ff, now = clock_ms();
	if (v < 512 || v >= 624) {
		missed |= down_t > 1 && now - down_t > 20; /* other buttons only pass through this range */
		down_t = 0;
	} else if (!down_t) {
		down_t = now | 2;
	}
}

static int work(void)
{
	if (page == MEND) {
		mend(CARD);
		mend(OWN);
		return APP_OVER;
	}
	if (page != RUN) {
		if (remains && drive == CARD && sd_id == job.card && HAS(CARD) && store_state[CARD] == CUT_SHORT && mend(CARD)) { /* it is back */
			remains = 0;
			say("The card is fine again.", not_there);
			show(SHOW);
		}
		return 0;
	}
	uint32_t t = clock_ms();
	do {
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
	} while (page == RUN && stage && clock_ms() - t < 12);
	return 1;
}

/* ---------- */

static int open(void)
{
	static const char *const doing[] = { "Copying", "Moving", "Deleting" };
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
		say("The alarm rang.", not_there);
		return 1;
	}
	memcpy(&job, scratch, sizeof(job));
	app_page = job.folder ? PAGE_FOLDER : PAGE_FILE;
	what = job.what;
	title = doing[what];
	if (job.moving)
		what = JOB_COPY;
	strncpy(now, file_name, sizeof(now) - 1);
	say_where(what == JOB_DELETE ? file_dir : job.to);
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
	} else if (page == RUN && ms - paint_t >= 90) { /* drawing takes time from the work: only when the ring has moved by half a pixel.. */
		static uint32_t was;
		uint32_t far = done * 512 + (uint32_t)(job.pieces ? (uint64_t)work_done * 400 / job.pieces : 0);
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
	make_way(page == RUN);
	page = SHOW;
}

APP_HEAD app_filejob = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };
