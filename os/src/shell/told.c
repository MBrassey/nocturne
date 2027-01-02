/* What is told for a moment stands in the title line: a message, the volume, or the place in a song while somebody scrolls through it. */
#include "shell.h"
#include "load.h"
#include "recapp.h"
#include "tapes.h"
#include "viz.h"

char toast[TR_ROOM];
static uint32_t toast_t, vol_t;
SHARED uint32_t jump_t;
int vol_on;
SHARED int jump_on;
static const char *jump_text; /* in a program it is this that is shown then */
SHARED uint8_t told;

static int in_picture(void) { return np_open && !set.viz; } /* the volume is shown there, and not in the title line: viz.c */
int ui_told(void) { return (vol_on && !in_picture()) || toast[0] || jump_on; }
void ui_hush(void) { vol_on = jump_on = toast[0] = 0; }

/* What is told for a moment stands in the title line, which ui_status() has left free. A page without a title, of a book or a photo,
 * makes room for it here. */
void overlay(void)
{
	char b[24];
	if (!ui_told())
		return;
	for (int y = 0; !ui_free && y < HDR_H; y++) { /* a veil that ends softly: there may be a cover below */
		g_alpha = y < 15 ? 15 : (HDR_H - y) * 3;
		g_rect(0, y, LCD_W, 1, T->bg);
	}
	g_alpha = 16;
	ui_free = 0;
	if (vol_on) {
		num_str(b, (uint32_t)vol);
		g_icon(&s_vol, 6, 3, T->accent);
		int end = 76 * limits[set.limit] / VOLMAX;
		g_rrect(24, 6, end, 6, 3, T->line);
		g_rrect(24, 6, 76 * vol / VOLMAX, 6, 3, T->accent);
		if (set.limit) /* it goes no further */
			g_rrect(26 + end, 4, 2, 10, 1, vol + coarse < limits[set.limit] ? T->dim : T->accent);
		g_text(&f_body, 122 - g_width(&f_body, b), 2, b, T->text);
	} else if (toast[0]) {
		ui_message(toast);
	} else {
		num_str(b, (uint32_t)(win_at + sel + 1));
		strcpy(b + strlen(b), " / ");
		num_str(b + strlen(b), (uint32_t)win_all);
		ui_message(app ? jump_text : b);
	}
}
void recapp_message(void) { overlay(); }
void shelf_message(void) { overlay(); }
void liquid_message(void) { overlay(); }

void title_line(void) /* and the rows of the picture that show the volume; below them it changes with the next one, but for a pause */
{
	if (screen == S_REC)
		recapp_title();
	else
		draw(0, !in_picture() ? HDR_H : np_paused ? VIZ_END : LOUD_END);
}

void show_toast(const void *what)
{
	const char *s = what;
#ifndef SIM /* there they are texts like all others */
	char b[32]; /* tools/test_parts.py knows how long they are */
	if ((uint32_t)what < 1024) {
		if (!load_wall || !image_read((load_wall + WALL_SECTORS) * 512 + (uint32_t)what, b, sizeof(b)))
			return;
		b[sizeof(b) - 1] = 0;
		s = tr_copy(b);
	}
#endif
	FIT(&f_body, s, LCD_W - 8);
	strncpy(toast, tr(s), sizeof(toast) - 1); /* that of a program goes with it, the message stays */
	toast_t = clock_ms();
	vol_on = 0;
	title_line();
}

void app_say(const char *text)
{
	show_toast(text);
	if (screen == S_SONG) /* a favorite could not be saved, perhaps long after its Yes */
		draw(SONG_Y, LCD_H - SONG_Y);
}

void message_tick(uint32_t now)
{
	if ((vol_on && now - vol_t > (in_picture() ? 1000 : 1500)) || (toast[0] && now - toast_t > 2000)) {
		vol_on = 0;
		toast[0] = 0;
		title_line();
	}
}

/* ..so does the letter, or the number, that is shown while somebody scrolls fast */
void jump_tick(uint32_t now)
{
	if (jump_on && now - jump_t > 700) {
		jump_on = 0;
		title_line();
	}
}

/* Nobody guesses that M leads up and VOL down; but whoever has gone down on Home knows it */
void ways_tick(void)
{
#ifdef SIM
	int sim_ways(void); /* its other tests read the titles that this hides */
#else
#define sim_ways() 1
#endif
	if (!(ui_ways & ~told) || ui_told())
		return;
	told |= ui_ways;
	if (sim_ways())
		show_toast(SAID("\ue004\u25b4  \ue005\u25be"));
}

/* how a recording of the radio ended */
void tape_told(void)
{
	if (tape_news[0] && !dark) {
		show_toast(tr_copy(tape_news));
		tape_news[0] = 0;
	}
}

void show_volume(void)
{
	toast[0] = 0;
	vol_on = vol + 1;
	vol_t = clock_ms();
	title_line();
}

int app_volume(void) { return vol_on - 1; }

void app_jump(const char *text)
{
	jump_text = text;
	jump_on = 1;
	jump_t = clock_ms();
	title_line();
}

/* something that is told once after switching on: 1 = now, 0 = later, -1 = that has been done */
int liquid_tells(int bit)
{
	if (told & bit || ui_told())
		return told & bit ? -1 : 0;
	told |= (uint8_t)bit;
	return 1;
}

/* The buttons have to wait, as somebody goes through thousands of files: then a light runs to and fro along the upper edge, where no page has
 * anything. It has memory of its own, as what is at work may use that for drawing. */
SHARED EXTRA uint8_t waited;
void wait_sign(void)
{
	enum { LATE = 300, WAY = LCD_W - 1, HIGH = 3 };
	static uint32_t drawn;
	uint32_t now = clock_ms(), late = now - polled_t;
	if (late < LATE || now - drawn < 30 || !polled_t || dark || app_full)
		return;
	uint16_t light[HIGH * LCD_W] __attribute__((aligned(4)));
	int at = (int)((late - LATE) / 5 % (2 * WAY));
	for (int x = 0; x < LCD_W; x++) {
		int far = x - (at > WAY ? 2 * WAY - at : at), k = 20 - (far < 0 ? -far : far) / 2;
		uint16_t c = g_mix(T->bg, T->accent, k < 0 ? 0 : k > 16 ? 16 : k);
		light[LCD_W + x] = c;
		light[x] = light[2 * LCD_W + x] = g_mix(T->bg, c, 9);
	}
	lcd_blit(0, 0, LCD_W, HIGH, light);
	waited = 1;
	drawn = now;
}
