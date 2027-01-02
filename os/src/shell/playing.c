/* The songs themselves, one after the other: what is asked for, what comes next, and what goes on beside a song. The player (player.c) decodes one
 * of them, and calls back in here. */
#include "shell.h"
#include "audio.h"
#include "clip.h"
#include "eq.h"
#include "lists.h"
#include "lyrics.h"
#include "nand.h"
#include "places.h"
#include "sd.h"

int playing, np_open, np_paused, cut_song;
SHARED int opening, live, req, stop_req, can_go, doomed;
SHARED uint8_t part;
SHARED uint32_t m_secs, m_pos, save_t;
struct clip clip;
SHARED const char speed_name[TEMPOS][6] = { "1x", "1.25x", "1.5x", "1.75x", "2x", "0.75x" };

int sounding(void) { return (live && !np_paused) || (on_air && !air_paused); }

static uint8_t put_off; /* there is something to be saved, but not now (save_later()) */
static uint8_t at_end; /* nothing of the song has to be read any more */
static uint32_t soon; /* save_t, if the place is to be saved in ten seconds: now that would be heard */
/* Now and then saving to the built-in storage takes up to ten seconds (nand.h): that waits until nobody looks or listens, see store_tick(). And of a
 * song of more than 100 KB a second there may be no more than the next tenth of a second in memory: FLAC has one channel after the other,
 * and between two of its blocks nothing can be made ready while a slow card writes. That would be heard, so the file waits for the end of the
 * song, when nothing of it has to be read any more. Nor may anything come between the work of Files: its note of what changes has no room for
 * that. Switching off writes it in any case. */
int save_later(void)
{
	uint32_t needs = live && !np_paused && !at_end ? player_needs() : 0;
	return put_off = app_busy || needs > 100000 || nand_due();
}

/* What still waits is saved while the end of the song is heard, not behind it: so the next one can join it. Favorites may take too long for that */
static void np_read(void)
{
	at_end = 1;
	if ((put_off || save_t == soon) && !fav_due) {
		settings_save();
		save_t = clock_ms() - 290000; /* the next one only follows (save_place()) */
	}
	at_end = 0;
}

/* What is wanted next */
XTRA char req_dir[256], req_name[256];
static uint32_t req_pos, req_secs;
EXTRA uint8_t play_one;
uint8_t song_wanted;
int wanted(int how)
{
	if (!song_wanted)
		return 0;
	song_wanted = (uint8_t)how;
	open_app = APP_ALARMS + 1;
	return 1;
}

void play_request(const char *d, const char *name, uint32_t pos, uint32_t secs)
{
	if (!*name || open_app || ask_tape()) /* the last song, and there is none; an alarm has come at this very moment; or not yet */
		return;
	strcpy(req_dir, d); /* first: closing the radio may need the memory where these are */
	strcpy(req_name, name);
	if (wanted(SONG_CHOSEN))
		return;
	air_close();
	cut_song = 0;
	if (d != play_dir && d != WORK->path) /* a song from elsewhere: no more of the playlist */
		*play_list = 0;
	if (d != play_dir) /* else the same one goes on */
		play_one = 0;
	req_pos = pos;
	req_secs = secs;
	req = 1;
	stop_req = playing;
	guard_user_play(); /* an explicit Play: may use the speaker when nothing is plugged in */
}

int play_from(const char *list, int n)
{
	if (ask_tape())
		return 1;
	if (!list_open(list) || !list_take(n))
		return 0;
	np_idx = n;
	strcpy(play_list, list);
	play_request(WORK->path, list_name(), 0, 0);
	return 1;
}

/* The song goes on at this speed. If that is too fast for the processor, at the fastest one it can do; but who goes up through them in
 * the song's options comes to the one after them. */
MORE void set_speed(int speed, int up)
{
	int s = speed;
	while (s - 1u < 4 && !player_can(s))
		s = up ? TEMPOS - 1 : s - 1;
	set.speed = (uint8_t)s;
	if (s != speed) {
		draw_status();
		show_toast(SAID("This song: no faster"));
	}
}

/* A part of the song over and over: its beginning is here, its end is here, or no longer */
void part_step(void)
{
	part = part > 1 ? 0 : part && m_secs >= player_resume_secs ? 2 : 1; /* before its beginning is another beginning */
	clip.to = m_secs + 1;
	clip.voice = 0;
	if (part == 1) {
		player_resume_secs = clip.secs = m_secs;
		player_resume_pos = clip.pos = m_pos;
	}
	over_close();
	if (part == 1)
		show_toast(SAID("At its end: \ue004, \ue002"));
}

/* What is around the song that plays, its number and its lyrics, is found out in pieces: no button waits for it. 1 = now it is known */
XTRA char song_path[520]; /* codec.h */
SHARED EXTRA uint8_t looking;
int look_around(uint32_t ms)
{
	int is = around_on(ms), news = is && looking;
	looking = !is;
	if (news && is > 1)
		lyrics_open(song_path);
	return news;
}

/* The song's menu may have other rows now: the one that was highlighted stays so, wherever it is, or the one before it. 1 = that is to be drawn */
MORE int song_row(void) { return screen == S_SONG ? setting(sel) : 0; }

int same_row(int was)
{
	if (was < SONG_CLIP) /* those above have always been there */
		return 0;
	sel = list_count() - 1;
	while (setting(sel) > was)
		sel--;
	top = 0;
	follow();
	slide(0);
	return 1;
}

/* The next song is there: what its menu has now, and what is around it. Mostly that is all. In a folder of thousands ticks() goes on with it */
void song_comes(void)
{
	int was = song_row();
	lyrics = 0;
	can_go = can_write(store_of(song_path));
	look_around(30);
	same_row(was);
}

void takes_long(void)
{
	if ((np_open || screen == S_HOME) && !dark) { /* the song of that name is over */
		lyrics = *player_title = *player_artist = 0;
		strcpy(np_name, "...");
		draw_screen();
	}
}

/* Something else needs the sound: it starts once the player has returned. */
void end_song(void)
{
	req = 0; /* a press on the headphones may have come at the same moment */
	cut_song = playing;
	stop_req = playing;
}

/* the last one, where it stopped; or the radio, if an alarm has interrupted that */
MORE void app_song(int on)
{
	if (on_air && (ringing & THEN_SOUND))
		air_pause(!on);
	else if (on)
		play_request(play_dir, play_name, set.pos, set.secs);
	else
		stop_req = playing;
}

/* The last song, from Home. A recording has its list below it, as before the player was off: that has its marks, and knows which one is next. */
void song_again(void)
{
	if (is_rec(play_dir)) {
		play_one = 1;
		app_begin(APP_RECORDER);
		play_one = app != 0; /* or it could not be read */
	}
	app_song(1);
}

/* The menu of the song that plays. What it changes counts from this moment on */
static void song_menu(void)
{
	told |= 4; /* the way there is known */
	m_secs = set.secs;
	m_pos = set.pos;
	over_open(S_SONG);
	fav_look();
	draw(SONG_Y + (SET_TONE + 1 - top) * 22, 20); /* its row */
}

/* A button on the page of the song. 0 = it is for the player, which pauses, winds, and goes on to the next one */
static int song_key(int k)
{
	if ((k == KEY_MENU || k == KEY_DOWN) && (have_vol() || np_paused)) { /* nobody needs it louder now, or not with these */
		if (k == KEY_MENU) {
			song_menu();
		} else if (!keys_again) { /* the other look */
			set.viz = !set.viz;
			draw_screen();
		}
		return 1;
	}
	if (k == KEY_PLAY && np_paused && bt_away && guard_jack() != JACK_PHONES) {
		over_open(S_OUT);
		return 1;
	}
	if (k != KEY_BACK)
		return 0;
	np_open = 0;
	ui_scroll = 0;
	if (screen == S_APP) /* "Next mark": in its list Next is for something else */
		ui_hush();
	if (screen == S_MUSIC && !browse) /* the books are where they were */
		land_song(); /* the player may have moved on since */
	draw_screen();
	return 1;
}

/* Every poll of the running player: its own screen lets the player have the keys, any other screen is worked by the normal interface while
 * the music goes on. 0 = the key is for the player, 1 = it is not, 2 = the song has to end */
static int np_wake(int k)
{
	int from_headset = remote && k == remote;
	if (k != KEY_NONE)
		remote = 0;
	if (stop_req)
		return 2;
	if (k == KEY_NONE)
		return 0;
	if (!from_headset && wake(k))
		return 1;
	/* The Recorder has the marks of its recordings, and knows which one is next */
	if ((np_open || from_headset) && (k == KEY_NEXT || k == KEY_PREV) && (app || app_under) && app_now == APP_RECORDER && !doomed
	 && app_again(app_now, 0) && app->key(k == KEY_NEXT ? KEY_FWD : KEY_RWD))
		return stop_req ? 2 : 1;
	if (from_headset) /* straight to the player, and a dark screen stays dark */
		return 0;
	if (k == KEY_POWER) { /* the player opens the menu: save first, as it may switch off */
		settings_save();
		return 0;
	}
	if (np_open)
		return song_key(k);
	if (k != KEY_VOLUP && k != KEY_VOLDN) /* whoever has moved on is not called back */
		opening = 0;
	ui_key(k);
	return stop_req ? 2 : 1;
}

static struct player_ui np_ui = { np_start, np_progress, np_pause, np_key, np_levels, ticks, np_wake, np_read };

/* ---------- One song after the other ---------- */

/* What is kept from one to the next */
struct course {
	int ended;     /* how the last one has: PLAYER_... */
	int known;     /* the number of the next one: its folder need not be read for that */
	int heard;     /* one could be played since somebody has chosen something */
	int bad;       /* so many after the last one of these could not */
	int gone;      /* the card is out: here it goes on when that is back */
};

/* What somebody wants to hear (play_request()) */
static void take_over(struct course *c)
{
	if (strcmp(play_dir, req_dir))
		set.speed = 0; /* it was meant for the other folder */
	strcpy(play_dir, req_dir);
	strcpy(play_name, req_name);
	player_resume_pos = req_pos;
	player_resume_secs = req_secs;
	set.pos = req_pos;
	set.secs = req_secs;
	req = stop_req = tone_off = 0; /* a song that is asked for sounds as it should */
	pick_afresh();
	c->known = play_one; /* its number is that in the list of the Recorder */
	opening = !app || (beside() && app_now != APP_LIQUID); /* or it plays beside a program */
}

/* A sudden power loss comes back to this song; not for quick skips */
static void save_place(struct course *c)
{
	if (!put_off && clock_ms() - save_t <= 10000)
		return;
	int now = c->ended != PLAYER_DONE || put_off || save_t == soon; /* put off once already: the last song was shorter than that */
	save_t = clock_ms();
	if (now)
		settings_save();
	else /* this one only follows */
		soon = save_t -= 290000;
}

/* Its path, its name, and what can be found out about it before it begins. The one before is still heard: so nothing is drawn, that would take too long */
static void get_ready(void)
{
	path_join(song_path, play_dir, play_name);
	pretty_name(np_name, sizeof(np_name), play_name);
	np_fill = 0;
	np_sec = favourite = -1;
	ask_no_more();
	doomed = 0;
	looking = 1;
}

static int play_it(void)
{
	uint32_t errors = sd_errors;
	int ended = player_play(song_path, &np_ui);
	if (ended == PLAYER_ERROR && !live && sd_errors != errors) /* the card failed before the song began */
		ended = player_play(song_path, &np_ui);
	live = np_paused = 0;
	return ended;
}

/* Somebody has said so in its menu, and now nobody reads it any more */
static void delete_it(void)
{
	doomed = f_unlink(song_path) == FR_OK;
	if (doomed && is_rec(play_dir)) { /* its marks */
		strcpy(strrchr(song_path, '.'), ".MRK");
		f_unlink(song_path);
	}
	store_rev++; /* the Library counts the songs of a folder.. */
	app_works |= 2; /* ..and looks again at once */
	if (doomed && screen == S_MUSIC)
		show_dir(folder_read());
	show_toast(doomed ? SAID("Deleted") : SAID("Can't delete it"));
}

/* It could not be played, or not to its end: says so. 1 = and moves on, but never for ever */
static int past_bad(struct course *c)
{
	if (!c->bad && !np_open)
		draw_screen(); /* the song before has no playing sign any more */
	ticks();
	int k = keys_poll(); /* any key ends a row of unreadable files */
	wake(k);
	if (looking)
		around_on(~0u);
	return ++c->bad <= np_total && (k == KEY_NONE || k == KEY_LOCKED);
}

/* The song is over, and nobody has chosen another one. 1 = play_dir and play_name say what comes now, 0 = nothing does */
static int goes_on(struct course *c)
{
	int ended = c->ended, failed = ended >= PLAYER_ERROR;
	uint32_t pos = set.pos, secs = set.secs;
	set.pos = set.secs = 0;
	if (ended == PLAYER_DONE || ended == PLAYER_PREV)
		place_note(); /* the next time from the beginning */
	if (ended == PLAYER_ERROR && store_of(play_dir) == CARD && !card_back()) {
		card_start();
		c->gone = 1;
	} else if (failed) {
		if (ended == PLAYER_UNREAD)
			show_toast("Can't open: try again");
		else
			show_toast(SAID("Can't play file"));
	}
	if (c->gone || (ended == PLAYER_UNREAD && !c->heard)) {
		set.pos = pos;
		set.secs = secs;
		return 0;
	}
	if (failed && !past_bad(c))
		return 0;
	if (!failed) {
		c->bad = 0;
		c->heard = 1;
	}
	int anew = ended == PLAYER_PREV && player_secs > 3; /* the first press restarts the song, the second goes back */
	if (anew || (ended == PLAYER_DONE && set.repeat == REPEAT_ONE))
		return 1;
	int mixed = set.shuffle, key = ended == PLAYER_NEXT || ended == PLAYER_PREV, how = (ended == PLAYER_PREV ? PICK_PREV : PICK_NEXT) + 2 * mixed;
	if ((play_one && (doomed || !key)) /* one that the Recorder has played: no other follows it */
		|| (!pick(how, set.repeat == REPEAT_ALL || soak || (key && (set.repeat || *play_list)))
		&& (set.repeat || !c->heard || !folder_on(how, song_path)) && !(key && pick(how, 1)))) { /* no other folder instead of one that cannot be played */
		if (doomed) /* it was the only one */
			*play_name = 0;
		return 0;
	}
	if (failed || ended == PLAYER_DONE) /* nobody has chosen the next one, it only follows */
		player_resume_pos = FROM_START;
	c->known = *play_list || !mixed; /* its number: without reading the folder again */
	return 1;
}

static void silence(int gone)
{
	player_rest();
	if (screen == S_OUT)
		over_close();
	playing = np_open = opening = live = np_paused = 0;
	pretty_name(np_name, sizeof(np_name), play_name);
	forget_away();
	guard_off();
	settings_save();
	ask_no_more();
	if (screen == S_SONG)
		over_close();
	else
		draw_screen();
	if (gone)
		card_changed(SAID("Card removed"));
}

/* From the song that is asked for until nothing follows any more. All else goes on meanwhile: ticks() */
void run_player(void)
{
	struct course c = { .ended = PLAYER_BACK };
	playing = 1;
	for (;;) {
		if (req)
			take_over(&c);
		save_place(&c);
		if (!c.known)
			pick(PICK_NONE, 0);
		get_ready();
		c.ended = play_it();
		c.known = part > 1 && c.ended == PLAYER_DONE && !(stop_req | doomed);
		if (c.known) /* until the song's end, over and over */
			continue;
		int was = song_row();
		part = 0;
		same_row(was);
		player_resume_pos = player_resume_secs = m_pos = m_secs = 0;
		if (fav_due | doomed) /* that may take longer than what still waits */
			player_rest();
		fav_save();
		if (doomed)
			delete_it();
		if (stop_req) {
			stop_req = 0;
			if (!req)
				break;
		} else if (!goes_on(&c)) {
			break;
		}
	}
	silence(c.gone);
}
