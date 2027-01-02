/* Gives a file or folder the name that was typed (nameapp.c), or makes a new folder. See files.h.
 *
 * The name is the new one at once, or, if the power goes away, still the old one (filenote.h). Then follows whatever the player knows by the
 * name or the path: the song that is open, all lists with it, and the places where it was left. After a move (filejob.c) the alarms and the lists
 * follow here, and only then it is said that it is done: nobody is to switch off before. */
#include "files.h"
#include "fileui.h"
#include "filenote.h"
#include "alarm.h"
#include "audio.h"
#include "books.h"
#include "epub.h"
#include "film_left.h"
#include "lang.h"
#include "lists.h"
#include "lyrics.h"
#include "nand.h"
#include "places.h"
#include "recapp.h"
#include "sd.h"
#include "settings.h"
#include "style.h"

#define PATH 512 /* a folder has less than 256 bytes, and so has a name */
enum { LEVELS = 32 }; /* of folders in folders */
static struct job job;
static char was[PATH], is[PATH];       /* the path that it had, and the one that it has now */
static char path[PATH + 3 * LEVELS];   /* any other, also one that begins with "../" */
static uint32_t size;    /* of the file */
static uint8_t lost;     /* a storage could not be written: filejob.c has to put it in order */
static uint8_t hushed;   /* the song is silent for a moment */
static uint32_t begun;
#define GOES (job.what == JOB_MOVE) /* it has gone to another folder (filejob.c), or a part of it has. The ring that is on the display then stays there */
#define RING_Y (GOES ? 58 : 60)
#define RING_R (GOES ? 33 : 16)
static uint8_t moved, done, unseen; /* filejob.c has moved all of it; that is on show; it was dark by then, and waits for whoever comes */
static uint32_t done_t, seen_t;

/* ---------- under a note ---------- */

static int commit(DIR *d, uint32_t place)
{
	(void)d;
	(void)place;
	if (f_settle(fs) != FR_OK)
		return 0;
	note.half = note.n = 0;
	note.free = fs->free_clst;
	note.last = fs->last_clst;
	return head(1);
}

/* A write to the built-in storage may take two seconds, and of some songs there is less than that in memory. Such a one fades away for
 * that moment, and goes on by itself. */
static void hush(int s)
{
	if (s == OWN && !hushed && playing && !np_paused && (nand_due() || player_needs() > 30000)) {
		audio_halt();
		hushed = 1;
	}
}

/* What has been done so far is complete; and if there is not much room for notes any more, it is not undone any more. */
static FRESULT so_far(void)
{
	for (int i = 0; i < 2; i++)
		while (bare[i][1]) {
			if (!wipe(bare[i]))
				return FR_DISK_ERR;
			music();
		}
	return note.n <= slots / 2 || commit(0, 0) ? FR_OK : FR_DISK_ERR;
}

static int hard(FRESULT r) { return r != FR_OK && r != FR_DENIED && r != FR_EXIST && r != FR_NO_FILE && r != FR_NO_PATH && r != FR_INVALID_NAME; }

/* Afterwards all of it is there, or nothing. */
static FRESULT noted(const char *where, FRESULT (*change)(void))
{
	int s = store_of(where);
	hush(s);
	FRESULT r = FR_DISK_ERR;
	if (begin(s)) {
		calm = 1;
		r = change();
		calm = 0;
	}
	if (!hard(r) && so_far() == FR_OK && commit(0, 0) && finish(0))
		return r;
	disk_watch = 0;
	disk_forget(s);
	lost = 1;
	return FR_DISK_ERR;
}

/* It takes longer: with thousands of songs some seconds. Until now the letters were still on the display, with the new name. 1 = something was
 * drawn, where also lies what has been read of a list. */
static uint32_t shown_t;
static int tell_so(void)
{
	uint32_t t = clock_ms();
	if (t - begun < 300 || (!app_full && t - shown_t < 100))
		return 0;
	int first = app_full;
	shown_t = t;
	app_full = 0;
	app_draw(first ? 0 : RING_Y - RING_R, first ? LCD_H : 2 * RING_R + 1);
	return 1;
}

static FRESULT new_folder(void) { return f_mkdir(is); }

/* Lyrics, the marks of a recording, the text of an EPUB and the cover of a text lie beside the file under the same name: they get the new one as well. */
static FRESULT new_name(void)
{
	static const char beside[4][5] = { ".lrc", ".MRK", MADE_END, COVER_END };
	char end[2][5];
	uint32_t at[2] = { NONE, NONE };
	const char *dot = job.folder ? 0 : strrchr(file_name, '.');
	int more = 1, book = !dot ? 0 : same_name(dot, ".epub") ? 1 : same_name(dot, ".txt") ? 2 : 0;
	if (!book && !player_supported(file_name))
		dot = 0;
	DIR d;
	FRESULT r = f_opendir(&d, file_dir);
	if (r == FR_OK)
		r = f_goto(&d, job.place[0]);
	if (r == FR_OK)
		r = f_readdir(&d, &fno);
	if (r == FR_OK && strcmp(fno.fname, file_name))
		r = FR_NO_FILE;
	size = (uint32_t)fno.fsize;
	for (f_readdir(&d, 0); dot && more && r == FR_OK;) {
		music();
		tell_so();
		more = f_pass(&d, "cCkKrR2"); /* the last letters of `beside` */
		if (more <= 0)
			continue;
		r = f_readdir(&d, &fno);
		for (int i = book > 0; r == FR_OK && i < 2; i++) {
			strcpy(strcpy(path, file_name) + (dot - file_name), beside[i + book]);
			if (!(fno.fattrib & AM_DIR) && same_path(path, fno.fname)) {
				at[i] = f_place(&d);
				strcpy(end[i], strrchr(fno.fname, '.'));
			}
		}
	}
	if (r == FR_OK)
		r = f_newname(&d, job.place[0], is);
	for (int i = 0; i < 2 && r == FR_OK; i++) {
		if (at[i] == NONE)
			continue;
		strcpy(strrchr(strcpy(path, is), '.'), end[i]);
		r = so_far();
		if (r == FR_OK && i && !same_path(was, is)) /* what lies there already belongs to one that has gone */
			f_unlink(path);
		if (r == FR_OK && hard(f_newname(&d, at[i], path)))
			r = FR_DISK_ERR;
	}
	return r;
}

/* What follows in this path behind the one that it had: "" = it is that one. 0 = it does not lead there */
static const char *behind(const char *p)
{
	const char *rest = beyond(p, was);
	return rest && (!*rest || *rest == '/') ? rest : 0;
}

/* A path that has led there does so again; 1 = it was one, and there is room for the new one */
static int follow(char *p, size_t room)
{
	const char *rest = behind(p);
	size_t n = strlen(is);
	if (!rest || n + strlen(rest) >= room)
		return 0;
	memmove(p + n, rest, strlen(rest) + 1);
	memcpy(p, is, n);
	return 1;
}

/* It is in what has another path now: the one that it had itself, or 0 */
static char *before(char *to, const char *now)
{
	const char *rest = beyond(now, is);
	size_t n = strlen(was);
	if (!rest || (*rest && *rest != '/') || n + strlen(rest) >= PATH) /* so deep nobody could play it */
		return 0;
	strcpy(strcpy(to, was) + n, rest);
	return to;
}

/* All files in this folder and in those below it. ends: only where Music looks, and only if their names end in one of these letters; else 0 */
static void through(const char *top, const char *ends, void (*each)(const char *path))
{
	static DIR level[LEVELS];
	static uint16_t cut[LEVELS];
	static char at[PATH];
	int deep = 0;
	FIL f;
	if (f_opendir(&level[0], top) != FR_OK)
		return;
	strcpy(at, top); /* shorter than file_dir: fileask.c moves nothing to where it could not be opened */
	cut[0] = (uint16_t)(path_name(at)[0] ? strlen(at) : strlen(at) - 1);
	while (deep >= 0 && !lost) {
		tell_so();
		music();
		int more = ends ? f_pass(&level[deep], ends) : 1;
		if (!more || (more > 0 && (f_readdir(&level[deep], &fno) != FR_OK || !fno.fname[0]))) {
			deep--;
			continue;
		}
		if (more < 0 || (ends && !belongs(&level[deep], MUSIC)))
			continue;
		at[cut[deep]] = '/';
		strcpy(at + cut[deep] + 1, fno.fname);
		if (!(fno.fattrib & AM_DIR)) {
			each(at);
		} else if (strlen(at) < sizeof(file_dir) && deep < LEVELS - 1 && f_found(&level[deep], &f)) {
			level[++deep].obj = f.obj;
			cut[deep] = (uint16_t)strlen(at);
			f_readdir(&level[deep], 0); /* from its beginning */
		}
	}
}

#include "name_lists.h"
#include "name_places.h"

/* ---------- what the player has in mind ---------- */

/* A song that an alarm wakes with: else it would ring with a tune, and nobody would know why. Behind the table in the file of the alarms
 * each has a sector, with its folder and its name (alarm.h). Only if it is where it should be now, and no longer where it was: should the
 * power go away before that, the alarm rings with First light. */
static int in_alarms(void *sector)
{
	struct track *t = sector;
	if (*t->dir != '/' && memcmp(t->dir, "1:/", 3)) /* the table, or none */
		return 0;
	t->dir[sizeof(t->dir) - 1] = t->name[sizeof(t->name) - 1] = 0;
	path_join(path, t->dir, t->name);
	if (!beyond(path, was) || there(path) || !follow(path, sizeof(path)) || !there(path))
		return 0;
	const char *name = path_name(path);
	if ((size_t)(name - path) > sizeof(t->dir) || strlen(name) >= sizeof(t->name))
		return 0;
	memset(t, 0, sizeof(*t));
	strcpy(t->name, name);
	path_up(path);
	strcpy(t->dir, path);
	return 1;
}

static int follow_song(void)
{
	follow(cwd, sizeof(cwd));
	follow(play_list, sizeof(play_list));
	path_join(path, play_dir, play_name);
	if (!*play_name || !follow(path, sizeof(path)))
		return 0;
	strcpy(play_name, path_name(path));
	if (song_file.obj.fs && playing)
		strcpy((char *)song.path, path); /* where it is looked for if the card has to be started anew (run_player()) */
	path_up(path);
	if (strlen(path) < sizeof(play_dir))
		strcpy(play_dir, path);
	return 1;
}

/* ---------- */

/* The alarms that wake with a song, and all lists; and of a list what it leads to */
static void all_that_lead_there(void)
{
	if (GOES && !job.folder && is_kind(MUSIC, file_name) == 2 && !there(was))
		look_through(is);
	if ((!job.folder && !player_supported(file_name)) || among("/Photos/\0" "/Videos/\0" "/Books/\0" "/Style/\0", was + 2 * store_of(was)))
		return;
	in_file(ALARM_FILE, in_alarms);
	all_lists();
}

static void at_the_end(void)
{
	if (hushed)
		audio_resume(song.hz);
	if (lost) {
		app_page = JOB_MEND_HERE;
		app_next = NEXT_APPS(APP_FILEJOB, app_next - 1);
	}
}

/* filejob.c has moved it, or not all of it. What cannot be seen now has not gone */
static void after_move(int seen)
{
	if ((!moved && job.moving != THEY_GO) /* it was stopped before that */
		|| !seen || !can_write(store_of(file_dir)) || !can_write(store_of(job.to)))
		return;
	path_join(is, job.to, file_name);
	if (!there_too(was) && there_too(is)) {
		follow(cwd, sizeof(cwd));
		if (follow(play_list, sizeof(play_list)))
			settings_save();
	}
	if (store_of(was) != store_of(is))
		places_there();
	all_that_lead_there();
	at_the_end();
}

/* It has the new name */
static void after_name(void)
{
	int plays = follow_song();
	all_that_lead_there();
	if (!job.folder)
		places_too();
	if (plays && playing) {
		lyrics_open(song.path);
		if (!play_one && !*play_list)
			pick(PICK_NONE, 0); /* its place among the others. In a list it stays where it was */
	}
	if (plays)
		speak(); /* its title, if it has none of its own */
	settings_save();
	app_works |= 2; /* the Library has to look again */
}

static void work(void)
{
	int other = disk_card() != 1 || sd_id != job.card;
	path_join(was, file_dir, file_name);
	if (GOES) {
		after_move(!other || (store_of(file_dir) != CARD && store_of(job.to) != CARD));
		return;
	}
	path_join(is, file_dir, job.to);
	if (other && store_of(file_dir) == CARD) {
		app_say(disk_card() == 1 ? "Another card" : "Card removed");
		return;
	}
	FRESULT r = noted(file_dir, job.what == JOB_FOLDER ? new_folder : new_name);
	if (r != FR_OK)
		app_say(r == FR_EXIST ? "This name is taken" : no_save(file_dir));
	else if (job.what == JOB_NAME)
		after_name();
	if (r == FR_OK) {
		strcpy(file_name, job.to);
		app_page = job.folder ? PAGE_FOLDER : PAGE_FILE;
	}
	at_the_end();
}

static void scene(void)
{
	static const char *const title[] = { [JOB_MOVE] = "Moving", [JOB_NAME] = "New name", [JOB_FOLDER] = "New folder" };
	char s[TR_ROOM + 32];
	if (app_full)
		return;
	g_grad(T->bg, T->bg2);
	style_waves();
	ui_status(done ? "Moved" : GOES && !moved ? "Stopped" : title[job.what], T->dim);
	if (done) { /* as filejob.c says it */
		outcome(58, 33, done_t, 0);
		centred(94, file_name, T->text);
		if (job.files == 1)
			amount(s, job.bytes);
		else
			count_text(s, job.files);
		centred(113, s, T->dim);
		memset(s, 0, sizeof(s));
		place_text(s, sizeof(s), job.to);
		centred(133, s, T->dim);
		return;
	}
	int part = (int)((shown_t - begun + (GOES ? 520 : 0)) % 1638) * 5; /* the round closes, and opens again behind its beginning. That of a move is closed */
	uint16_t on = part < 4096 ? T->accent : T->line;
	ring(63, RING_Y, RING_R, GOES ? 7 : 4, part & 4095, part < 4096 ? T->line : T->accent, on, on);
	if (GOES)
		centred(94, file_name, T->text);
	centred(GOES ? 113 : 88, "One moment", GOES ? T->dim : T->text);
}

static int key(int k)
{
	(void)k;
	unseen = 0;
	return !done;
}

static void tick(void)
{
	uint32_t ms = clock_ms();
	if (done) {
		if (ms - seen_t > 500) { /* it was dark: that it is done is to be seen */
			done_t = ms;
			unseen = 0;
		}
		seen_t = ms;
		if (ms - done_t < 300)
			app_draw(24, 70);
		else if (ms - done_t > 2000 && !unseen) /* any button closes it at once */
			app_busy = APP_OVER;
		return;
	}
	if (app_busy == APP_OVER)
		return;
	work();
	app_busy = APP_OVER;
	if (!moved || lost)
		return;
	done = 1;
	ui_scroll = 0;
	app_busy = app_full = 0;
	unseen = (uint8_t)dark;
	recapp_light(); /* the light says that a long one is done */
	done_t = seen_t = clock_ms();
	app_draw(0, LCD_H);
}

static int open(void)
{
	memcpy(&job, scratch, sizeof(job));
	app_busy = job.clusters == to_sum(&job) ? 2 /* an alarm waits for it */ : APP_OVER;
	moved = job.what == JOB_MOVED;
	job.what = moved ? JOB_MOVE : job.what;
	app_page = job.folder && job.what != JOB_FOLDER ? PAGE_FOLDER : PAGE_FILE; /* if nothing comes of it: what was highlighted before */
	if (!app_next) /* after filejob.c */
		app_next = NEXT_APPS(APP_FILES, -1);
	app_full = 1; /* what is on the display stays there: tell_so() */
	begun = clock_ms();
	return 1;
}

APP_HEAD app_namejob = { APP_MAGIC, open, scene, key, tick, 0, 0, 0, 0 };
