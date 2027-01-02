/* Headphones and speakers over Bluetooth: the page for them, and what follows when they come and go. The driver is in bt.c. */
#include "shell.h"
#include "audio.h"

SHARED int dev, forgot, bt_auto_scan, bt_auto_sel, bt_failed, bt_resume, remote, remote_next;

/* These are only for Liquid, and in memory with it (link.ld). A button there is one for the song or the radio, like those of headphones */
void liquid_music(int k) { remote_next = k; }

/* reconnecting is not counted: it goes on in the background and lets the screen go dark */
int busy_bt(void) { return bt_state == BT_STARTING || bt_state == BT_SCANNING || (bt_state == BT_CONNECTING && !bt_retry); }

int bt_ready(void) { return bt_state >= BT_IDLE && bt_state <= BT_CONNECTED; }

/* Does the title line say that headphones are away? 2 = and that they are looked for. Those of the last time only matter once
 * somebody wants to hear something. */
int away_shown(void)
{
	if (!bt_away || (bt_away == BTA_LAST && screen != S_OUT))
		return 0;
	return bt_retry || bt_state == BT_CONNECTING || bt_state == BT_STARTING ? 2 : bt_away == BTA_LOST;
}

/* It says so until they are back or the user has decided */
const char *away_word(void)
{
	int busy = away_shown() - 1;
	const char *what = busy < 0 ? 0 : !busy ? "Signal lost" : np_open ? "Waiting" : "Connecting";
	FIT(&f_body, what ? what : "", (busy ? 83 : 101) - (np_open ? NP_COUNT + 2 : 6));
	return what;
}

const char *bt_word(void)
{
	return bt_state == BT_CONNECTED ? bt_name(bt_cur) : bt_retry || bt_state == BT_CONNECTING ? "Waiting"
		: bt_state == BT_ERROR ? "No answer" : "Bluetooth";
}

static const char *bt_switch(void) { return bt_state == BT_ERROR ? "Error" : bt_state == BT_STARTING ? "" : on_off(bt_state != BT_OFF); }
int bt_menu(void) { return screen == S_BT && sel && sel <= bt_ndev && !busy_bt(); } /* Next opens it */

static int known_row(void)
{
	for (int i = 0; i < bt_ndev; i++)
		if (bt_sum(bt_devs[i].addr) == bt_mark)
			return i + 1;
	return bt_ndev ? 1 : 0;
}

/* The devices can go at any moment, during anything that lets the sound go on */
HICODE void bt_list(void)
{
	if ((screen == S_DEV || (screen == S_ASK && ask == ASK_FORGET)) && dev >= bt_ndev)
		screen = S_BT;
	if ((screen == S_BT || screen == S_STYLE) && sel >= list_count()) /* the card's own style goes with it */
		sel = list_count() - 1;
	if (screen == S_BT && top > sel)
		top = sel;
}

/* Nothing waits for the headphones any more. If they are not looked for either, that is no news now; what sounds next will ask. */
void forget_away(void)
{
	bt_resume = 0;
	if (bt_away && !bt_retry && bt_state != BT_CONNECTING && screen != S_BT)
		bt_away = BTA_LAST;
}

/* The sound has just stopped. If that is because headphones are away, it waits for them without a word right after they were lost; but
 * for those of the last time, or when they are not looked for any more, somebody has to say where it is to go. `here`: it is on show. */
int ask_where(int here)
{
	if (!here || !bt_resume || !bt_away || (bt_away != BTA_LAST && (bt_retry || bt_state == BT_CONNECTING)))
		return 0;
	over_open(S_OUT);
	return 1;
}

/* ---------- What happens out there ---------- */

static void connected(int again)
{
	bt_failed = 0;
	if (bt_state != BT_CONNECTED) /* gone again already */
		return;
	apply_volume();
	if (screen == S_OUT)
		over_close();
	show_toast(SAID("Connected"));
	if (again && bt_resume && (np_paused || air_paused || APP_ALONE))
		remote_next = KEY_PLAY;
	bt_resume = 0;
}

static void parted(int why)
{
	remote_next = 0;
	vol = set.vol;
	apply_volume();
	if (why == BTE_LOST)
		light_up();
	if (why != BTE_MOVED && !forgot)
		show_toast(why == BTE_LOST ? SAID("Connection lost") : SAID("Disconnected"));
	forgot = 0;
}

/* They are not looked for any more */
static void given_up(void)
{
	if (!playing && !on_air && !(APP_ALONE && bt_resume)) { /* nothing is waiting for them */
		bt_away = BTA_LAST;
		return;
	}
	light_up();
	if ((np_open && np_paused) || (screen == S_RADIO && air_paused) || (app_shows() && app->alone && bt_resume))
		over_open(S_OUT);
}

static void bt_events(void)
{
	int e, next, news = 0;
	while ((e = bt_event()) != BTE_NONE) {
		switch (e) {
		case BTE_CONNECTED:
		case BTE_BACK:
			news = 1; /* perhaps others than before */
			connected(e == BTE_BACK);
			break;
		case BTE_LOST:
		case BTE_OFF:
		case BTE_MOVED: parted(e); break;
		case BTE_FAILED:
			bt_failed = bt_failed < 0 ? -bt_failed : known_row(); /* by hand, or by itself */
			show_toast(SAID("Couldn't connect"));
			break;
		case BTE_GIVEUP: given_up(); break;
		case BTE_VOLUME:
			if (bt_state == BT_CONNECTED && (vol = heard_volume()) <= limits[set.limit])
				show_volume();
			break;
		}
	}
	/* Whoever switches the player off now wants to hear with them the next time, too: then they are looked for at the start. Those that
	 * were sent away by hand are not. */
	next = bt_state == BT_CONNECTED || bt_away;
	if (news || set.bt_auto != next) {
		set.bt_auto = (uint8_t)next;
		settings_save();
	}
}

/* Headphones have said how loud they are: that is followed, instead of jumping to ours */
static void follow_volume(void)
{
	static int had;
	if (bt_abs == had)
		return;
	had = bt_abs;
	if (!had)
		return;
	audio_volume(0xbe);
	vol = heard_volume();
	if (!vol) { /* connected but mute would look broken; the original system does the same */
		vol = set.vol;
		apply_volume();
	}
	if (vol_on)
		show_volume();
}

/* A button of the headphones, or what stands for one: to whatever sounds, or to the last song */
static void remote_key(void)
{
	if (!remote_next || key_inject)
		return;
	if (ringing)
		key_inject = (uint32_t)remote_next;
	else if (playing || on_air || (app_shows() && app->alone))
		key_inject = (uint32_t)(remote = remote_next);
	else if (remote_next == KEY_PLAY && screen != S_ASK && play_name[0] && HAS(store_of(play_dir)) && !req)
		app_song(1);
	remote_next = 0;
}

/* The page looks for devices by itself: it has just been switched on, and none is known */
static void look_for_devices(void)
{
	if (bt_auto_scan != 1 || bt_state != BT_IDLE || bt_idle_ms() <= 600)
		return;
	bt_auto_scan = 0;
	if (!bt_ndev && screen == S_BT) {
		bt_auto_sel = 2;
		sel = 1; /* what is found first will be there */
		bt_scan();
	}
}

/* ..and chooses what there is */
static void choose_device(void)
{
	if (!bt_auto_sel || screen != S_BT)
		return;
	for (int i = 0; i < bt_ndev; i++)
		if (bt_auto_sel == 1 || !bt_devs[i].paired) {
			sel = bt_auto_sel == 1 ? known_row() : i + 1;
			if (sel >= top + ROWS)
				top = sel - ROWS + 1;
			bt_auto_sel = 0;
			bt_rev++;
			break;
		}
}

/* What has changed, and the dots that say that something is going on */
static void show_phones(void)
{
	static uint32_t seen, t;
	uint32_t now = clock_ms();
	int list = bt_rev != seen, waiting = away_shown() == 2 && !own_page(); /* a picture that is being made would begin again each time */
	if (!list && (now - t <= 300 || !(waiting || (busy_bt() && screen == S_BT && !np_open))))
		return;
	seen = bt_rev;
	t = now;
	if (moving())
		draw(0, HDR_H);
	else if (screen == S_BT || (list && (screen == S_HOME || screen == S_SETTINGS || screen == S_OUT || screen == S_DEV)))
		draw_screen();
	else if (list || waiting)
		draw(0, HDR_H);
}

void bt_tick(void)
{
	look_for_devices(); /* first: a search begins with bt_poll(), and a picture before that would say that nothing was found */
	guard_poll(); /* not only bt_poll(): once headphones are there the speaker is silent before anything is drawn */
	bt_events();
	int k = bt_key();
	follow_volume();
	bt_limit();
	if (k)
		remote_next = k;
	remote_key();
	choose_device();
	show_phones();
}

void open_bt(void)
{
	bt_auto_scan = bt_state != BT_CONNECTED;
	if (bt_state == BT_OFF || bt_state == BT_ERROR)
		bt_power(1);
	if (bt_failed > PARTED) /* long ago */
		bt_failed = 0;
	go(S_BT, bt_cur >= 0 ? 1 + bt_cur : known_row());
	bt_auto_sel = !sel;
}

static void bt_try(int i)
{
	bt_failed = -1 - i;
	bt_connect(i);
}

/* ---------- The page: the switch, a row for each device, and the search ---------- */

void phones_row(int i, struct item *it)
{
	int this_one = i - 1 == bt_cur;
	if (i == 0) {
		it->label = "Bluetooth";
		it->meta = bt_switch();
		it->busy = bt_state == BT_STARTING;
	} else if (i <= bt_ndev) {
		it->icon = this_one && bt_state == BT_CONNECTED ? &s_check : &s_bt;
		it->label = bt_name(i - 1);
		it->busy = this_one && bt_state == BT_CONNECTING;
	} else {
		it->icon = &s_find;
		it->busy = bt_state == BT_SCANNING;
		it->label = it->busy ? "Searching" : "Find devices";
	}
}

void phones_play(void)
{
	if (sel == 0) {
		bt_failed = 0;
		bt_auto_scan = bt_auto_sel = bt_state == BT_OFF || bt_state == BT_ERROR;
		bt_power(bt_auto_scan);
		draw_screen();
	} else if (sel > bt_ndev) {
		bt_failed = bt_auto_scan = 0;
		bt_scan();
		bt_auto_sel = 2;
	} else if (sel - 1 != bt_cur || bt_state != BT_CONNECTED) {
		bt_try(sel - 1);
	} else if (!show_now()) { /* on to what is to be heard there */
		home_sel = H_MUSIC;
		open_files(MUSIC);
	}
}

void phones_back(void)
{
	if (bt_away >= BTA_MOVED && !bt_retry && bt_state != BT_CONNECTING)
		bt_reconnect(); /* searched and chose nothing: back to the ones from before */
	go_home();
}

/* What is said below the list: of the chosen device, or of all of it */
int phones_say(void)
{
	const struct bt_dev *d = sel && sel <= bt_ndev ? &bt_devs[sel - 1] : 0;
	if (!bt_ready())
		return bt_state == BT_OFF ? SAY_BT_OFF : bt_state == BT_ERROR ? SAY_BT_ERROR : SAY_BT_WAIT;
	if (bt_state == BT_CONNECTING && !bt_retry)
		return SAY_NO;
	if (!d)
		return bt_ndev ? sel ? SAY_BT_MORE : SAY_NO : bt_state == BT_SCANNING || bt_auto_scan ? SAY_BT_SEARCH : SAY_BT_NOTHING;
	if (bt_state == BT_CONNECTED && sel - 1 == bt_cur)
		return SAY_BT_THERE;
	if (bt_retry && bt_name(sel - 1) == bt_awaited())
		return SAY_BT_LOST;
	return bt_failed == sel ? SAY_BT_FAILED + d->paired : SAY_BT_CHOSEN;
}

/* ---------- The menu of one device ---------- */

static int dev_is_on(void) { return dev == bt_cur && bt_state == BT_CONNECTED; }

void phone_row(int i, struct item *it)
{
	it->icon = i ? &s_bin : &s_bt;
	it->label = i ? "Remove it" : dev_is_on() ? "Disconnect" : "Connect";
}

void phone_play(void)
{
	if (sel) {
		ask_first(ASK_FORGET);
		return;
	}
	if (dev_is_on()) {
		bt_failed = PARTED + 1 + dev;
		bt_disconnect();
	} else {
		bt_try(dev);
	}
	go(S_BT, dev + 1 < list_count() ? dev + 1 : 0);
}

/* ---------- The question where to play, while they are away ---------- */

void out_row(int i, struct item *it)
{
	it->icon = i ? &s_vol : &s_bt;
	it->label = i ? "Use speaker" : bt_retry ? "Keep waiting" : "Reconnect";
}

void out_play(void)
{
	if (sel) {
		bt_stop();
		remote_next = KEY_PLAY;
	} else {
		if (!bt_retry)
			bt_reconnect();
		bt_away = BTA_LOST;
		bt_resume = 1;
	}
	over_close();
}
