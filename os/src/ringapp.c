/* What rings: an alarm (alarms.h), or the timer of the Clock. The shell opens it whatever the player is doing, and goes on with that afterwards. It also
 * tells of an alarm that nobody has heard.
 *
 * It must never be silent. A song is played by the player itself (player.c), and watched: if it can't be read, or takes too long to begin, First light
 * is there within a second, and it takes over from a song of which nothing is heard for two seconds, whatever the reason. See docs/dev/clock.md. */
#include <stddef.h>
#include <string.h>
#define LEAD 14 /* pieces of 48 ms: so long nothing is heard of a tune that is only there in case the song fails (tunes.h) */
#define NO_TIME /* figures.h */
#include "app.h"
#include "air.h"
#include "alarm.h"
#include "alarmplay.h"
#include "alarms.h"
#include "audio.h"
#include "bt.h"
#include "chime.h"
#include "figures.h"
#include "guard.h"
#include "keys.h"
#include "lcd.h"
#include "names.h"
#include "player.h"
#include "power.h"
#include "powermenu.h"
#include "radio.h"
#include "settings.h"
#include "solid.h"
#include "tunes.h"
#include "ui.h"

/* A storage that takes longer to open a file and to read its first piece is too slow: the player needs some times as long until something is heard */
#define SLOW_MS 250
enum { DAWN, RINGS_NOW, RESTS, OVER, TELLS }; /* the light rises before the sound; it rings; it comes again later; it is off; nobody has heard it */
static int state;
static uint32_t since;           /* then it began */
static uint32_t t_now, drawn_t;  /* clock_ms(), and when the last picture was made: all that moves in it goes by that one moment */
static int minute, peak, beat;   /* for the page: the time of the day, how loud it has been since the last picture, 0 to 16, and what of that the light follows */

/* what rings */
static int timer;                /* that of the Clock; `w` has only how it sounds then */
static struct wake *w;
static uint32_t due;             /* the moment of this one */
static int there;                /* the file of the alarms can be read, even if it does not know this one */
static char title[64];           /* the name of its song, or that of the tune */
static const char *why;          /* it is not the song that was chosen */
static struct track its;         /* that one */
static struct {
	uint32_t asked, heard;       /* then the player was asked for it, and then something was to be heard of it last */
	int on, begun, idle;         /* it is what sounds, or is to; something was to be heard; and so many times in a row the player had nothing to do */
} play;

/* the answer */
static int nobody;               /* was there */
static uint32_t hold_t;          /* since then Back or Play is held */
static int let_go;               /* so many times in a row no button was down. Below ALL_UP one is since before this rang: a pillow, and no answer */
#define ALL_UP 8

/* what was going on before, and what of it is to go on once this program is closed: that is heard, and the rest of `ringing` */
static struct {
	int loud, air, locked;       /* everybody could hear it; it was the radio; the buttons were locked */
	uint8_t wanted;              /* song_wanted: what is played here is not to be taken for one that somebody has chosen */
} was;
static int sounds, then;

/* ---------- the page ---------- */

enum { MID = 91, HALF = 25 }; /* the solid that turns, its light and the ring round it lie in this square */
static int runs;                 /* the name of its song is too long, and moves along */

static SMALL void line(int y, const struct font *f, const char *s, uint16_t c)
{
	FIT(f, s, LCD_W - 6);
	ui_center(y, f, s, c);
}

/* It fills up while a button is held */
static void ring_of(int part)
{
	for (int i = 0; i < part; i++) {
		int x = 1024 + right(21 * 16, i * 384), y = MID * 16 + down(21 * 16, i * 384);
		for (int n = 0; n < 4; n++) { /* a point between the pixels */
			uint16_t *p = g_line((y >> 4) + (n >> 1));
			int u = n & 1 ? x & 15 : 16 - (x & 15), v = n & 2 ? y & 15 : 16 - (y & 15);
			if (p)
				mix(&p[(x >> 4) + (n & 1)], T->text, u * v >> 4);
		}
	}
}

/* what stands below the time while it rings */
static void tells_what(void)
{
	ring_of((int)(drawn_t - hold_t) * 171 / HOLD_MS); /* none as long as no button is down: then hold_t is later */
	if (timer)
		line(114, &f_bold, "Time's up", T->text);
	else
		runs = ui_middle(114, &f_bold, title, T->text, 1);
	if (state == RINGS_NOW) /* before that a button only gives light */
		line(129, &f_body, why ? why : timer ? "Press any button" : "Any button: later", T->dim);
	if (!timer)
		line(143, &f_body, "Hold \ue001 Off", T->text);
}

/* and once somebody has answered */
static void tells_next(void)
{
	static const char greets[] = "Good night\0Good morning\0Good day\0Good evening";
	char s[TR_ROOM];
	int more = state == OVER && table.next < (moment() / DAY_MIN + 1) * DAY_MIN; /* there is another one today */
	line(115 - more, &f_bold, state == RESTS ? "Rings again" : word_at(greets, (minute + 60) / 360 & 3), T->text);
	line(more ? 129 : 132, &f_body, state == RESTS ? "Keep sleeping" : more ? "Next alarm" : "The alarm is off", T->dim);
	if (more) {
		clock_full(s, (int)(table.next % DAY_MIN));
		line(143, &f_body, s, T->text);
	}
}

/* part: of 256, so much of the picture has come out of the dark. In sixteenths (g_mix()) one would see each step, so these are the display's own shades, and
 * the pixels take turns with what lies between two of them */
static void dawns(uint32_t part)
{
	for (int y = g_y0; part < 256 && y < g_y1; y++) {
		uint16_t *p = g_line(y);
		for (int x = g_x0; x < g_x1; x++) {
			uint32_t turn = (uint32_t)g_turn(x, y) * 0x100010, ends = ((p[x] & 31u) | (p[x] & 0xf800u) << 5) * part + turn; /* blue, and red */
			p[x] = (uint16_t)(ends >> 24 << 11 | ((p[x] >> 5 & 63u) * part + (turn & 255)) >> 8 << 5 | (ends >> 8 & 31));
		}
	}
}

/* So many steps the light has risen: four a second, 28 seconds long */
static uint32_t dawn(void) { return state == DAWN && drawn_t - since < 28000 ? (drawn_t - since) / 250 : 112; }

static int shown(void)
{
	if (state == RESTS)
		return (int)(table.nap % DAY_MIN);
	if (state == TELLS)
		return (int)(table.missed % DAY_MIN);
	return minute < 0 ? 0 : minute;
}

static void scene(void)
{
	char s[TR_ROOM];
	int rings = state <= RINGS_NOW;
	g_grad(T->bg, T->bg2);
	ui_status(timer ? "Timer" : put_date(s, "W, S D", REG(CLOCK_DATE)), T->dim);
	solid(clock_days(REG(CLOCK_DATE)) % 7, 64 * 16, MID * 16, 13 * 16 + beat * 7, (int)(drawn_t * 9 >> 1), SOLID_LEANS - 1100 + sine((int)(drawn_t * 9 >> 2)) / 16, 0,
		rings ? 8 + beat / 2 : 4);
	const char *half = timer ? "" : clock_half(shown());
	if (timer)
		time_str(s, ticking.length);
	else
		clock_str(s, shown());
	int end = figures_in(s, *half ? 102 : 126, 44, 168, 0) >> 4;
	g_text(&f_body, end - 1, 49, half, T->dim);
	if (rings) {
		tells_what();
	} else if (state == TELLS) {
		line(115, &f_bold, "Missed", T->text);
		ui_button(0, KEY_Y, &k_play, "OK");
	} else {
		tells_next();
	}
	dawns(32 + dawn() * 2);
}

/* While that stays the same, only what moves is drawn */
static uint32_t stands(void)
{
	uint32_t n = (uint32_t)(shown() * 8 + state) * 128 + dawn() + (uint32_t)(uintptr_t)why;
	for (const char *s = title; *s; s++)
		n = n * 33 + (uint8_t)*s;
	return n;
}

/* ---------- what is heard ---------- */

static void light(int level) /* 0: as it is set, if this here has changed it */
{
	static int is;
	if (level != is)
		backlight_on((uint8_t)(level ? level : set.backlight));
	is = level;
}

static int out(void) { return store_of(its.dir) == CARD && !HAS(CARD); }

/* Something is wrong with the song, and with its file if that is `lost`. First light plays on, or begins, as loud as the song was to be */
static void tune_on(int lost, int slow)
{
	why = out() ? "Card removed" : slow && store_of(its.dir) == CARD ? "Slow card" : "Can't play file";
	play.on = 0;
	w->lost = (uint8_t)(lost && !out());
	if (playing)
		app_song(0);
}

/* What its song is; 0 = that is not known */
static int its_song(void)
{
	int known = track_read(w->song, &its);
	if (known)
		pretty_name(title, sizeof(title), its.name);
	return known;
}

/* "New daily": it is over, and the next time it is the next song of the folder, as they lie there. That is looked for now, when there is time. */
static void another(void)
{
	static DIR d;
	static struct track next;
	int found = 0, any = 0;
	if (!its_song() || f_opendir(&d, its.dir) != FR_OK)
		return;
	next = its;
	while (found < 2 && next_entry(&d, music_in(its.dir) | ONLY)) {
		if (found || !any++) /* the first one of all follows the last */
			strcpy(next.name, fno.fname);
		found += found || !strcmp(fno.fname, its.name);
	}
	f_closedir(&d);
	if (strcmp(next.name, its.name) && alarm_file(1, w->song, &next, sizeof(next)))
		w->lost = 0;
}

/* Its song, from the beginning. First light is on its way meanwhile, and begins by itself if this here takes too long: so the first piece of the song is
 * read before the player gets it, which needs a few times as long. */
static void song_on(void)
{
	static FIL f;
	static char path[520];
	static uint8_t some[4096];
	UINT n = 0;
	int again = play.begun;
	uint32_t t = clock_ms();
	play.begun = play.idle = 0;
	sing_after(FIRST_LIGHT, LEAD);
	audio_volume(for_ears(level(w->vol, t_now - since, RISE(w) * 1000u)));
	play.on = 1;
	if (!its_song()) {
		memset(&its, 0, sizeof(its));
		tune_on(1, 0);
		return;
	}
	path_join(path, its.dir, its.name);
	int there = !out() && f_open(&f, path, FA_READ) == FR_OK, good = there && f_read(&f, some, sizeof(some), &n) == FR_OK && n;
	t = clock_ms() - t;
	if (!good || t > SLOW_MS) {
		tune_on(there && !good, good); /* one that is not there says so in the list by itself, as long as it is not */
		return;
	}
	chime(1); /* nothing of it was to be heard yet */
	play_it(its.dir, its.name, again ? 0 : w->secs);
	play.asked = play.heard = clock_ms();
}

static void rings(void)
{
	state = RINGS_NOW;
	since = hold_t = t_now;
	guard_loud = guard_free = 1;
	play.begun = play.on = 0;
	if (!timer && w->song)
		song_on();
}

/* Is it to be heard? */
static void song_watch(int n)
{
	uint32_t none = t_now - play.heard;
	play.idle = playing ? 0 : play.idle + 1;
	if (n >= 0 && !play.begun)
		play.begun = 1, play.heard = t_now, w->lost = 0;
	if (n > 0)
		play.heard = t_now;
	if (play.idle > 3 && play.begun && t_now - play.asked > 1500) /* it is over */
		song_on();
	else if (play.idle > 3 || none > (!play.begun ? 600u : n < 0 ? 2000u : 6000u)) /* the player has given up; or it takes too long, or stands, or is silent */
		tune_on(play.idle > 3 || play.begun, play.idle <= 3 && !play.begun);
}

/* What rings now, or in a minute */
static void begin(void)
{
	static struct wake alone; /* as the timer sounds */
	int r = alarm_look();
	why = 0;
	nobody = beat = 0;
	drawn_t = t_now; /* the page may be drawn before the next tick() */
	keys_down(); /* it wants to be asked twice */
	let_go = keys_down() ? 0 : ALL_UP;
	minute = clock_now();
	timer = !(r & (RING_ALARM | RING_SOON));
	alone = usual;
	alone.rise = 0;
	w = &alone;
	there = table_now();
	if (!timer)
		w = what_rings();
	due = table.next;
	if (!table.mark || table.nap != due) /* 0, unless answer() has put it there; and what was put off may have been switched off meanwhile */
		table.naps = (uint8_t)(said(0) < said(1) ? said(0) : said(1));
	tr_put(title, tune_names[TUNE(w)], 0);
	if (timer || moment() >= due) {
		rings();
	} else {
		state = DAWN;
		since = hold_t = t_now;
		if (w->song)
			its_song();
	}
}

enum { LATER, OFF, NOBODY };

/* It has not even begun: this day is left out */
static void skip_this_day(void)
{
	for (struct wake *a = table.a; a < table.a + table.n; a++)
		if (next_of(a, due - 1) == due) {
			a->day = (uint16_t)(a->days ? due / DAY_MIN : 0);
			a->on = a->days != 0;
		}
}

/* What follows, in the file and in the clock's registers. rest: as in settle() */
static void keep_answer(int rest)
{
	uint32_t put = said(1); /* so often it was put off, where no file can say so; or at least so often */
	if (!table.mark && rest) { /* by the minute at which it has rung, and not by that of the button: then it is known when it rings the next day */
		for (rest = (int)(due - nearest(moment())); rest < 3; rest += usual.rest)
			put++;
		moved = there ? moved : 0; /* the registers can't say both, and a file will know when that is */
	} else if (!table.mark && w->days) {
		w->at = (uint16_t)((w->at + DAY_MIN - put * usual.rest) % DAY_MIN);
	}
	settle(w, (uint32_t)rest, nobody);
	uint32_t missed = table.missed;
	if (table.mark)
		table_save();
	else if (rest && !moved) /* no file says how often nobody was there: more of the seconds do. Or it would ring until the battery is empty */
		keep(CLOCK_ALARM, REG(CLOCK_ALARM) | (uint32_t)table.naps << 2 | (put < 3 ? put : 3) << 4);
	else if (!rest && table_read()) { /* the clock knew one that the file does not: now all the others count again */
		if (moved)
			renew(moved, looked());
		alarms_next();
	}
	table.missed = missed;
}

static void answer(int how)
{
	int rest = !timer && (how == LATER || (how == NOBODY && table.naps < NAPS_MOST)) ? w->rest : 0;
	nobody = how == NOBODY;
	if (playing)
		app_song(0);
	if (chime_n >= 0)
		chime_n = CHIME_END;
	if (timer) {
		ticking.state = (uint8_t)((ticking.state & ~TIMER_RUNS) | (nobody ? TIMER_RANG : 0));
	} else {
		if (state == DAWN)
			skip_this_day();
		else if (w->song && w->each && !rest)
			another();
		keep_answer(rest);
	}
	state = rest ? RESTS : OVER;
	since = t_now - (timer ? 3000 : 0);
}

/* What was going on before goes on, unless it would now be heard where it was not */
static void hand_back(void)
{
	sounds = (ringing & THEN_SOUND) && (was.loud ? !nobody : bt_state == BT_CONNECTED || guard_jack() == JACK_PHONES);
	was.air &= !air_paused; /* it had to end for the song, and opens anew */
	if (was.air && (sounds || (ringing & THEN_APP) == APP_RADIO + 1))
		ringing &= (uint8_t)~THEN_APP;
	int first = timer && nobody && !sounds ? APP_CLOCK + 1 /* it tells it */ : ringing & THEN_APP;
	if (first) /* and after that what was to follow then, as Files after what was opened there */
		app_next = (uint16_t)(first | app_next << 8);
	hand_t -= 3000; /* what was pressed was meant for the alarm: a film rests until somebody presses Play (open() in videos.c) */
	then = ringing;
	app_busy = APP_OVER;
}

/* Nothing sounds any more */
static void end(void)
{
	if (aside.there)
		swap();
	if (alarm_look() & RINGS) { /* something else is to ring */
		begin();
		return;
	}
	guard_loud = guard_free = 0; /* first, or the speaker comes on again while the player switches itself off */
	if ((ticking.state & BY_ALARM) && (nobody || state == RESTS))
		power_sleep(1);
	keys_lock = was.locked;
	if (nobody && state == OVER && !timer && !(ringing & THEN_RECORD)) {
		state = TELLS;
		ringing = 0;
		app_next = 0;
		app_draw(0, LCD_H);
	} else {
		hand_back();
	}
}

/* ---------- */

/* Its light and its sound, as long as it rings, and the end of that if nobody comes */
static void rings_on(void)
{
	uint32_t rise = RISE(w) * 1000u, t = t_now - since;
	int n = loud_now();
	peak = n > peak ? n : peak;
	light(10);
	if (play.on)
		song_watch(n);
	if (!play.on && !playing && chime_n < 0)
		sing(timer ? TIME_IS_UP : why ? FIRST_LIGHT : TUNE(w));
	audio_volume(for_ears(level(w->vol, t, rise)));
	if (t > (ringing & THEN_RECORD ? 30000 : LONGEST_MS + rise))
		answer(NOBODY);
}

static void tick(void)
{
	static uint32_t stood, took;
	static int ran;
	t_now = clock_ms();
	if (state == TELLS)
		return;
	app_awake();
	if (let_go < ALL_UP)
		let_go = keys_down() ? 0 : let_go + 1;
	if (let_go < ALL_UP || !held())
		hold_t = t_now;
	if (state == DAWN) {
		light(1 + (int)(t_now - since) * 9 / 60000);
		if (moment() >= due)
			rings();
	} else if (state == RINGS_NOW) {
		rings_on();
	} else if (!keys_down() && t_now - since > 3000 && !playing && chime_n < 0) { /* not under a finger: that press is for this page */
		end();
		return;
	}
	if (state <= RINGS_NOW && t_now - hold_t > HOLD_MS)
		answer(OFF);
	uint32_t gone = t_now - drawn_t;
	if (gone < 20 || gone < (playing ? 3 * took : 32)) /* with each piece of its song, but most of the time is left for that, however slow all this is */
		return;
	beat -= (int)gone >> 4; /* from the loudest to nothing in a quarter of a second */
	beat = beat > peak ? beat : peak;
	peak = 0;
	drawn_t = t_now;
	minute = clock_now();
	uint32_t n = stands();
	if (n != stood) {
		app_draw(0, LCD_H);
	} else {
		gfx_box(scene, 64 - HALF, MID - HALF, 2 * HALF, 2 * HALF);
		if (runs && ran != ui_scroll)
			gfx_box(scene, 0, 114 - 3, LCD_W, f_bold.height + 6); /* some letters stand out, above and below */
	}
	stood = n;
	ran = ui_scroll;
	took = clock_ms() - t_now;
}

static int key(int k)
{
	int pressed = k != KEY_PLAY || bt_state != BT_CONNECTED || bt_idle_ms() > 500; /* else that was nobody: headphones are back, and the radio, which
		* had stopped for them, is to go on (phones.c) */
	if (state == TELLS) {
		ticking.state &= (uint8_t)~ALARM_MISSED;
		table.missed = 0;
		table_save();
		ringing = RINGING; /* the shell goes to Home then */
		return 0;
	}
	if (state == RINGS_NOW && pressed && let_go == ALL_UP && t_now - since > EARLY_MS)
		answer(timer ? OFF : LATER);
	return 1;
}

static int open(void)
{
	uint8_t rung = ringing;
	paper = on_paper();
	t_now = clock_ms();
	if (!ringing) { /* one that nobody has heard, before the player was off */
		state = TELLS;
		if (!table_read()) /* the clock's registers know the time of it, too */
			table.missed = (uint32_t)minute_of(REG(CLOCK_ALARM)) + 1;
		return 1;
	}
	if (rung & THEN_SOUND) { /* the place in the song that has played. From here on nothing is saved until it is over: settings.c */
		ringing = 0;
		settings_save();
		ringing = rung;
	}
	was.loud = bt_state != BT_CONNECTED && guard_settle() != JACK_PHONES && was_heard;
	was.locked = keys_lock;
	was.air = air_paused;
	was.wanted = song_wanted;
	song_wanted = 0;
	keys_lock = 0;
	uint8_t bright = set.backlight;
	set.backlight = 1; /* the shell switches the light on with that */
	app_awake();
	set.backlight = bright;
	begin();
	return 1;
}

static void close(void)
{
	if (chime_n >= 0) /* its notes are here, and will be gone */
		chime_n = CHIME_END;
	light(0);
	guard_loud = guard_free = 0;
	ticking.state &= (uint8_t)~BY_ALARM;
	if (aside.there)
		swap();
	if (sounds && was.air)
		open_air = 1;
	else if (sounds)
		app_song(1);
	if (then & THEN_RECORD) /* the Recorder opens again: this begins the next one */
		key_inject = KEY_PLAY;
	song_wanted |= was.wanted;
	if (state != TELLS || !(ringing & THEN_APP)) /* else the next one is to ring, while this here still tells of the last: the shell opens it anew for that */
		ringing = 0;
	own_volume();
}

APP_HEAD app_ring = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };
