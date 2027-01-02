/* The radio, which plays on beside everything else: its page is a program (radioapp.c), and this is what goes on without it. */
#include "shell.h"
#include "audio.h"
#include "tapes.h"

int on_air, air_paused, open_air;

const char *khz_str(char *b, uint32_t khz)
{
	num_str(b, khz / 1000);
	size_t n = strlen(b);
	b[n] = '.';
	b[n + 1] = (char)('0' + khz / 100 % 10);
	strcpy(b + n + 2, " MHz");
	return b;
}

AT_RADIO static void air_ends(void)
{
	radio_stop();
	guard_off();
	on_air = air_paused = bt_resume = 0;
	settings_save();
	tape_told();
}

void air_close(void)
{
	if (on_air)
		air_ends();
}

void air_pause(int paused)
{
	if (paused) {
		radio_stop();
		guard_quiet();
	} else {
		if (bt_away && guard_jack() != JACK_PHONES) {
			over_open(S_OUT);
			return;
		}
		guard_user_play();
		radio_start();
	}
	air_paused = paused;
	bt_resume = paused && guard_lost();
	if (!ask_where(screen == S_RADIO))
		draw_screen();
}

/* its screen; and the radio, if it is off */
void air_open(void)
{
	if (!on_air) {
		radio_khz = set.radio ? (regions[set.region].low + set.radio - 1u) * FM_STEP : 0;
		memset(np_bar, 0, sizeof(np_bar));
	}
	app_begin(APP_RADIO);
	if (on_air || !app)
		return;
	on_air = 1;
	guard_user_play();
	radio_start();
	if (!vol)
		show_volume();
}

void air_view(int own)
{
	screen = own ? S_RADIO : S_APP;
	ui_scroll = 0;
	draw_screen();
}

int air_key(int k)
{
	if (k != KEY_PLAY && k != KEY_NEXT && k != KEY_PREV)
		return 0;
	if (k == KEY_PLAY || air_paused)
		air_pause(!air_paused);
	if (k != KEY_PLAY && !air_paused) /* now it is known where the sound is to go */
		radio_search(k == KEY_NEXT ? 1 : -1);
	return 1;
}

/* Every millisecond or so while it is in use. */
AT_RADIO void air_tick(void)
{
	static uint32_t seen, khz, since, piece_t;
	static int jack, piece;
	uint8_t lv[NBANDS];
	int n = 0;
	uint32_t now = clock_ms();
	player_fill(); /* a recording waits for that */
	guard_poll();
	guard_take_event(); /* put in: it goes on in them */
	if (jack != guard_jack()) {
		jack = guard_jack();
		seen--;
		if (jack == JACK_PHONES && radio_nothing) /* now there may be something */
			radio_search(1);
	}
	if (!air_paused) {
		if (guard_must_pause()) {
			air_pause(1);
			return;
		}
		radio_poll();
		if (khz != radio_khz) {
			khz = radio_khz;
			since = now;
		} else if (radio_state == RADIO_ON && now - since > 3000 && radio_keep()) {
			settings_save();
		}
	}
	if (dark)
		return;
	if (!air_paused) {
		const int16_t *s = radio_piece(&n, &piece);
		if ((s || now - piece_t > 40) && player_levels(lv, s, n)) { /* the picture goes on in silence */
			piece_t = now;
			audio_idle = 10 * CYCLES_PER_MS;
			np_levels(lv, NBANDS);
		}
	}
	if (seen != radio_rev) {
		seen = radio_rev;
		now_bar = -2; /* all of the tile */
	}
	bar_step();
}
