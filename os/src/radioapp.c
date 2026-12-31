/* The radio's screens: its own with the visualizer, a menu, the stations, the search through the whole band, the region, and
 * what the chip reports. The radio goes on without them (radio.h); what main.c has for them is in air.h. See also app.h.
 *
 * The stations are kept in a text file in the player itself, a line for each, to be read and changed on a computer, too:
 *     * 101.9 ++++ NIGHT FM
 * The star marks a favourite, the number of plus signs says how strong it came in. Both may be missing, and the name. */
#include <string.h>
#include "app.h"
#include "air.h"
#include "radio.h"
#include "tapes.h"
#include "settings.h"
#include "library.h"
#include "nand.h"
#include "player.h"
#include "guard.h"
#include "codec.h" /* codec_mem */
#include "place.h"
#include "style.h"
#include "keys.h"
#include "lcd.h" /* clock_ms() */
#include "ui.h"
#include "radioart.h"

enum { V_SCREEN, V_MENU, V_LIST, V_STATION, V_FIND, V_REGION, V_CHIP };
enum { M_LIST, M_TAPE, M_STAR, M_SLEEP, M_REGION, M_CHIP, M_ROWS };
enum { O_LISTEN, O_STAR, O_REMOVE, O_ROWS };

static int view, sel, top, fits;  /* fits: so many rows are in sight */
static int glide;                 /* the highlight is this many pixels short of its row */
static uint8_t shown[STATIONS];   /* the stations of this region, in the order of the list */
static int nshown;
static int secs = -1;             /* of the recording; -1 = none */
static int phones;                /* wired headphones, the antenna, are in */
static int touring;               /* it listens into the new stations, one after the other, for their names.. */
static uint32_t tour_t, home;     /* ..since when into this one; the station from before */

/* room for the file with the stations */
static union { char text[4097]; uint32_t word[1024]; } page;

__attribute__((noinline)) static const struct region *here(void) { return &regions[set.region]; } /* noinline: 80 bytes less */
static void look_at(int v, int row);

/* ---------- small things ---------- */

static char *add(char *to, const char *s) /* returns the new end */
{
	while (*s)
		*to++ = *s++;
	*to = 0;
	return to;
}

static char *mhz(char *b, uint32_t khz) /* "101.9" */
{
	khz_str(b, khz);
	*strchr(b, ' ') = 0;
	return b;
}

static char *num(char *to, uint32_t n) /* the same */
{
	num_str(to, n);
	return to + strlen(to);
}

static int bars_of(int strength) { return strength < 22 ? 1 : strength < 31 ? 2 : strength < 41 ? 3 : 4; } /* as radio_bars */

/* one of radioart.h */
static void picture(const uint8_t *p, int x, int y, uint16_t c)
{
	for (int i = 0; i < 144; i++) {
		uint16_t *to = g_line(y + i / 12);
		int at = x + i % 12;
		if (to && at >= g_x0 && at < g_x1)
			to[at] = g_mix(to[at], c, (p[i / 4] >> (6 - 2 * (i & 3)) & 3) * 16 / 3);
	}
}

static void large(int y, const char *s) { ui_center(y, &f_bold, s, T->text); }

/* in the middle; what is too long moves through */
static void middle(int y, const struct font *f, const char *s, uint16_t c)
{
	int w = g_width(f, s);
	ui_text(f, w > LCD_W - 12 ? 6 : 64 - w / 2, y, LCD_W - 12, s, c, 1);
}

static uint16_t shade(int i, uint16_t c) { return i == sel ? T->sel_text : c; } /* a colour on the highlight, if it is on row i */

/* how strong a station comes in: four bars, the lowest 4 high, in row i, or -1 */
static void bars(int x, int y, int n, int wide, int i)
{
	uint16_t off = g_mix(i == sel ? T->sel : T->bg, shade(i, T->dim), 5);
	for (int k = 0; k < 4; k++)
		g_rrect(x + k * (wide + 1 + wide / 3), y - 4 - k * 2, wide, 4 + k * 2, wide / 3, k < n ? shade(i, T->accent) : off);
}

/* ---------- the stations ---------- */

static unsigned freq(const struct station *s) { return s->at & 0x7ffu; }
static int strong(const struct station *s) { return s->at >> 11 & 7; }
static unsigned place(const struct station *s) { return (s->at ^ FAVOURITE) & 0x87ffu; } /* favourites first, then from low to high */
static int is_here(unsigned f)
{
	const struct region *r = here();
	return f >= r->low && f <= r->high && (f - r->low) % r->step == 0;
}

static void arrange(void)
{
	nshown = 0;
	for (int i = 0; i < nstations; i++) {
		struct station s = stations[i];
		int k = i;
		for (; k && place(&stations[k - 1]) > place(&s); k--)
			stations[k] = stations[k - 1];
		stations[k] = s;
	}
	for (int i = 0; i < nstations; i++)
		if (is_here(freq(&stations[i])))
			shown[nshown++] = (uint8_t)i;
}

static uint32_t khz_of(int i) { return STATION_KHZ(&stations[shown[i]]); }

static int row_of(uint32_t khz)
{
	for (int i = 0; i < nshown; i++)
		if (khz_of(i) == khz)
			return i;
	return 0;
}

static const char *is_favourite(uint32_t khz)
{
	struct station *s = station_at(khz);
	return s && s->at & FAVOURITE ? "Yes" : "No";
}

static void drop(struct station *s)
{
	nstations--;
	memmove(s, s + 1, (size_t)(&stations[nstations] - s) * sizeof(*s));
}

/* Puts a station into the list, or what is new about it. In a full list a favourite takes the place of the weakest other. */
static int put(const struct station *n)
{
	struct station *s = station_at(STATION_KHZ(n));
	if (s) {
		s->at |= n->at & FAVOURITE;
		if (strong(n))
			s->at = (uint16_t)((s->at & 0x87ff) | (n->at & 0x7800));
		if (!s->name[0])
			memcpy(s->name, n->name, 8);
		return 1;
	}
	if (nstations == STATIONS) {
		struct station *weak = stations;
		for (s = stations; s < stations + STATIONS; s++)
			if (s->at >> 11 < weak->at >> 11)
				weak = s;
		if (weak->at & FAVOURITE || n->at >> 11 <= weak->at >> 11) /* a favourite counts more than any strength */
			return 0;
		drop(weak);
	}
	stations[nstations++] = *n;
	return 1;
}

/* ---------- the list, a text that can be changed on a computer, in the player itself ---------- */

/* The file holds it twice, each at its own place and with the same letter at the beginning and the end. It is written over the
 * old one, first to one place and then to the other: so one of the two is whole at any moment, whenever the power or a card goes
 * away, and it takes only a few writes. The flash memory needs up to 40 ms for each. */
static const char list_file[] = "/Radio.txt";
#define TITLE "Radio stations (?). * = favorite\r\n"
#define MARK  16   /* the letter's place in it */
#define COPY  2048 /* bytes: whole sectors, and room for the longest list */
_Static_assert(2 * COPY < sizeof(page.text) && STATIONS * 31 + sizeof(TITLE) < COPY - 3, "a line has 31 bytes at most");

static char mark;
static int cannot; /* it could not be read or written: not again and again */

/* One line after the other. What does not begin with a frequency, but for the star, is left out. */
static void stations_from(const char *p)
{
	for (const char *title = p; *p && (*p != TITLE[0] || p == title);) { /* a second title: the same once more */
		struct station s = { 0 };
		uint32_t f = 0;
		int n = 0, star = 0, plus = 0;
		for (; *p && *p != '\n' && (*p < '0' || *p > '9'); p++)
			star |= *p == '*';
		for (; *p >= '0' && *p <= '9'; p++)
			f = f < 10000 ? f * 10 + (uint32_t)(*p - '0') : f;
		f *= 10;
		if ((*p == '.' || *p == ',') && p[1] >= '0' && p[1] <= '9') {
			f += (uint32_t)(p[1] - '0');
			for (p += 2; *p >= '0' && *p <= '9'; p++)
				;
		}
		const char *name = p;
		while (*name == ' ' || *name == '\t' || *name == '+')
			name++;
		while (name > p && name[-1] == '+' && (uint8_t)*name > ' ') /* it belongs to the name */
			name--;
		for (; p < name; p++)
			plus += *p == '+' && plus < 4;
		for (; *p && *p != '\n' && *p != '\r'; p++) {
			uint8_t c = (uint8_t)*p;
			if ((c & 0xc0) == 0x80)
				continue; /* the rest of a letter */
			if (c >= 0xc0)
				c = (c == 0xc2 || c == 0xc3) && ((uint8_t)p[1] & 0xc0) == 0x80 ? (uint8_t)(c << 6 | (p[1] & 0x3f)) : '?';
			if (n < 8)
				s.name[n++] = (char)(c < ' ' || c == 0x7f || (c >= 0x80 && c < 0xa0) ? ' ' : c);
		}
		while (*p == '\n' || *p == '\r')
			p++;
		if (f < 760 || f > 1080)
			continue;
		while (n && s.name[n - 1] == ' ') /* nothing but spaces is no name */
			s.name[--n] = 0;
		for (; n && n < 8; n++)
			s.name[n] = ' ';
		s.at = (uint16_t)(f | (uint32_t)plus << 11 | (star ? FAVOURITE : 0));
		put(&s);
	}
}

static char *line_of(char *p, const struct station *s)
{
	if (s->at & FAVOURITE)
		p = add(p, "* ");
	p += strlen(mhz(p, STATION_KHZ(s)));
	*p++ = ' ';
	for (int i = strong(s); i; i--)
		*p++ = '+';
	*p++ = ' ';
	radio_letters(p, s->name, 8);
	return add(p + strlen(p), "\r\n");
}

static void list_write(void)
{
	FIL f;
	UINT n = 0;
	const char *path = own_file(list_file);
	if (!stations_new || cannot || !path)
		return;
	cannot = 1;
	if (f_open(&f, path, FA_OPEN_ALWAYS | FA_WRITE) != FR_OK)
		return;
	memset(page.text, ' ', COPY);
	char *p = add(page.text, TITLE);
	for (int i = 0; i < nstations; i++)
		p = line_of(p, &stations[i]);
	*p = ' ';
	mark = mark >= 'a' && mark < 'z' ? (char)(mark + 1) : 'a';
	page.text[MARK] = mark;
	add(page.text + COPY - 3, "a\r\n")[-3] = mark;
	FRESULT r = FR_OK;
	FSIZE_t good = f_size(&f);
	/* the second place first, but not in a new file: before it would lie what the storage held there earlier */
	for (int i = 0, old = good != 0; i < 2 && r == FR_OK; i++) {
		player_fill();
		r = f_lseek(&f, (FSIZE_t)(old ^ i) * COPY);
		if (r == FR_OK)
			r = f_write(&f, page.text, COPY, &n);
		if (r == FR_OK)
			r = n < COPY ? FR_DENIED : f_sync(&f);
		if (r == FR_OK)
			good = f_size(&f);
	}
	player_fill();
	if (r == FR_DENIED) { /* no room for a second one: it gets its length back, or that would lie in it now */
		f_lseek(&f, good);
		f_truncate(&f);
		f_close(&f);
	} else if (r == FR_OK && f_close(&f) == FR_OK) { /* after an error it stays as it was noted last */
		stations_new = cannot = 0;
	}
}

static int whole(const char *copy) { return copy[MARK] >= 'a' && copy[MARK] == copy[COPY - 3]; }

/* Bytes read. Without such letters it was written, or changed, on a computer. */
static UINT list_from(const char *path)
{
	FIL f;
	UINT n = 0;
	const char *text = page.text;
	player_fill();
	memset(page.text, 0, sizeof(page.text));
	FRESULT r = f_open(&f, path, FA_READ);
	if (r == FR_OK) {
		r = f_read(&f, page.text, sizeof(page.text) - 1, &n);
		f_close(&f);
	}
	if (!whole(text) && whole(text + COPY))
		text += COPY;
	mark = text[MARK];
	if (r == FR_OK)
		stations_from(text);
	else if (r != FR_NO_FILE && path != list_file) /* nothing is written over a file that could not be read (own_file() never gives list_file) */
		cannot = 1;
	return n;
}

/* The player's list comes to what is known already, or, if it has none of its own yet, one that lies on a card. */
static int list_read(void) /* 1 = there may be more now */
{
	static uint32_t seen;
	if (seen == store_rev)
		return 0;
	seen = store_rev;
	cannot = 0;
	const char *path = own_file(list_file);
	if (path && !list_from(path) && HAS(CARD) && list_from(list_file))
		stations_new = 1;
	arrange();
	list_write();
	return 1;
}

static void changed(void)
{
	stations_new = 1;
	arrange();
	if (!tape_on) /* else tick() does it, now and then, or close() */
		list_write();
}

/* ---------- recording ---------- */

/* 0 = it runs; else what is wrong */
static const char *record(void)
{
	char name[24], path[64], *p;
	const char *dir = rec_dir();
	FRESULT r = FR_EXIST;
	if (radio_state != RADIO_ON || radio_nothing)
		return "No station yet";
	if (!dir)
		return no_place();
	int own = store_of(dir) == OWN;
	const char *full = own ? "The player is full" : "The card is full", *fails = own ? "Can't save: try again" : "Can't write to card";
	/* What takes its time is done now, and not while it records: up to two seconds each time. What is far from being needed is
	 * left out when there is much of it, for the song that is on does not wait. */
	uint32_t t0 = clock_ms();
	if (own || nand_due())
		ui_message_now("Getting ready");
	while ((nand_due() || (own && clock_ms() - t0 < 4000)) && nand_tidy(own))
		;
	f_mkdir(dir); /* it may be there already */
	int64_t room = place_room(dir);
	if (!room)
		return full;
	uint32_t number = tape_name(name);
	DWORD begin = place_find(dir, codec_mem);
	for (int tries = 0; r == FR_EXIST && tries < 9; tries++) {
		p = add(add(add(path, dir), "/"), name);
		if (number++) {
			num_str(p = add(p, " ("), number);
			p = add(p + strlen(p), ")");
		}
		add(p, ".WAV");
		r = f_open(&tape_file, path, FA_CREATE_NEW | FA_WRITE);
	}
	if (r != FR_OK)
		return r == FR_DENIED ? full : fails;
	r = tape_start(begin, own && room >= 0 && room < TAPE_MOST ? (uint32_t)room : TAPE_MOST); /* a card says itself when it is full */
	if (r == FR_DENIED)
		f_unlink(path);
	return r == FR_OK ? 0 : r == FR_DENIED ? full : fails;
}

/* ---------- its own screen ---------- */

static int hint = 1;     /* the last line says what the buttons do.. */
static uint32_t hint_t;  /* ..for a while after a press */

static void buttons(void)
{
	const char *only = radio_state == RADIO_FAILED ? "Try again" : radio_khz ? 0 : "Find one";
	if (only) {
		ui_button(0, KEY_Y, &k_play, only);
	} else if (have_vol() || air_paused) { /* M and Down are not needed for the volume */
		ui_button(3, KEY_Y, &k_menu, "Menu");
		ui_button(62, KEY_Y, air_paused ? &k_play : &k_pause, 0);
		ui_button(-3, KEY_Y, &k_vol, "List");
	} else {
		g_icon(&s_prev, 40, 146, T->accent);
		g_icon(&s_pause, 58, 146, T->text);
		g_icon(&s_next, 76, 146, T->accent);
	}
}

/* next to nothing comes in */
static int weak(void) { return radio_bars < 2 && (radio_state == RADIO_ON || radio_state == RADIO_SEARCHING || air_paused || radio_nothing); }

static int looking(void) { return radio_state == RADIO_SEARCHING || (!radio_khz && !air_paused && radio_state != RADIO_FAILED); }

static const char plug[] = "Plug in headphones";

/* does its name say more than its frequency? Some have that for a name */
static int named(const char *name, uint32_t khz)
{
	char is[12]; /* "101.9 MHz" for a moment */
	return *name && strcmp(name, mhz(is, khz));
}

static const char *reception(int bars) { return bars < 3 ? "Weak signal" : "Good signal"; }

static const char *title(void)
{
	if (radio_state == RADIO_FAILED)
		return "No answer";
	if (weak() && !phones && !radio_name[0])
		return plug;
	if (looking())
		return "Searching";
	if (!radio_khz || radio_nothing)
		return "No station";
	if (named(radio_name, radio_khz))
		return radio_name;
	return radio_raw[1] ? reception(radio_bars) : ""; /* it is not known yet */
}

/* what the last line has to say; 0 = the buttons */
static const char *line(void)
{
	if (weak() && !phones)
		return radio_name[0] ? plug : "as the antenna";
	if (looking()) /* the buttons come with the station */
		return "";
	if (hint || air_paused || radio_state == RADIO_FAILED)
		return 0;
	return radio_text[0] ? radio_text : weak() ? "Let the cable hang" : 0;
}

static int long_line(void) { const char *s = line(); return s && g_width(&f_body, s) > LCD_W - 12; }

static void head(void)
{
	char t[12];
	if (!g_hit(0, HDR_H))
		return;
	int end = ui_status("", T->dim), x = 6, w = 0;
	if (!end || ui_says)
		return;
	if (secs >= 0) {
		time_str(t, (uint32_t)secs);
		w = 14 + g_width(&f_body, t);
	}
	if (end - w >= 26) { /* what there is room for beside the recording */
		bars(x, 15, radio_bars, 3, -1);
		x += 23;
		if (radio_stereo && radio_bars && end - w >= 42) {
			g_icon(&s_stereo, x, 3, T->accent);
			x += 16;
		}
	}
	if (w) {
		g_rrect(x, 5, 9, 9, 4, ui_rec());
		g_text(&f_body, x + 13, 2, t, T->text);
	}
}

static void own(void)
{
	char b[24];
	air_moon();
	large(54, mhz(b, radio_khz ? radio_khz : here()->low * FM_STEP));
	head();
	const char *s = title(), *more = line();
	middle(126, s == radio_name ? &f_bold : &f_body, s, T->text); /* in bold only who is to be heard */
	if (more)
		middle(144, &f_body, more, T->dim);
	else
		buttons();
}

static void own_tick(uint32_t now, int timer, int plug)
{
	static uint32_t rev, sum;
	static const char *told;
	static int scrolled;
	const char *s = title();
	if (looking())
		hint_t = now;
	int h = now - hint_t < 6000, other = h != hint || plug || rev != radio_rev || s != told;
	told = s;
	if (other) {
		hint = h;
		rev = radio_rev;
		uint32_t is = line() ? name_sum(line(), 32) : 0;
		if (is != sum) /* another text begins at its beginning */
			ui_scroll = 0;
		sum = is;
		app_draw(air_paused ? HDR_H : 126, LCD_H); /* while it is silent nobody else draws the frequency anew */
	}
	if (other || timer)
		app_draw(0, HDR_H);
	if (scrolled != ui_scroll && long_line())
		app_draw(144, 16);
	scrolled = ui_scroll;
}

/* Whoever wants to hear something: it goes on, also after it did not answer. 0 = it asks first where to play */
static int is_on(void)
{
	if (air_paused)
		air_key(KEY_PLAY);
	if (radio_state == RADIO_FAILED) {
		radio_stop();
		radio_start();
	}
	return !air_paused;
}

static void turn(int up) /* the dial: one channel */
{
	uint32_t step = here()->step * FM_STEP;
	radio_tune(up ? radio_khz + step : radio_khz - step, 0);
	radio_keep(); /* also while it is paused */
}

static int own_key(int k)
{
	hint_t = clock_ms();
	switch (k) {
	case KEY_MENU:
	case KEY_DOWN:
		if (!have_vol() && !air_paused)
			volume_step(k == KEY_MENU ? 1 : -1);
		else
			look_at(k == KEY_MENU ? V_MENU : V_LIST, k == KEY_MENU ? 0 : row_of(radio_khz));
		return 1;
	case KEY_FWD:
	case KEY_RWD:
		turn(k == KEY_FWD);
		return 1;
	case KEY_PLAY:
		if (ask_tape())
			return 1;
		if (radio_state == RADIO_FAILED)
			return is_on();
	}
	return air_key(k) || k != KEY_BACK;
}

/* ---------- lists ---------- */

static int count(void)
{
	static const uint8_t n[] = { [V_MENU] = M_ROWS, [V_STATION] = O_ROWS, [V_REGION] = REGIONS, [V_CHIP] = 0 };
	return view == V_LIST ? nshown + !!nshown : n[view]; /* without a station a page of its own */
}

static void follow(void) { top = sel < top ? sel : sel >= top + fits ? sel - fits + 1 : top; }

static void look_at(int v, int row)
{
	view = v;
	sel = row;
	top = glide = 0;
	fits = v == V_LIST ? ROWS - 1 : ROWS; /* there the last line says what the buttons do */
	follow();
	hint_t = clock_ms();
	hint = 1;
	air_view(v == V_SCREEN);
}

static int row_at(int i) { return ROW_Y0 + (i - top) * ROW_H; }
static int row_seen(int i) { return i >= top && i < top + fits && g_hit(row_at(i), 21); }

static void row(int i, const struct icon *icon, const uint8_t *sign, const char *label, const char *meta)
{
	static const struct icon none; /* keeps the place for the sign */
	if (!row_seen(i))
		return;
	if (sign)
		picture(sign, 11, row_at(i) + 4, shade(i, T->accent));
	ui_row(row_at(i), icon ? icon : &none, label, meta, i == sel);
}

static void frame(const char *name)
{
	int n = count();
	ui_status(name, T->dim);
	if (n)
		ui_mark(row_at(sel) - glide);
	scroll_bar(top, fits, n);
}

static void draw_rows(void) { app_draw(ROW_Y0 - GLOW, LCD_H); }

static void move(int d)
{
	int n = count(), old = sel, was = top;
	if (!n)
		return;
	sel = (sel + d + n) % n;
	follow();
	glide = top == was && sel - old == d ? d * 15 : 0;
	draw_rows();
}

static void menu(void)
{
	static const char *const where[REGIONS] = { "Auto", "Europe", "America", "Japan" };
	char b[24];
	int y = row_at(M_TAPE) + 5;
	frame("Radio");
	num_str(b, (uint32_t)nshown);
	row(M_LIST, 0, r_list, nshown ? "Stations" : "Find stations", nshown ? b : "");
	time_str(b, (uint32_t)secs);
	row(M_TAPE, 0, 0, secs < 0 ? "Record" : "Stop", secs < 0 ? "" : b);
	g_rrect(12, y, 10, 10, secs < 0 ? 5 : 2, shade(M_TAPE, ui_rec()));
	row(M_STAR, 0, r_star, "Favorite", is_favourite(radio_khz));
	row(M_SLEEP, &s_moon, 0, "Sleep", sleep_word(b));
	row(M_REGION, 0, r_globe, "Region", where[set.region]);
	row(M_CHIP, 0, 0, "Signal", "");
	bars(12, row_at(M_CHIP) + 15, 4, 2, M_CHIP);
}

static void list(void)
{
	char b[24];
	if (!nshown) {
		frame("Stations");
		ui_page(46, &i_radio, "No stations yet", phones ? "The cable of your headphones is the antenna" : "Plug in headphones as the antenna");
		ui_button(3, KEY_Y, &k_play, "Find them all");
		return;
	}
	strcpy(b, "Stations");
	if (touring)
		num(add(num(add(b, "Names "), (uint32_t)sel + 1), "/"), (uint32_t)nshown);
	frame(b);
	for (int i = 0; i < nshown; i++) {
		struct station *s = &stations[shown[i]];
		int y = row_at(i);
		if (!row_seen(i))
			continue;
		if (s->at & FAVOURITE)
			picture(r_star, 8, y + 4, shade(i, T->accent));
		else if (strong(s))
			bars(9, y + 15, strong(s), 2, i);
		char is[12];
		radio_letters(b, s->name, 8);
		int own = named(b, khz_of(i));
		mhz(is, khz_of(i));
		g_text(&f_body, 54 - g_width(&f_body, is), y + 2, is, shade(i, own ? T->dim : T->text));
		ui_text(&f_body, 59, y + 2, 60, own ? b : "", shade(i, khz_of(i) == radio_khz && radio_state != RADIO_SEARCHING ? T->accent : T->text), 0);
	}
	row(nshown, &s_find, 0, "Find all again", "");
	ui_button(3, KEY_Y, &k_play, sel == nshown ? "Start" : touring ? "Stay" : "Listen");
	if (sel < nshown)
		ui_button(-3, KEY_Y, &k_next, "Menu");
}

static uint32_t chosen; /* the station whose options are on show */

static void options(void)
{
	char b[24];
	const struct station *s = station_at(chosen);
	int n = chosen == radio_khz && radio_state != RADIO_SEARCHING ? radio_bars : s ? strong(s) : 0, y = 108;
	frame(khz_str(b, chosen));
	row(O_LISTEN, &s_play, 0, "Listen", "");
	row(O_STAR, 0, r_star, "Favorite", is_favourite(chosen));
	row(O_REMOVE, 0, r_cross, "Remove", "");
	if (s)
		radio_letters(b, s->name, 8);
	if (s && named(b, chosen)) {
		large(98, b);
		y = 118;
	}
	if (n) { /* it has been measured */
		const char *how = reception(n);
		int x = (LCD_W - 24 - g_width(&f_body, how)) / 2;
		bars(x, y + 13, n, 3, -1);
		g_text(&f_body, x + 24, y, how, T->text);
	}
	if (sel) {
		const char *path = own_file(list_file);
		int stays = path && can_write(store_of(path));
		ui_center(142, &f_body, sel != O_STAR ? "Can be found again" : stays ? "At the top of the list" : "Until you switch off", T->dim);
	}
}

static void places(void)
{
	static const char *const name[REGIONS] = { "Automatic", "Europe, World", "America", "Japan" };
	static const char *const what[REGIONS] = { "The player finds the right one", "For most countries", "For the USA and Canada", "76 to 95 MHz" };
	frame("Region");
	for (int i = 0; i < REGIONS; i++)
		row(i, i == set.region ? &s_check : 0, 0, name[i], "");
	ui_below(REGIONS, 0, what[sel], 0, 0);
}

/* ---------- what the chip reports: where does the cable hang best? ---------- */

#define PAST 122 /* 18 seconds */
#define DEEP 66
#define FULL 44  /* the strength at the top: from 41 on it is very good, and more changes nothing that can be heard */
static uint8_t past[PAST], well;
static int newest;
static uint32_t past_khz; /* these three are from one moment */

static void look_now(void)
{
	int n = past[newest];
	if (radio_raw[1]) { /* 0: not asked yet since tuning */
		n = RADIO_STRENGTH;
		well = (uint8_t)radio_bars;
	}
	newest = (newest + 1) % PAST;
	past[newest] = (uint8_t)n;
	past_khz = radio_khz;
}

static int stands(void) { return air_paused || radio_state == RADIO_FAILED; }

static void chip(void)
{
	static const char *const word[] = { "No signal", "Very weak", "Weak", "Good", "Very good" };
	const char *not = air_paused ? "Paused" : stands() ? "No answer" : radio_state == RADIO_SEARCHING ? "Searching" : 0;
	char b[12];
	frame(khz_str(b, stands() ? radio_khz : past_khz));
	bars(3, 34, not ? 0 : well, 3, -1);
	g_text(&f_bold, 26, 21, not ? not : word[well], T->text);
	num_str(b, past[newest]);
	if (!not)
		g_text(&f_body, LCD_W - 3 - g_width(&f_body, b), 21, b, T->dim);
	for (int y = 38; y < 38 + DEEP; y++) {
		uint16_t *to = g_line(y);
		for (int i = 0, x = 3; to && i < PAST; i++, x++) {
			int up = 38 + DEEP - y, h = past[(newest + 1 + i) % PAST] * DEEP / FULL;
			h = h > DEEP ? DEEP : h;
			if (x < g_x0 || x >= g_x1)
				continue;
			if (up <= h)
				to[x] = up > h - 2 ? T->glow : g_mix(to[x], T->accent, 3 + (up * 40 / DEEP + ((x ^ y) & 1) * 2 + (y & 1)) / 4);
			else if (up == 31 * DEEP / FULL) /* from here on it is good */
				to[x] = g_mix(to[x], T->dim, i & 2 ? 6 : 0);
		}
	}
	ui_lines(107, phones ? "Go where the curve is highest" : "Plug in headphones as the antenna", T->dim);
	if (stands()) {
		ui_button(0, KEY_Y, &k_play, air_paused ? "Go on" : "Try again");
	} else {
		ui_button(16, KEY_Y, &k_menu, 0);
		ui_button(36, KEY_Y, &k_vol, "Fine-tune");
	}
}

static void chip_tick(uint32_t now)
{
	static uint32_t t;
	static int part;
	app_awake();
	if (now - t >= 150) {
		t = now;
		part = 0;
		look_now();
	} else if (part * STRIP_H < LCD_H) { /* bit by bit: text from the station that is not fetched at once is lost */
		app_draw(STRIP_H * part++, STRIP_H);
	}
}

/* ---------- all stations: the band as a skyline, and each station a star ---------- */

#define GROUND 106
#define HIGH   50   /* the highest tower */
static struct station fresh[STATIONS]; /* found so far, from low to high */
static int nfresh, begun, rounds, flash; /* flash: the star of `last` is bright for so long */
static uint32_t at, last;              /* looked at now; the last found */
static uint8_t sky[LCD_W];

static int spot(uint32_t khz) { return 8 + (int)((khz / FM_STEP - here()->low) * 111 / (uint32_t)(here()->high - here()->low)); }
static void star(int cx, int cy, int r, int light)
{
	for (int y = cy - r; y <= cy + r; y++) {
		uint16_t *to = g_line(y);
		for (int x = cx - r < g_x0 ? g_x0 : cx - r; to && x <= cx + r && x < g_x1; x++) {
			int a = x < cx ? cx - x : x - cx, b = y < cy ? cy - y : y - cy;
			int k = light - (a + b) * light / (r + 1) - 6 * (a < b ? a : b);
			if (k > 0)
				to[x] = g_mix(to[x], light > 16 ? T->text : T->glow, k > 16 ? 16 : k);
		}
	}
}

static void heaven(void)
{
	char b[24];
	int beam = spot(at);
	frame("Finding stations");
	large(22, mhz(b, at));
	for (int y = 42; y <= GROUND; y++) {
		uint16_t *to = g_line(y);
		int up = GROUND - y;
		for (int x = g_x0 > 8 ? g_x0 : 8; to && x < 120 && x < g_x1; x++) {
			int away = x < beam ? beam - x : x - beam, wide = 3 + up / 9;
			if (up < sky[x])
				to[x] = up + 1 == sky[x] ? T->glow : g_mix(to[x], T->accent, 3 + up * 10 / HIGH);
			if (away < wide) { /* the light that wanders along; its shades are dithered */
				int grain = ((x ^ y) & 1) << 3 | (y & 1) << 2 | ((x ^ y) & 2) | (y >> 1 & 1);
				to[x] = g_mix(to[x], T->glow, ((wide - away) * 160 / wide * (GROUND - 8 - up) / 98 + grain) >> 4);
			}
		}
	}
	g_rect(8, GROUND + 1, 112, 1, g_mix(T->bg, T->dim, 7));
	for (int i = 0; i < nfresh; i++) {
		int x = spot(STATION_KHZ(&fresh[i])), young = STATION_KHZ(&fresh[i]) == last ? flash : 0;
		star(x, GROUND - sky[x] - 7, 4 + young / 2, 16 + young);
	}
	for (uint32_t m = 80; m <= 105; m += 5)
		if (m * 10 > here()->low && m * 10 < here()->high) {
			num_str(b, m);
			g_text(&f_body, spot(m * 1000) - g_width(&f_body, b) / 2, GROUND + 3, b, T->dim);
		}
	add(num(b, (uint32_t)nfresh), nfresh == 1 ? " station" : " stations");
	large(125, b);
	ui_button(3, KEY_Y, &k_back, "Stop");
}

static void part(void) /* of it: the same, for gfx_box() */
{
	style_backdrop(0, PLAIN);
	heaven();
}

/* a mountain where something was heard */
static void raise(uint32_t khz, int strength)
{
	int x = spot(khz), h = strength > 64 ? HIGH : strength * HIGH / 64;
	for (int d = -4; d <= 4; d++) {
		int slope = h - d * d * 2 - (d < 0 ? -d : d) * 2;
		if (slope > sky[x + d])
			sky[x + d] = (uint8_t)slope;
	}
}

/* begins */
static void find(void)
{
	if (tape_on) {
		app_say("Stop recording first");
		return;
	}
	if (!is_on())
		return;
	home = radio_nothing ? 0 : radio_khz;
	nfresh = begun = rounds = flash = touring = 0;
	at = here()->low * FM_STEP;
	memset(sky, 0, sizeof(sky));
	look_at(V_FIND, 0);
}

static int nameless(int i) { return !stations[shown[i]].name[0]; }

/* on to the next station without a name; without one it is over */
static void tour_on(int from)
{
	while (from < nshown && !nameless(from))
		from++;
	touring = from < nshown;
	sel = touring ? from : row_of(home);
	follow();
	radio_tune(khz_of(sel), 0); /* also ends the search */
	tour_t = clock_ms();
	if (!touring)
		list_write();
	app_draw(0, LCD_H);
}

static void tour_tick(uint32_t now)
{
	uint32_t gone = now - tour_t;
	app_awake();
	if (radio_khz != khz_of(sel) || air_paused || radio_state == RADIO_FAILED) {
		touring = 0;
		app_draw(0, HDR_H);
	} else if (gone > 10000 || (gone > 2500 && (!nameless(sel) || !radio_got))) {
		tour_on(sel + 1);
	}
}

/* In America all stations are on odd tenths. With so many it can hardly be chance. */
static void guess_region(void)
{
	int even = 0;
	for (int i = 0; i < nfresh; i++)
		even += !(fresh[i].at & 1);
	if (set.region == ANYWHERE && nfresh >= 8) {
		set.region = even ? EUROPE : AMERICA;
		settings_save();
	}
}

/* all: the whole band was looked at, so what is no longer there leaves the list */
static void found_all(int all)
{
	radio_keen &= 2; /* from station to station quickly again, if there are any */
	for (int i = nstations; i-- && all && nfresh;) {
		struct station *s = &stations[i];
		int still = s->at & FAVOURITE || !is_here(freq(s));
		for (int k = 0; k < nfresh; k++)
			still |= freq(&fresh[k]) == freq(s);
		if (!still)
			drop(s);
	}
	for (int i = 0; i < nfresh; i++)
		put(&fresh[i]);
	if (all)
		guess_region();
	if (nfresh)
		changed();
	if (radio_state == RADIO_OFF || radio_state == RADIO_FAILED) { /* switched off from headphones, or it has failed */
		radio_khz = home;
		look_at(V_SCREEN, 0);
		return;
	}
	if (!nfresh) {
		radio_tune(home ? home : radio_khz, !home);
		look_at(home && nshown ? V_LIST : V_SCREEN, 0);
		return;
	}
	if (!station_at(home)) /* the strongest instead */
		for (int i = 0, most = 0; i < nfresh; i++)
			if (strong(&fresh[i]) > most) {
				most = strong(&fresh[i]);
				home = STATION_KHZ(&fresh[i]);
			}
	if (all) {
		look_at(V_LIST, 0);
		tour_on(0);
	} else {
		radio_tune(home, 0);
		look_at(V_LIST, row_of(home));
	}
}

/* The whole band was looked at. Where there is next to nothing, once more: weaker ones are better than none */
static void round_over(void)
{
	begun = 0;
	if (nfresh > 3 || radio_keen > 1 || guard_jack() != JACK_PHONES)
		found_all(1);
}

/* The light goes on to where the radio is now: 9 pixels to each side of it, before and after, have to be drawn. */
static void wander(void)
{
	int x0 = spot(at), far;
	if (at == radio_khz)
		return;
	at = radio_khz;
	far = spot(at) - x0;
	app_draw(22, 18);
	if (far < -7 || far > 8) /* once more from the beginning, for weaker ones */
		app_draw(36, GROUND + 1 - 36);
	else
		gfx_box(part, x0 - 16, 36, 34, GROUND + 1 - 36);
}

static void find_tick(uint32_t now)
{
	static uint32_t t;
	app_awake();
	if (radio_state == RADIO_FAILED || radio_state == RADIO_OFF) {
		found_all(0);
		return;
	}
	if (radio_state == RADIO_WAKING)
		return;
	if (!begun) {
		begun = 1;
		radio_keen = ++rounds;
		last = 0;
		radio_tune(here()->high * FM_STEP, 1);
		radio_search(1);
		wander();
		return;
	}
	if (radio_state == RADIO_SEARCHING) {
		if (at != radio_khz) {
			raise(at, RADIO_STRENGTH);
			wander();
			if (last && at < last && at > here()->low * FM_STEP) { /* around the end, and that was no station either */
				round_over();
				return;
			}
		}
	} else if (radio_nothing || (radio_found && radio_found <= last)) {
		round_over();
		return;
	} else {
		int i = 0;
		while (i < nfresh && STATION_KHZ(&fresh[i]) != radio_found)
			i++;
		if (radio_found && i == nfresh && i < STATIONS) {
			fresh[nfresh++].at = (uint16_t)(radio_found / FM_STEP | (uint32_t)bars_of(radio_best) << 11);
			raise(radio_found, radio_best);
			flash = 8;
			app_draw(125, 18);
		}
		if (radio_found)
			last = radio_found;
		radio_search(1);
		wander();
	}
	if (flash && now - t > 40) {
		t = now;
		flash--;
		gfx_box(part, spot(last) - 9, 32, 19, GROUND + 1 - 32);
	}
}

/* ---------- ---------- */

static void listen(uint32_t khz)
{
	touring = 0;
	look_at(V_SCREEN, 0); /* first: if it has to ask where to play, it comes back to there */
	radio_tune(khz, 0);
	is_on();
}

static void favour(uint32_t khz)
{
	struct station *s = station_at(khz), n = { .at = (uint16_t)(khz / FM_STEP | (uint32_t)radio_bars << 11 | FAVOURITE) };
	if (s)
		s->at ^= FAVOURITE;
	else if (!put(&n))
		app_say("The list is full");
	changed();
}

static int wanted; /* a recording, as soon as there is something to be heard */

static void choose(int right)
{
	switch (view) {
	case V_MENU:
		switch (sel) {
		case M_LIST:
			if (nshown)
				look_at(V_LIST, row_of(radio_khz));
			else
				find();
			break;
		case M_TAPE:
			if (tape_on) {
				tape_end();
				look_at(V_SCREEN, 0);
			} else {
				wanted = is_on();
			}
			break;
		case M_STAR:
			if (!radio_khz || radio_nothing || radio_state == RADIO_SEARCHING) {
				app_say("No station yet");
				break;
			}
			favour(radio_khz);
			draw_rows();
			break;
		case M_SLEEP: sleep_step(); break;
		case M_REGION: look_at(V_REGION, set.region); break;
		case M_CHIP:
			is_on();
			look_now();
			look_at(V_CHIP, 0);
			break;
		}
		break;
	case V_LIST:
		if (sel >= nshown)
			find();
		else if (right) {
			chosen = khz_of(sel);
			look_at(V_STATION, 0);
		} else {
			listen(khz_of(sel));
		}
		break;
	case V_STATION:
		if (sel == O_LISTEN) {
			listen(chosen);
		} else if (sel == O_STAR) {
			favour(chosen);
			draw_rows();
		} else {
			static char who[24]; /* it has to stay there until the answer */
			const struct station *s = station_at(chosen);
			radio_letters(who, s ? s->name : "", s ? 8 : 0);
			if (!named(who, chosen))
				khz_str(who, chosen);
			app_ask(&i_radio, who, "\nIt comes back with the next search", "Remove it");
		}
		break;
	case V_REGION: {
		uint32_t khz = radio_khz;
		set.region = (uint8_t)sel;
		set.radio = 0; /* that is counted from a region's lowest channel */
		arrange();
		if (khz)
			radio_tune(khz, radio_nothing);
		if (khz == radio_khz)
			radio_keep();
		else if (air_paused) /* that is not a station of this region: look for the first, now or later */
			radio_khz = 0;
		else
			radio_search(1);
		settings_save();
		look_at(V_MENU, M_REGION);
	}
	}
}

static void back(void)
{
	if (view == V_FIND)
		found_all(0);
	else if (view == V_STATION)
		look_at(V_LIST, row_of(chosen));
	else if (view == V_REGION || view == V_CHIP)
		look_at(V_MENU, view == V_REGION ? M_REGION : M_CHIP);
	else
		look_at(V_SCREEN, 0);
}

static int removed(void)
{
	struct station *s = station_at(chosen);
	int at = row_of(chosen);
	if (s)
		drop(s);
	changed();
	look_at(V_LIST, at && at == nshown ? at - 1 : at); /* the next one, to go on with that */
	app_say("Removed");
	return 1;
}

static int key(int k)
{
	if (k == KEY_YES)
		return removed();
	if (view == V_CHIP && (k == KEY_MENU || k == KEY_DOWN)) {
		if (radio_khz)
			turn(k == KEY_MENU);
		return 1;
	}
	if (view == V_SCREEN || (view == V_CHIP && k != KEY_BACK))
		return own_key(k);
	if (touring) { /* any button: this one, then */
		touring = 0;
		app_draw(0, HDR_H);
	}
	switch (k) {
	case KEY_MENU:
	case KEY_DOWN: move(k == KEY_DOWN ? 1 : -1); break;
	case KEY_PLAY:
	case KEY_NEXT:
		if (view == V_LIST && !nshown)
			find();
		else if (view != V_FIND)
			choose(k == KEY_NEXT);
		break;
	case KEY_PREV:
		if (view == V_MENU ? sel == M_STAR || sel == M_SLEEP : view == V_STATION && sel == O_STAR) { /* a value */
			choose(0);
			break;
		}
		/* fall through */
	default: back();
	}
	return 1;
}

static void tick(void)
{
	static uint32_t glide_t, seen, saved_t, second;
	uint32_t now = clock_ms();
	int s = tape_on ? (int)tape_secs() : -1, was = secs, plug = phones != (guard_jack() == JACK_PHONES);
	phones ^= plug;
	if (plug) {
		if (!phones)
			radio_bars = 0; /* and with them the antenna: what it received before is no longer true */
		app_draw(0, LCD_H);
	}
	if (list_read()) {
		if (view == V_LIST) /* another is in this place now */
			look_at(V_LIST, row_of(radio_khz));
		app_draw(0, LCD_H);
	}
	secs = s;
	if (wanted && radio_state != RADIO_WAKING && radio_state != RADIO_TUNING) {
		const char *wrong = record();
		wanted = 0;
		if (wrong)
			app_say(wrong);
		else
			look_at(V_SCREEN, 0);
		app_draw(0, LCD_H);
	}
	if (stations_new && now - saved_t > 30000) { /* a name was learned meanwhile */
		saved_t = now;
		if (!nand_due()) /* else with the next change, or when this is left */
			list_write();
	}
	if (glide && now - glide_t >= 10) {
		glide_t = now;
		glide /= 2;
		app_draw(row_at(sel - 1), 3 * ROW_H);
	}
	switch (view) {
	case V_SCREEN: own_tick(now, s != was, plug); break;
	case V_MENU: /* the time of the recording, and of the sleep timer */
		if (s != was || now / 1000 != second)
			app_draw(row_at(M_TAPE), 3 * ROW_H);
		break;
	case V_LIST:
		if (touring)
			tour_tick(now);
		/* fall through */
	case V_STATION:
		if (seen != radio_rev)
			draw_rows();
		break;
	case V_FIND: find_tick(now); break;
	case V_CHIP:
		if (!stands())
			chip_tick(now);
		else if (seen != radio_rev)
			app_draw(0, LCD_H);
		break;
	}
	seen = radio_rev;
	second = now / 1000;
}

static void scene(void)
{
	static void (*const draw[])(void) = { own, menu, list, options, heaven, places, chip };
	draw[view]();
}

static int open(void)
{
	hint_t = clock_ms();
	phones = guard_jack() == JACK_PHONES;
	arrange();
	list_read();
	return 1;
}

static void close(void) { list_write(); }

APP_HEAD app_radio = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };
