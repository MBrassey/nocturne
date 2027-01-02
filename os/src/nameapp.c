/* A new name for a file or a folder, or the name of a new folder: the page of letters, and all rules for names. Files and the Recorder open it
 * (files.h); what comes out of it goes to namejob.c, which changes the storage.
 *
 * The light moves the way the buttons lie: Previous left, Next right, M up, VOL down, and Play takes what lies in it. The letters of the
 * language in use come first, as lang/ has them; then figures, the signs that every system allows in a name, and the letters of others. What is
 * no letter by itself, as a tone in Vietnamese, shows what it makes of the letter before it. Back takes back what was done last. When there
 * is nothing left of that it leaves the page, and the old name stays. */
#include "files.h"
#include "fileui.h"
#include "codec.h"
#include "ff.h"
#include "nameart.h"
#include "player.h"
#include "settings.h"
#include "style.h"

static struct job job;
static char text[256];         /* the name, without its ending */
static int len, at, room;      /* its bytes, the cursor, and the most there may be */
static uint8_t whole;          /* all of it is chosen: the next letter takes its place */
static char ending[8];         /* ".mp3": that is kept, and not shown */

static void music(void)
{
	wdt_feed();
	player_fill();
}

/* ---------- what was typed ---------- */

/* Each step, the last one at the end: the bytes that went, where that was, how many they were, and how many came for them */
static uint8_t past[6000];
static int steps;

/* where the character before this place begins, and the one behind it */
static int before(int i)
{
	while (i && (text[--i] & 0xc0) == 0x80) {}
	return i;
}

static int behind(int i)
{
	const char *s = text + i;
	g_next(&s);
	return (int)(s - text);
}

static uint32_t last(void) /* the one before the cursor */
{
	const char *s = text + before(at);
	return at ? g_next(&s) : 0;
}

static void swap(int a, int gone, const char *s, int come)
{
	memmove(text + a + come, text + a + gone, (size_t)(len - a - gone + 1));
	memcpy(text + a, s, (size_t)come);
	len += come - gone;
	at = a + come;
}

/* From place a on so many bytes give way to s. */
static void change(int a, int gone, const char *s)
{
	int come = (int)strlen(s);
	if (come > gone && len - gone + come > room) { /* a folder that lies deep may have a longer one already */
		app_say("The name is full");
		return;
	}
	if (steps + gone + 3 > (int)sizeof(past))
		steps = 0;
	memcpy(past + steps, text + a, (size_t)gone);
	steps += gone;
	past[steps++] = (uint8_t)a;
	past[steps++] = (uint8_t)gone;
	past[steps++] = (uint8_t)come;
	swap(a, gone, s, come);
}

static void take_back(void)
{
	const uint8_t *p = past + steps;
	steps -= p[-2] + 3;
	swap(p[-3], p[-1], (const char *)past + steps, p[-2]);
}

#include "name_letters.h"

/* ---------- the page ---------- */

enum { COLUMNS = 6, LINES = 6, WIDE = 17, HIGH = 19, LEFT = 3, TOP = 43, BESIDE = 115, NAME_X = 5, NAME_W = 118 };
static uint16_t cell[240];
static int cells, pos, top;    /* pos: the letter in the light, or the one beside it; top: the first line in sight */
static enum { LETTERS, KEYS, NAME } where;
static int passing;            /* the key that led to the name while it was chosen: whoever only passes on the way to the last line has it chosen as before */
static enum { DELETE, SHIFT, SPACE, DONE } side; /* the keys beside the letters: in the first three lines, and in the others */
static enum { SMALL, CAPITAL, CAPITALS } shift;  /* CAPITAL: only the next one */
static struct box { int x, y, w, h; } light, goal; /* it glides from one to the other */
static uint8_t blink;
static uint32_t since;         /* the cursor is on from then on */

/* What the language needs that no text can say: the tones, for which lang/vi.txt has the letter a with each of them */
static void add_tones(void)
{
	static const uint16_t a[] = { 0xe0, 0xe1, 0x1ea3, 0xe3, 0x1ea1 };
	for (int i = 0; i < cells * 5 && set.language == VIETNAMESE; i++)
		if (cell[i / 5] == a[i % 5])
			cell[i / 5] = (uint16_t)(1 + i % 5);
}

static void add_all(const char *s, int also) /* also: if they are there already */
{
	uint32_t c;
	while ((c = g_next(&s))) {
		int i = also ? cells : 0;
		while (i < cells && cell[i] != c)
			i++;
		if (i == cells && cells < (int)(sizeof(cell) / 2))
			cell[cells++] = (uint16_t)c;
	}
}

static uint32_t capital(uint32_t c)
{
	static const uint8_t twice[] = { 0, 6, 17, 20, 23 };
	if (c == 'i' && set.language == TURKISH)
		return 0x130;
	if (c - 0x3041 < 86) /* the letters for foreign words */
		return c + 0x60;
	for (int i = 0; i < 5; i++) /* as on a Korean keyboard */
		if (c == 0x3131u + twice[i])
			return c + 1;
	return c == 0x3150 || c == 0x3154 ? c + 2 : ff_wtoupper(c);
}

static int kana(void) { return cell[0] == 0x3042; }

/* At the beginning the next letter is a capital by itself, where there are some. */
static void begins(void)
{
	if (shift != CAPITALS)
		shift = (whole || !at) && cell[0] < 0x3000 && capital(cell[0]) != cell[0] ? CAPITAL : SMALL;
}

/* What letter c makes of the text: so many characters in to; 0 = nothing, there. *gone: the one before the cursor gives way to them */
static int makes(uint32_t c, uint32_t *to, int *gone)
{
	uint32_t p = whole ? 0 : last();
	int n = c - 0x3131 < 51 ? syllable(p, c, to) : 0;
	*gone = 1;
	if (n)
		return n;
	if (c == FORMS || tone(c))
		return (to[0] = c == FORMS ? turned(p) : toned(p, c)) != 0;
	*gone = 0;
	to[0] = c;
	return !thai(c) || p - 0xe01 < 0x4e;
}

static void draw_all(void)
{
	app_draw(HDR_H - GLOW, LCD_H); /* the light on the name shines into the title line */
}

/* where the light belongs */
static struct box place(void)
{
	int y = TOP + (pos / COLUMNS - top) * HIGH - 1;
	if (where == NAME)
		return (struct box){ 2, HDR_H + 1, 123, 21 };
	if (where == LETTERS)
		return (struct box){ LEFT + pos % COLUMNS * WIDE - 2, y, WIDE + 4, HIGH + 2 };
	return (struct box){ BESIDE - 10, TOP + (int)side * HIGH - 1, 21, (side == DONE ? 3 : 1) * HIGH + 2 };
}

static int all_lines(void) { return (cells + COLUMNS - 1) / COLUMNS; }

/* The letter at this place, or the last one if there are not so many */
static void light_on(int i) { pos = i < cells ? i : cells - 1; }

static int apart(int a, int b) { return a < b ? b - a : a - b; }
static int nearer(int a, int b) { return apart(a, b) < 2 ? b : (a + b) / 2; }

/* The light moves on; across: also to the keys, and there to the one in this line. */
static void go(int across)
{
	int line = pos / COLUMNS, was = top, off = !blink;
	top = line < top ? line : line >= top + LINES ? line - LINES + 1 : top;
	line -= top;
	if (across && where == KEYS)
		side = line > DONE ? DONE : line;
	goal = place();
	since = clock_ms();
	blink = 1;
	if (top != was || apart(light.x, goal.x) > 24 || apart(light.y, goal.y) > 3 * HIGH) {
		light = goal;
		draw_all();
	} else if (off) { /* the cursor is there while somebody goes about */
		app_draw(HDR_H, 24);
	}
}

/* Something was typed or taken away. */
static void typed(void)
{
	whole = 0;
	begins();
	since = clock_ms();
	blink = 1;
	draw_all();
}

static void type(uint32_t c)
{
	char s[10];
	uint32_t to[2];
	int gone, n, k = 0;
	n = makes(shift ? capital(c) : c, to, &gone);
	if (!n)
		return;
	for (int i = 0; i < n; i++)
		k = put_utf8(s, k, sizeof(s), to[i]);
	s[k] = 0;
	gone = whole ? len : gone ? at - before(at) : 0;
	change((whole ? len : at) - gone, gone, s);
	typed();
}

static void delete(int run) /* run: so many were taken away already, one after the other. Then whole words go */
{
	int i = before(at);
	while (run > 5 && i && text[i - 1] != ' ')
		i = before(i);
	if (whole)
		change(0, len, "");
	else if (at)
		change(i, at - i, "");
	typed();
}

/* ---------- drawing ---------- */

static void sign(const uint8_t *p, int x, int y, uint16_t c)
{
	for (int i = 0; i < 256; i++) {
		uint16_t *to = g_line(y + i / 16);
		int x1 = x + i % 16;
		if (to && x1 >= g_x0 && x1 < g_x1)
			to[x1] = g_mix(to[x1], c, (p[i / 4] >> (6 - 2 * (i & 3)) & 3) * 16 / 3);
	}
}

/* A letter as it will be: 1 = it can be typed there */
static int face(uint32_t c, char *s)
{
	uint32_t to[2];
	int gone, n = 0, can;
	c = shift ? capital(c) : c;
	can = makes(c, to, &gone);
	if (thai(c)) { /* with all that it belongs to */
		int i = at;
		while (can && i && (i == at || thai(to[0])))  {
			const char *t = text + (i = before(i));
			to[0] = g_next(&t);
		}
		if (can)
			memcpy(s, text + i, (size_t)(n = at - i));
		else
			n = put_utf8(s, 0, 8, 0xe2d);
	} else if (c == FORMS || tone(c)) {
		c = can ? to[0] : c == FORMS ? c : toned('a', c);
	}
	s[put_utf8(s, n, 40, c)] = 0;
	return can;
}

static void scene_name(uint16_t c, uint16_t mark)
{
	const struct font *f = g_width(&f_bold, text) <= NAME_W ? &f_bold : &f_body;
	int w = g_width(f, text), n = g_part(f, text, text + at), left, x = NAME_X;
	char s[40];
	if (!g_hit(HDR_H, 24))
		return;
	face(cell[0], s);
	left = g_leftward(len ? text : s);
	n = left ? w - n : n; /* so far is the cursor from the left */
	if (w > NAME_W)
		x += n < NAME_W * 2 / 3 ? 0 : w - n < NAME_W / 3 ? NAME_W - w : NAME_W * 2 / 3 - n;
	else if (left)
		x += NAME_W - w;
	if (where != NAME)
		g_rect(NAME_X - 1, HDR_H + 22, NAME_W + 2, 1, mark);
	if (whole)
		g_rect(w > NAME_W ? NAME_X - 1 : x - 1, HDR_H + 2, (w > NAME_W ? NAME_W : w) + 2, 18, g_mix(T->bg, T->accent, 7));
	g_clipx(NAME_X - 1, NAME_X + NAME_W + 1);
	if (w > NAME_W) /* it goes on there */
		g_fade(x < NAME_X ? NAME_X - 1 : -99, x + w > NAME_X + NAME_W ? NAME_X + NAME_W + 1 : -99, 15);
	g_text(f, x, HDR_H + 2 + (18 - f->height) / 2, text, c);
	g_clipx(0, LCD_W);
	if (blink && !whole)
		g_rect(x + n - 2 * left, HDR_H + 3, 2, 16, mark);
}

static void scene_all(uint16_t c, uint16_t mark, uint16_t pale)
{
	const uint8_t *const shifts[] = { n_shift, n_next, n_caps };
	const uint8_t *const keys[] = { n_delete, shifts[shift], n_space };
	scene_name(c, mark);
	for (int i = top * COLUMNS; i < cells && i < (top + LINES) * COLUMNS; i++) {
		int x = LEFT + i % COLUMNS * WIDE, y = TOP + (i / COLUMNS - top) * HIGH;
		char s[40];
		if (!g_hit(y - 4, HIGH + 8) || x >= g_x1 + 4 || x + WIDE + 4 <= g_x0) /* some have marks above or below, or are wide */
			continue;
		int can = face(cell[i], s);
		g_text(&f_bold, x + (WIDE - g_width(&f_bold, s)) / 2, y + 1, s, can ? c : pale);
	}
	for (int i = 0; i < 3; i++)
		if (i != SHIFT || !kana())
			sign(keys[i], BESIDE - 8, TOP + i * HIGH + 1 - (i == SPACE), i || at ? mark : pale);
	if (kana()) { /* there are no capitals, but the letters for foreign words */
		char s[4];
		s[put_utf8(s, 0, sizeof(s), shift ? 0x3042 : 0x30a2)] = 0;
		g_text(&f_bold, BESIDE - g_width(&f_bold, s) / 2, TOP + HIGH + 1, s, mark);
	}
	g_large(&s_check, BESIDE - 9, TOP + 4 * HIGH + HIGH / 2 - 9, 18, len ? mark : pale);
}

static void scene(void)
{
	style_waves();
	ui_status(job.what == JOB_NAME ? "New name" : "New folder", T->dim);
	scroll_bar(top, LINES, all_lines());
	g_lit(light.x, light.y, light.w, light.h, 11, T->sel, 1);
	scene_all(T->text, T->accent, g_mix(T->bg, T->dim, 9));
	g_lit(light.x, light.y, light.w, light.h, 11, T->sel, 0);
	g_only(light.x, light.y, light.w, light.h);
	scene_all(T->sel_text, T->sel_text, g_mix(T->sel, T->sel_text, 6));
	g_only(0, 0, LCD_W, LCD_H);
}

/* ---------- rules for names ---------- */

/* Does another one here have this name? */
static int taken(const char *name)
{
	DIR d;
	int is = 0;
	for (FRESULT r = f_opendir(&d, file_dir); !is && r == FR_OK && (r = f_readdir(&d, &fno)) == FR_OK && fno.fname[0]; music())
		is = (job.what != JOB_NAME || f_place(&d) != job.place[0]) && (same_path(name, fno.fname) || same_path(name, fno.altname));
	return is;
}

/* Devices of Windows, whatever the ending is: nobody could open or delete such a file there. */
static int device(const char *s)
{
	static const char names[] = "CONPRNAUXNULCOMLPT";
	const char *dot = strchr(s, '.');
	int n = dot ? (int)(dot - s) : (int)strlen(s);
	for (int i = 0; i < 18; i += 3) {
		int fits = i < 12 ? n == 3 : n == 4 && (uint8_t)(s[3] - '1') < 9; /* the last two with a number */
		if (fits && !(((s[0] ^ names[i]) | (s[1] ^ names[i + 1]) | (s[2] ^ names[i + 2])) & 0x5f))
			return 1;
	}
	return 0;
}

static int apart_only(char c) { return c == ' ' || c == '.'; }

/* back to where it was opened, with the same thing highlighted */
static void as_it_was(void) { app_page = job.folder && job.what == JOB_NAME ? PAGE_FOLDER : PAGE_FILE; }

/* 1 = the page is over: the name goes to namejob.c, or it is the one that was there */
static int finish(void)
{
	int a = 0, n = len, k = (int)strlen(ending);
	char *to = job.to;
	while (n && apart_only(text[n - 1])) /* no system keeps these at the end; and what begins with a dot is hidden */
		n--;
	while (a < n && apart_only(text[a]))
		a++;
	n -= a;
	memcpy(to, text + a, (size_t)n);
	to[n] = 0;
	if (n <= k || !same_path(to + n - k, ending)) /* nobody needs it twice */
		strcpy(to + n, ending);
	if (!n) {
		app_say("Type a name first");
		return 0;
	}
	if (job.what == JOB_NAME && !strcmp(to, file_name)) {
		as_it_was();
		return 1;
	}
	if (device(to) || among(OWN_FILES, to) || taken(to)) {
		app_say(device(to) ? "Windows forbids it" : "This name is taken");
		return 0;
	}
	job.clusters = to_sum(&job);
	memcpy(scratch, &job, sizeof(job));
	app_page = JOB_GO;
	app_next = NEXT_APPS(APP_NAMEJOB, app_next - 1);
	return 1;
}

/* ---------- keys ---------- */

/* The cursor moves by one character, and is seen there at once: 0 = it is at the end of the name already. Whether anything can be deleted, and
 * which marks can be taken, depends on the letter before it. */
static int step(int right)
{
	int was = at, all;
	if (right != g_leftward(text))
		at = at < len ? behind(at) : at;
	else
		at = before(at);
	if (at == was)
		return 0;
	all = !at || !was;
	for (int i = 0; i < cells; i++)
		all |= cell[i] == FORMS || tone(cell[i]) || thai(cell[i]);
	blink = 1;
	if (all)
		draw_all();
	else
		app_draw(HDR_H, 24);
	return 1;
}

/* The light comes to the name: it is no longer chosen as a whole, and the cursor stands at its end. */
static void to_name(int k)
{
	where = NAME;
	passing = whole ? k : 0;
	if (!whole)
		return;
	whole = 0;
	begins();
	draw_all(); /* the letters are small ones now */
}

/* Play on a letter, in the name, or on one of the keys beside the letters; but not on DONE */
static int deleted; /* so many times in a row */
static void press(void)
{
	if (where == LETTERS) {
		type(cell[pos]);
	} else if (where == NAME) {
		where = LETTERS;
	} else if (side == DELETE) {
		delete(deleted++);
	} else if (side == SPACE) {
		type(' ');
	} else {
		shift = kana() ? CAPITALS - shift : (shift + 1) % 3;
		draw_all();
	}
}

/* In the name the cursor moves. The letters run on from line to line, with the keys beside them, so these two buttons are enough to get everywhere. */
static void sideways(int k)
{
	int right = k == KEY_NEXT || k == KEY_FWD, line = pos / COLUMNS, column = pos % COLUMNS;
	if (where == NAME) {
		passing = 0;
		if (!step(right) && k == KEY_NEXT) { /* held, it stays at the end */
			where = LETTERS;
			pos = 0;
		}
	} else if (where == KEYS) {
		where = LETTERS;
		if (k == KEY_NEXT)
			pos = line + 1 < all_lines() ? (line + 1) * COLUMNS : 0;
	} else if (k == KEY_NEXT ? column < COLUMNS - 1 && pos < cells - 1 : column) {
		pos += k == KEY_NEXT ? 1 : -1;
	} else if (k == KEY_PREV && !pos) {
		to_name(0);
	} else {
		where = KEYS;
		if (k == KEY_PREV)
			pos--;
	}
}

/* Round and round, over the name */
static void up_or_down(int k)
{
	int up = k == KEY_MENU, line = pos / COLUMNS, column = pos % COLUMNS, last = all_lines() - 1;
	if (where == NAME) {
		where = LETTERS;
		light_on(up ? last * COLUMNS + column : column);
		if (passing == k) {
			whole = 1;
			begins();
			draw_all();
		}
	} else if (where == KEYS && (up ? side != DELETE : side != DONE)) {
		side += up ? -1 : 1;
		light_on((top + (int)side) * COLUMNS + COLUMNS - 1);
	} else if (where == LETTERS && (up ? line > 0 : line < last)) {
		light_on(pos + (up ? -COLUMNS : COLUMNS));
	} else {
		to_name(k);
	}
}

static int key(int k)
{
	if (k != KEY_PLAY || where != KEYS || side != DELETE)
		deleted = 0;
	switch (k) {
	case KEY_BACK:
		if (!steps) {
			as_it_was();
			return 0;
		}
		take_back();
		typed();
		return 1;
	case KEY_PLAY:
		if (where == KEYS && side == DONE)
			return !finish();
		press();
		break;
	case KEY_NEXT:
	case KEY_PREV:
	case KEY_FWD: /* held in the name: keys_seek in tick() */
	case KEY_RWD:
		sideways(k);
		break;
	case KEY_MENU:
	case KEY_DOWN:
		up_or_down(k);
	}
	go(k == KEY_NEXT || k == KEY_PREV);
	return 1;
}

static void tick(void)
{
	static uint32_t t;
	uint32_t now = clock_ms();
	int on = !((now - since) / 500 & 1);
	keys_hold = 0; /* Play held for a moment is a letter like any other: it must not lead to the music, or all that was typed would be gone */
	keys_seek = where == NAME ? 3 : 0;
	if (memcmp(&light, &goal, sizeof(light)) && now - t >= 10) {
		int y = light.y, end = light.y + light.h;
		light = (struct box){ nearer(light.x, goal.x), nearer(light.y, goal.y), nearer(light.w, goal.w), nearer(light.h, goal.h) };
		t = now;
		y = y < light.y ? y : light.y;
		end = end > light.y + light.h ? end : light.y + light.h;
		app_draw(y - GLOW, end - y + 2 * GLOW);
	}
	if (on != blink) {
		blink = (uint8_t)on;
		app_draw(HDR_H, 24);
	}
}

/* The letters to choose from: those of the language in use first, and in the end what others have */
static void lay_out(void)
{
	static const char letters[2][16] = { "abcdefghijklm", "nopqrstuvwxyz" };
	for (int i = 0; i < 2; i++)
		add_all(tr(letters[i]), 1);
	add_tones();
	add_all("1234567890-.,'&()!_+#@%=;[]~$^{}`", 0);
	for (int i = 0; i < 2; i++)
		add_all(letters[i], 0);
	for (uint32_t c = 0xdf; c < 0x100; c++) {
		char s[4];
		s[put_utf8(s, 0, sizeof(s), c)] = 0;
		if (c != 0xf7)
			add_all(s, 0);
	}
}

/* The name as it is. An ending of up to five letters and figures, with a letter among them, is kept and not shown */
static void take_name(void)
{
	strcpy(text, file_name);
	char *dot = strrchr(text, '.');
	int n = dot ? (int)strlen(dot + 1) : 0, kinds = 0; /* 1 = there are letters, 2 = and what is neither a letter nor a figure */
	for (int i = 0; i < n; i++)
		kinds |= (uint8_t)((dot[1 + i] | 32) - 'a') < 26 ? 1 : (uint8_t)(dot[1 + i] - '0') < 10 ? 0 : 2;
	if (!job.folder && n < 6 && kinds == 1 && dot != text) {
		strcpy(ending, dot);
		*dot = 0;
	}
}

static int open(void)
{
	int again = app_page & PAGE_OVER; /* after an alarm: see close() */
	char first[40];
	memcpy(&job, scratch, sizeof(job));
	if (again) {
		uint32_t is = job.pieces;
		job.pieces = 0;
		if (is != sum(&job, sizeof(job), 1)) { /* somebody else needed that memory meanwhile */
			app_page = PAGE_FILE;
			app_busy = APP_OVER;
			return 1;
		}
		app_page &= (uint8_t)~PAGE_OVER;
	}
	job.folder |= job.what == JOB_FOLDER;
	lay_out();
	if (job.what == JOB_NAME)
		take_name();
	len = at = (int)strlen(text);
	whole = len > 0;
	room = 255 - (int)(job.folder ? strlen(file_dir) + 1 : strlen(ending));
	if (again && strcmp(text, job.to)) { /* one step, which Back takes back */
		change(0, len, job.to);
		whole = 0;
	}
	begins();
	face(cell[0], first);
	pos = g_leftward(first) ? COLUMNS - 1 : 0; /* lang/ has their lines the other way round */
	light = goal = place();
	return 1;
}

/* An alarm comes: afterwards the page is opened again, with what was typed so far. */
static void close(void)
{
	if (!ringing)
		return;
	strcpy(job.to, text);
	job.pieces = 0;
	job.pieces = sum(&job, sizeof(job), 1);
	memcpy(scratch, &job, sizeof(job));
	app_page |= PAGE_OVER;
}

APP_HEAD app_name = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };
