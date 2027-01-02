/* Files, before anything is copied, moved or deleted: how much is it, does it fit, and is it what was meant? Also shows the
 * details of a file or folder, which is the same work. See files.h. */
#include "epub.h"
#include "files.h"
#include "fileui.h"
#include "names.h"
#include "filewalk.h"
#include "filecount.h"
#include "style.h"

enum { COUNT, ASK, ASKED, SAY, DETAILS }; /* ASKED: app_ask() */
static uint8_t page;
static uint32_t seen;                     /* store_rev, as it was at the beginning */
static const char *title;
static char text[4 * TR_ROOM];
static uint32_t folders, big, odd, dates; /* .. too big, with a name that can't be written; date and attributes of the one chosen */
static uint32_t entries;                  /* bytes that the new folders take */
static uint64_t bytes;
static struct count tally;
static enum { UNDER_WAY = 1, DONE } table; /* what is free is counted, if that is not known, or seems to be too little */

/* the questions; the first answer does no harm */
enum { TAKEN, SKIP, QUIET };
static uint8_t question, asked;
static const char *const answer[][3] = {
	{ "Keep both", "Not now" }, { "Copy the rest", "Not now" }, { "Go on", "Not now" }, { "Keep both", "Only new ones", "Not now" } };

static void music(void)
{
	wdt_feed();
	player_fill();
}

/* filejob.c can read them (fs.h). Here they are "?" on exFAT, and it is enough to count them. */
static void whole_name(char *s)
{
	if (!strcmp(s, "?"))
		*s = '_';
}

static void show(int p)
{
	page = (uint8_t)p;
	ui_scroll = 0;
	app_draw(0, LCD_H);
}

static void ask(int q, const char *t)
{
	question = (uint8_t)q;
	asked |= (uint8_t)(1 << q);
	title = t;
	sel = glide = 0;
	rows = 2;
	show(ASK);
}

static void say(const char *t, const char *s)
{
	title = t;
	if (s != text)
		strcpy(text, tr(s));
	show(SAY);
}

static const char *label[7];
static char value[7][48];
static int facts;

static char *new_fact(const char *what)
{
	label[facts] = what;
	return value[facts++];
}

/* How much it is, also while it is being counted, and what else there is to know about it */
static void scene_facts(void)
{
	const char *folder = strrchr(file_dir, '/') + 1;
	facts = 0;
	amount(new_fact("Size"), bytes);
	if (job.folder) {
		num_str(new_fact("Files"), job.files);
		if (folders > 1)
			num_str(new_fact("Folders"), folders - 1);
	}
	if (dates >> 21 & 15)
		date_text(new_fact("Date"), dates >> 16);
	strncpy(new_fact("In"), *folder ? folder : tr(store_of(file_dir) ? "Built-in" : "SD card"), sizeof(*value) - 1);
	if (dates & AM_RDO)
		*new_fact("Can't be changed") = 0;
	if (dates & (AM_HID | AM_SYS))
		*new_fact("Hidden") = 0;
	int y = 21, h = height_of(file_name, 2, "");
	if (143 - y - 34 - h >= facts * 16) {
		big_sign(y, sign_of(job.folder, file_name));
		y += 34;
	}
	y = lines(&f_bold, y, 2, file_name, T->text);
	h = (143 - y) / facts;
	for (int i = 0; i < facts; i++)
		fact(y + (h - 16) / 2 + i * h, label[i], value[i], T->text);
}

/* It goes on by itself when all is counted: Play has nothing to do until then. */
static int counts(void) { return page == COUNT && what != JOB_DETAILS; }

static void scene(void)
{
	g_grad(T->bg, T->bg2);
	style_waves();
	ui_status(title, T->dim);
	if (page == ASK) {
		scene_answers(answer[rows > 2 ? 3 : question]); /* the light first: its shine falls behind the words */
		tell(20, row_y(0), sign_of(job.folder, file_name), file_name, text);
		return;
	}
	if (counts())
		ui_button(3, KEY_Y, &k_back, "Stop");
	else
		ui_button(-3, KEY_Y, &k_play, "OK");
	if (page == SAY)
		ended(140, 0, SO_SO, file_name, text);
	else
		scene_facts();
}

/* The rest is for filejob.c. */
static void go(void)
{
	job.what = what;
	job.bytes = bytes;
	app_page = JOB_GO;
	app_next = NEXT_APPS(APP_FILEJOB, APP_FILES);
	if (what == JOB_MOVE && !(asked & 1 << TAKEN)) { /* its alarms follow. With a number behind its name they would take the other one for it */
		job.clusters = to_sum(&job);
		app_next = NEXT_APPS(APP_FILEJOB, APP_NAMEJOB);
	}
	app_busy = APP_OVER;
}

/* What is deleted cannot be brought back. */
static void ask_sure(void)
{
	/* what the player reads; what it keeps for itself is not shown (OWN_FILES) */
	static const char *const known[][2] = { { "/Radio.txt", "Your radio stations" }, { "/Style", "Your style" }, { "/REC", "Your memos" },
		{ "/Music/Favorites.m3u8", "Your favorite songs" } };
	const struct icon *sign = sign_of(job.folder, file_name);
	const char *line = text;
	text[0] = 0;
	if (job.folder) {
		count_text(text, job.files);
		append(text, ", ");
	}
	amount(text + strlen(text), bytes);
	path_join(path, file_dir, file_name);
	for (int i = 0; i < 4; i++)
		if (same_name(path + 2 * store_of(path), known[i][0]))
			line = known[i][1];
	page = ASKED;
	app_ask(sign ? sign : &i_book, file_name, line, 0); /* there is no large picture of a page */
}

/* It is known how much it is: what is still to be asked? */
static void consider(void)
{
	char b[TR_ROOM];
	if (what == JOB_DETAILS) {
		show(DETAILS);
		return;
	}
	if ((big || odd) && !(asked & 1 << SKIP)) {
		count_text(b, big ? big : odd);
		tr_put(text, big ? "_ of over 4 GB: too big for this storage" : "_ with a name this storage can't hold", b);
		if (job.files)
			ask(SKIP, "Not all files");
		else
			say("Can't do it", text);
		return;
	}
	uint32_t free = fs->free_clst, all = fs->n_fatent - 2, one = fs->csize * fs->ssize, needs = what == JOB_COPY || job.moving ? job.clusters + 2 : 0;
	if (needs && !table && (free > all || (needs > free && fs->fs_type == FS_FAT32))) {
		table = UNDER_WAY;
		count_begin(fs, &tally);
		show(COUNT);
		return;
	}
	if (needs > free && free <= all) {
		amount(b, (uint64_t)job.clusters * one);
		tr_put(text, "It needs _, but only _ are free", b);
		amount(b, (uint64_t)free * one);
		tr_put(text, text, b);
		say("No space left", text);
		return;
	}
	int why = stops(what);
	if (why && !(asked & 1 << QUIET) && !(why > 1 && what == JOB_DELETE)) {
		strcpy(text, tr("The music stops"));
		ask(QUIET, title);
	} else if (what == JOB_DELETE) {
		ask_sure();
	} else {
		go();
	}
}

/* dot: the end of the file's name. An .MP3 is a recording if it is called like one, or lies where they do: what is called like any other song
 * belongs to somebody else. */
static int recorded(const char *dot)
{
	return same_name(dot, ".WAV") || (same_name(dot, ".MP3") && (is_rec(file_dir) || !memcmp(file_name, "MEMO", 4)));
}

/* A recording takes its marks along, an EPUB the text that was made of it, a text its cover, and a song its lyrics. Nobody is asked or told about
 * that file: only the work and the room for it count. Lyrics are somebody's own file, though. So they stay where they are if another song there needs
 * them as well, if some of that name are there already, which belong to another song, or if the song gets a number; and when it is deleted. */
static void find_beside(void)
{
	static const char words[] = ".lrc";
	uint32_t size = fs->csize * fs->ssize, lyrics = NONE, place, its = 0;
	char *dot = strrchr(strcpy(path, file_name), '.');
	if (what == JOB_DETAILS || job.folder || !dot || f_opendir(&level[0], file_dir) != FR_OK)
		return;
	const char *end = recorded(dot) ? ".MRK" : same_name(dot, ".EPUB") ? MADE_END : same_name(dot, ".TXT") ? COVER_END : words;
	int song = what != JOB_DELETE && !(asked & 1 << TAKEN) && player_supported(file_name);
	*dot = 0;
	while ((song || end != words) && job.place[1] == NONE && f_readdir(&level[0], &fno) == FR_OK && fno.fname[0]) {
		const char *rest = beyond(fno.fname, path);
		place = f_place(&level[0]);
		music();
		if (!rest || (fno.fattrib & AM_DIR))
			continue;
		if (same_name(rest, words)) {
			lyrics = place;
			its = (uint32_t)fno.fsize;
		} else if (same_name(rest, end)) {
			job.place[1] = place;
			its = (uint32_t)fno.fsize;
		} else if (what == JOB_MOVE && place != job.place[0] && rest == strrchr(fno.fname, '.') && player_supported(fno.fname)) {
			song = 0;
		}
	}
	if (song && lyrics != NONE && job.place[1] == NONE) {
		path_join(path, job.to, file_name);
		strcpy(strrchr(path, '.'), words);
		if (!there_is())
			job.place[1] = lyrics;
	}
	if (job.place[1] != NONE) {
		job.clusters += (its + size - 1) / size;
		job.pieces += 25;
	}
}

/* One more file or folder: how much it is, and how much work */
static void add_up(int w)
{
	uint32_t size = fs->csize * fs->ssize, goes = what == JOB_DELETE || job.moving, entry = 96 + (uint32_t)strlen(fno.fname) / 13 * 32;
	if (w == FOLDER) {
		folders++;
		job.clusters++;
		job.pieces += goes;
		entries += entry;
	} else if (w >= NAMELESS) {
		odd += w == NAMELESS;
		big += w == TOO_BIG;
	} else if (w == A_FILE && !(job.adding && there_is() % EMPTY)) {
		uint32_t n = (uint32_t)((fno.fsize + size - 1) / size);
		job.files++;
		entries += entry;
		bytes += fno.fsize;
		job.clusters += n;
		job.pieces += what == JOB_DELETE ? 0 : (uint32_t)((fno.fsize + 4095) / 4096) * 4 + 20; /* writing takes three times as long as reading */
		job.pieces += goes + goes * (n / fs->ssize >> (fs->fs_type == FS_EXFAT ? 5 : fs->fs_type < FS_FAT32)); /* big files go bit by bit: f_remove() */
	}
}

/* some more of them */
static void count(void)
{
	uint32_t t = clock_ms();
	do {
		if (table == UNDER_WAY) { /* that comes after all of them */
			if (tally.at == tally.end || !count_on(fs, &tally)) {
				table = DONE;
				consider();
				return;
			}
			music();
			continue;
		}
		int w = walk();
		if ((!deep && w == A_FILE) || (deep == 1 && w == FOLDER)) /* the one chosen */
			dates = (uint32_t)fno.fdate << 16 | fno.fattrib;
		if (w == OVER) {
			job.clusters += entries / (fs->csize * fs->ssize);
			find_beside();
			consider();
			return;
		}
		if (w == WRONG) {
			say("Can't do it", !deep ? "It is gone" : "One of its folders can't be opened");
			return;
		}
		add_up(w);
		music();
	} while (clock_ms() - t < 12);
}

static int open(void)
{
	static const char *const titles[] = { "Copy", "Move", "Delete", "Details" };
	DIR d;
	const char *no = 0;
	what = (uint8_t)(app_page - PAGE_FILE);
	memcpy(&job, scratch, sizeof(job));
	job.files = job.clusters = job.pieces = 0;
	job.place[1] = job.place[2] = NONE;
	job.adding = job.moving = 0;
	title = titles[what];
	seen = store_rev;
	path_join(path, file_dir, file_name);
	app_page = job.folder ? PAGE_FOLDER : PAGE_FILE;
	if (what >= JOB_DELETE)
		job.to[0] = 0;
	else
		job.moving = what == JOB_MOVE && store_of(job.to) != store_of(file_dir);
	int s = store_of(job.to[0] ? job.to : file_dir);
	const char *inside = beyond(job.to, path);
	if (f_opendir(&d, s ? "1:/" : "/") != FR_OK)
		no = "The card is no longer there";
	else if ((what == JOB_DELETE || what == JOB_MOVE) && !np_paused && stops(what) > 1)
		no = "It is playing right now. Pause the music first";
	else if (inside && (!*inside || *inside == '/'))
		no = "A folder can't go into itself";
	else if (what == JOB_MOVE && !strcmp(job.to, file_dir))
		no = "It is already here";
	fs = d.obj.fs;
	if (no) {
		say(title, no);
		return 1;
	}
	path_join(path, job.to, file_name);
	int is = what < JOB_DELETE ? there_is() : 0;
	/* Nobody could open a folder with a longer path. If one is there already it gets a number, and its name may lose letters for that, but not all */
	if (what < JOB_DELETE && job.folder && (strlen(path) >= sizeof(file_dir) || (is && strlen(job.to) > sizeof(file_dir) - 12))) {
		say(title, "Too many folders");
		return 1;
	}
	if (is) {
		strcpy(text, tr(is == FOLDER ? "There is a folder with this name" : "There is a file with this name"));
		ask(TAKEN, title);
		rows += what == JOB_COPY && job.folder && is == FOLDER;
	}
	return 1;
}

static int key(int k)
{
	if (app_busy == APP_OVER)
		return 1;
	if (k == KEY_YES) {
		go();
		return 0;
	}
	if (page != ASK)
		return k != KEY_BACK && k != KEY_PREV && (k != KEY_PLAY || counts());
	int row = answer_key(k);
	if (row < 0) /* no other */
		return row != -2;
	if (row == rows - 1)
		return 0;
	if (question == TAKEN) {
		job.adding = row == 1;
		show(COUNT);
	} else {
		consider();
	}
	return app_busy != APP_OVER;
}

static void tick(void)
{
	static uint32_t t;
	app_busy = page == ASKED ? APP_OVER : page == COUNT; /* asked, and the answer was no */
	if (seen != store_rev) { /* another card may be in, and this is not about that one */
		app_page = PAGE_FIRST;
		app_busy = APP_OVER;
	}
	if (app_busy == APP_OVER)
		return;
	if (page == COUNT)
		count();
	if (page == ASK)
		answer_tick();
	if (page == COUNT && clock_ms() - t > 150) {
		t = clock_ms();
		app_draw(HDR_H, LCD_H - HDR_H);
	}
}

static void close(void)
{
	if (app_busy == APP_OVER)
		memcpy(scratch, &job, sizeof(job));
	make_way(0);
}

APP_HEAD app_fileask = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };
