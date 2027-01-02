/* What follows when a card comes or goes, and when the built-in storage is put in order. */
#include "shell.h"
#include "audio.h"
#include "books.h"
#include "files.h"
#include "lists.h"
#include "load.h"
#include "nand.h"
#include "powermenu.h"
#include "recapp.h"
#include "sd.h"
#include "tapes.h"
#include "update.h"
#include "usbdev.h"

int card_bad;
static uint32_t card_id; /* the card this is about */
static uint8_t no_code;  /* what takes a storage into use could not be read from the player's own system: that says nothing about the card */
uint8_t card_news; /* a card has come while a program was open: app_end() looks for a new version there */

void speak(void)
{
	lang_load();
	covers_drop(); /* "2 songs" is beside them */
	covers_look(-1);
	pretty_name(np_name, sizeof(np_name), play_name);
}

/* What is remembered, once it is known. Only after settings_code() */
static void recall(void)
{
	uint32_t song = 0;
	int is = settings_load(&song);
	sim_strip("NOCKEEPSCOD");
	if (song && song_find(song, ~0u << (32 - SONG_BITS), 1500)) /* the player is starting meanwhile. This goes over that code */
		song_take();
	if (!is)
		return;
	speak();
	volume_as_set();
}

/* Is there room for a program? Not while one lies under Now playing, or while the tape records. */
static int room_for_one(void) { return !app && !app_under && !tape_on; }

/* Is there something to ask about a new version, or to say? updateapp.c knows it, and opens then. page: PAGE_LOOK takes 300 ms at most,
 * PAGE_LONG_LOOK a second. PAGE_GLANCE takes less than 10 ms with all, but only looks at the main folders. PAGE_MISREAD is for the start, when the boot loader has
 * given up a version: if all of it can be read the player restarts, and nothing else may have begun. app_unload() has to follow */
MORE void look_for_update(int page)
{
	/* a storage that comes back may have other alarms than the one that the clock knows */
	if (wake_t && !ringing && !(ticking.state & ALARM_CAME) && app_load(APP_ALARMS))
		app->close();
	if (nand_writable() && !open_app && app_load(APP_UPDATE)) {
		app_page = (uint8_t)page;
		open_app = app->open();
	}
}

int card_start(void)
{
	no_code = store_mount(CARD) == FR_NOT_ENOUGH_CORE;
	card_id = sd_id;
	if (no_code) /* card_tick() tries again */
		return 0;
	card_news = !room_for_one();
	if (!card_news) { /* was Files cut short on one of the storages? Then it puts that in order */
		store_state[CARD] += store_state[CARD] == CUT_SHORT; /* it is asked only once: HOPELESS, if it cannot be loaded */
		if (app_load(APP_FILEJOB)) {
			app_page = JOB_MEND;
			app->open();
		}
		look_for_update(wake_t ? PAGE_LOOK : PAGE_GLANCE); /* at the start somebody waits */
		app_unload();
	}
	if (settings_code()) {
		style_load();
		recall();
	} else { /* at the start the player is as new then, until it starts again: settings_save() leaves everything as it is */
		ui_custom_done();
	}
	return HAS(CARD);
}

/* Does this storage answer? The card may have been changed since it was last used. */
int there(int store)
{
	return store == OWN ? HAS(OWN) : (HAS(CARD) && card_back() == 1 && sd_id == card_id) || card_start();
}

static int shows_card(void) { return app && OF_FILES(app_now) && *file_name && store_of(file_dir) == CARD; } /* a program has one of its files open */

/* The folder on show may no longer be there, or there are more now. */
void card_changed(const struct said *what)
{
	if (shows_card()) { /* under the choice where to play, too */
		app_end(what);
		return;
	}
	if (screen == S_ASK) /* it may be about that card */
		ask_over(0);
	if (screen == S_MUSIC) /* card_start() had a program in memory instead of the list, which may not be readable any more */
		show_list(folder_anew(sel));
	else
		draw_screen();
	show_toast(what);
}

/* A card went in or out: noticed without being asked. One message after the other; but a question goes at once, it may be about that card. */
HICODE void card_tick(uint32_t now)
{
	static uint32_t t, rest;
	static uint8_t late; /* it was there when this look was put off */
	int uses = playing && store_of(play_dir) == CARD;
	int soon = now - hand_t < 500 ? 5000 : 1500; /* what a button has set in motion comes to its end first: it would stand still meanwhile, halfway */
	if (now - t < soon + rest || req || (toast[0] && screen != S_ASK) || screen == S_REC || (playing && (np_open || uses) && !np_paused))
		return;
	/* As long as this may take the next song cannot wait when one is over, and nothing is there to fill that time before its first piece is. In the
	 * first second of a song its page has been drawn, and the sound has little in reserve */
	if (playing && !np_paused && (!live || !player_secs || player_total_secs - player_secs < 3)) {
		late |= HAS(CARD);
		return;
	}
	t = now;
	player_fill(); /* a card that does not answer is asked for a while */
	int had = HAS(CARD), lost = late && !had, in = uses ? card_back() : card_now(), waits = store_state[CARD] == CUT_SHORT && room_for_one(); /* a program was in the way */
	late = 0;
	rest = had && !in ? 0 : (clock_ms() - now) * 8; /* a worn one may take over a second each time and never get ready: no button is seen meanwhile */
	if (in ? in == 1 && sd_id == card_id && (had || card_bad) && !waits : !had && !lost && !shows_card()) { /* else a program has noticed it first */
		card_bad &= in;
		if (screen == S_MUSIC && outdated())
			show_list(folder_top());
		return;
	}
	if (uses) {
		if (in == 2 && sd_id == card_id && !shows_card()) { /* a jolt since the last look: when its song goes on it finds its file again (player.c) */
			store_mount(CARD);
		} else { /* it stops first, and the next look says why */
			stop_req = 1;
			stores |= 1 << CARD;
		}
		return;
	}
	card_start();
	if (no_code && !had) /* as if it had just been put in, every time: it is not the card that fails */
		return;
	in = in && !no_code;
	card_bad = in && !HAS(CARD);
	card_changed(!in ? SAID("Card removed") : card_bad ? SAID("Can't read card") : SAID("Card ready"));
}

/* The built-in storage is put in order while nobody looks or listens: up to ten seconds each time, or until a button is pressed (nand.c). Then what
 * has waited for that is saved. If it had to close, a new start opens it again, if the battery is good enough: also when nobody looks, and nothing is
 * open, paused or under way, and no computer is there. Only if one is to copy something, that start comes before it gets the drives, and at once.
 * After four such starts, one after the other, it stays as it is until the player is switched off. */
SHARED uint8_t to_copy;
static SELDOM int store_mends(void)
{
	return nand_closed() > 0 && REC->fault[1] < NAND_STARTS && !battery_weak() && !recording() && !tape_on && !(ticking.state & NOT_SEEN);
}

SELDOM int store_first(void) { return to_copy = (uint8_t)store_mends(); }

SELDOM void store_tick(uint32_t now)
{
	static uint32_t t;
	static int more = 1;
	int mends = store_mends();
	if (to_copy && !app) { /* that program has just ended */
		to_copy = 0;
		if (mends)
			power_repair(0);
	}
	/* where the light never goes out nobody looks once a minute has gone by without a button; then only what has to be done */
	int seen = !dark && ((int32_t)(now - wake_t) < 60000 || !(mends || nand_due()) || (ticking.state & (TIMER_RUNS | WATCH_RUNS)));
	if (seen || sounding() || screen == S_REC || app_busy > 1 || busy_bt() || battery_now <= 3)
		return;
	/* the page of the battery is only there because of the cable. And a book whose place is nowhere else has said that this is kept until the
	 * player is switched off */
	if (mends && (room_for_one() || app_now == APP_CHARGE) && !playing && !on_air && !usb_host() && !books_kept.told)
		power_repair(dark);
	if (now - t < (more ? 3000u : 600000u))
		return;
	more = nand_tidy(0);
	if (!more)
		settings_save();
	t = clock_ms();
}
