/* The page of the song that plays: its picture (viz.c), its name and whose it is, how far it is. */
#include "shell.h"
#include "audio.h"
#include "clip.h"
#include "lists.h"
#include "lyrics.h"
#include "places.h"
#include "viz.h"

EXTRA char np_name[NAME];
int np_bar[NBANDS]; /* the measured pitches, falling slowly */
SHARED int np_sec, np_fill;
static uint32_t budget = 5; /* ms for drawing to each piece of sound */
const char *np_title(void) { return playing && player_title[0] ? player_title : np_name; }

void viz_begin(void)
{
	if (np_open)
		viz_frame(np_bar, np_fill * 256 / (LCD_W - 16), np_paused);
}

SHARED struct run np_run[2];
static int np_turn;
static void np_text(struct run *r, const struct font *f, int x, int y, int w, const char *s, uint16_t c)
{
	int was = ui_scroll;
	ui_scroll = np_paused ? 0 : r->at;
	r->end = ui_text(f, x, y, w, s, c, 1) && !np_paused ? UI_REST + g_width(f, s) + 24 : 0;
	ui_scroll = was;
}

static void big_title(void)
{
	const char *sung = lyrics_now(), *s = sung ? sung : np_title(); /* a line of the song takes the place of the title */
	const struct font *f = sung ? &f_body : &f_bold;
	int more = g_width(f, s) - (LCD_W - 12), x = 6 - (more < 0 ? more / 2 : 0);
	title_runs = sung && more > 0 ? 2 : 0;
	if (title_runs && !ui_scroll)
		ui_scroll = UI_REST + lyrics_moved(more);
	np_run[0].end = 0;
	if (sung)
		ui_text(f, x, 126, LCD_W - 12, s, T->text, 1);
	else
		np_text(&np_run[0], f, x, 126, LCD_W - 12, s, T->text);
}

/* The volume in the core of the picture, in the figures of a title, which are 9 x 10 */
static void loud_number(void)
{
	struct icon i = { 0, 9, 10 };
	int n = vol, at = n > 9 ? 64 : 53;
	do {
		i.off = (uint16_t)(f_bold.base + f_bold.gl['0' - ' ' + n % 10].off);
		g_large(&i, at, 61, 22, T->text);
		at -= 22;
	} while (n /= 10);
}

/* "1:23-1:45": what of the song is repeated; order and number don't matter then. For its two ends the signs beside the battery give way, and if there is
 * room left, the sign of repeating stands behind them */
static void part_line(void)
{
	char a[32], *to = time_str(a, player_resume_secs);
	strcpy(to, "-");
	if (part > 1)
		time_str(to + 1, clip.to);
	int end = ui_status(a, T->accent), x = 6 + g_width(&f_body, a) + 4;
	if (part > 1 && x + s_repeat.w <= end)
		g_icon(&s_repeat, x, 4, T->accent);
}

/* The order of play, the number of the song, and for a while who plays it */
static void order_line(void)
{
	char a[32], b[16];
	int end = ui_status(0, T->dim);
	if (!end) /* a message has all of the line */
		return;
	g_icon(set.shuffle ? &s_shuffle : &s_order, 5, 4, set.shuffle ? T->accent : T->dim);
	g_icon(repeat_icon[set.repeat], 19, 4, set.repeat ? T->accent : T->dim);
	num_str(b, (uint32_t)np_total);
	*a = 0;
	for (int form = 0; form < 3 && np_total; form++) { /* "1 / 9", or closer, or the number alone: what there is room for. Nothing before it is known */
		num_str(a, (uint32_t)(np_idx < 0 ? 0 : np_idx) + 1);
		if (form < 2) {
			strcpy(a + strlen(a), form ? "/" : " / ");
			strcpy(a + strlen(a), b);
		}
		if (g_width(&f_body, a) <= end - NP_COUNT)
			break;
	}
	np_run[1].end = 0;
	if (ui_says) /* the order of play and the battery stay in sight */
		g_text(&f_body, NP_COUNT + 2, 2, ui_says, T->text);
	else if (told & 4 && np_sec >= NP_WHICH && *player_artist && end > NP_COUNT + 44)
		np_text(&np_run[1], &f_body, NP_COUNT, 2, end - NP_COUNT, player_artist, T->dim);
	else
		ui_text(&f_body, NP_COUNT, 2, end - NP_COUNT, a, T->dim, 0);
}

/* How far the song is, and what Play, Next and Prev do */
static void time_line(void)
{
	char a[32], b[16];
	uint32_t longest = player_total_secs > player_secs ? player_total_secs : player_secs;
	int x = longest < 360000 ? 5 : 2;
	time_str(a, player_secs);
	time_str(b, player_total_secs);
	g_text(&f_body, x, 144, a, T->dim);
	if (player_total_secs) /* only once it is known */
		g_text(&f_body, LCD_W - x - g_width(&f_body, b), 144, b, T->dim);
	g_icon(np_paused ? &s_play : &s_pause, 58, 146, T->text);
	if (longest < 3600) { /* times with an hour need the room */
		g_icon(&s_prev, 40, 146, T->accent);
		g_icon(&s_next, 76, 146, T->accent);
	}
}

void scene_playing(void)
{
	uint16_t *p;
	void (*row)(int, uint16_t *) = cover_part == A_VIZ ? VIZ_PART->row : viz_row;
	for (int y = g_y0 > VIZ_TOP ? g_y0 : VIZ_TOP; y < VIZ_END && (p = g_line(y)); y++)
		row(y, p);
	if (vol_on && !set.viz)
		loud_number();
	if (set.speed) /* in the corner: the rays and the wave don't get there */
		g_text(&f_body, 126 - g_width(&f_body, speed_name[set.speed]), 16, speed_name[set.speed], T->accent);
	if (g_hit(0, HDR_H)) {
		if (part && !ui_says)
			part_line();
		else
			order_line();
	}
	if (g_hit(TITLE_Y, LCD_H - TITLE_Y))
		big_title();
	if (g_hit(144, 16))
		time_line();
}

void np_step(void)
{
	struct run *r = &np_run[np_turn];
	int was = r->at;
	if (!(told & 4) && np_sec >= NP_WHICH && !ui_told()) { /* nothing else on this page says that there is a menu */
		told |= 4;
		if (have_vol())
			show_toast(SAID("\ue004 Menu  \ue005 View"));
		else
			title_line();
	}
	if (title_runs) { /* a line of the song: its place is found anew */
		ui_scroll = 0;
		draw(TITLE_Y, 20);
	}
	if (title_runs + ui_told() && was == UI_REST) /* that line moves, or a message hides the name */
		return;
	r->at = was < r->end ? was + 1 : 0;
	if (was > UI_REST)
		draw(np_turn ? 0 : TITLE_Y, np_turn ? HDR_H : 20);
	if (!r->at)
		np_turn ^= 1;
}

MORE void song_view(void)
{
	np_open = 1;
	draw_screen();
}

static MORE void np_show(void)
{
	np_open |= opening && screen != S_SONG; /* the menu of the one before stays, and is that of this one now */
	opening = 0;
	draw_screen();
}

/* Its first piece waits, and will be heard within a tenth of a second */
void np_start(void)
{
	np_paused = np_fill = 0;
	np_sec = -1; /* a long way to its sound is no part of the song */
	memset(np_bar, 0, sizeof(np_bar));
	memset(np_run, 0, sizeof(np_run));
	ui_scroll = 0;
	if (!live) /* else only the Power page was over it, and its lyrics go on */
		song_comes();
	live = 1; /* first: Home shows it */
	if (screen == S_SONG)
		fav_look();
	np_show();
	if (!vol) /* the reason why nothing is heard */
		show_volume();
}

void np_progress(uint32_t pos, uint32_t total)
{
	if (set.secs != player_secs) { /* where this second begins: so the clock does not wander off, however often it goes on there */
		set.secs = player_secs;
		set.pos = player_pos;
		place_note();
	}
	np_fill = player_total_secs ? (int)(player_secs * (LCD_W - 16) / player_total_secs) : total ? (int)((uint64_t)pos * (LCD_W - 16) / total) : 0;
	np_fill = np_fill > LCD_W - 16 ? LCD_W - 16 : np_fill;
	set_speed(set.speed, 0);
	if (part > 1 && player_secs >= clip.to)
		player_go(player_resume_secs);
	int sung = lyrics_tick(), y = 144, was = np_sec;
	if ((int)player_secs != np_sec || sung) {
		np_sec = (int)player_secs;
		if (sung) {
			ui_scroll = 0;
			y = TITLE_Y;
		}
		if (!live || np_paused) /* still looking for its sound: nothing of the song before is to stay; or wound: the arc has to follow */
			draw_screen();
		else if (!np_open)
			bar_step();
		else {
			draw(y, LCD_H - y);
			if ((was < NP_WHICH) != (np_sec < NP_WHICH))
				draw(0, HDR_H);
		}
	}
	ticks();
}

void np_levels(const uint8_t *lv, int n)
{
	static int row = VIZ_END;
	uint32_t t0 = cycles();
	int slices = 0;
	for (int i = 0; i < n && i < NBANDS; i++) {
		int h = lv[i];
		np_bar[i] = h > np_bar[i] - 20 ? h : np_bar[i] - 20;
	}
	/* Spare time per piece of sound decides how much is drawn; 5 ms always stay free. */
	if (app_full)
		budget = audio_idle; /* Liquid does its own reckoning: liquid_sound() */
	else if (audio_idle < 5 * CYCLES_PER_MS)
		budget = budget > 3 ? budget - 2 : 1;
	else if (audio_idle > 8 * CYCLES_PER_MS && budget < 16)
		budget++;
	audio_idle = 0;
	if (!np_open)
		return;
	do {
		if (row >= VIZ_END) {
			row = VIZ_TOP;
			viz_begin();
			tele.pictures++;
		}
		int h = VIZ_END - row > STRIP_H ? STRIP_H : VIZ_END - row;
		gfx_paint(scene, row, h);
		row += h;
	} while (++slices < 6 && cycles() - t0 < budget * CYCLES_PER_MS); /* one picture at most */
}

void np_pause(int paused)
{
	np_paused = paused;
	np_show();
	bt_resume = paused && guard_lost();
	if (paused) {
		if (lamp) /* saving may take a while */
			light_up();
		settings_save();
		if (np_open && !have_vol()) /* what M does has changed */
			show_toast(SAID("\ue004 Menu  \ue005 View"));
	}
	ask_where(np_open);
}

void np_key(int k) { volume_step(k == KEY_MENU || k == KEY_VOLUP ? 1 : -1); }

const int *app_sound(uint32_t *ms)
{
	*ms = live && !np_paused ? budget : 16;
	return sounding() ? np_bar : 0;
}

uint32_t app_time(void) { return live && !np_paused ? budget : 17; }

/* how loud the bass is; -1 = there is no sound. left: so many cycles() the player had nothing to do since the last piece of a song; -1 = none plays */
int liquid_sound(int *left)
{
	*left = live && !np_paused ? (int)budget : -1;
	budget = 5; /* for Now playing */
	return sounding() ? np_bar[1] + np_bar[2] + np_bar[3] + np_bar[4] : -1;
}
