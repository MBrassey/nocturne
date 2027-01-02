/* The rows of Settings, and those of the menu of a song: their values, and the picture that belongs to one. */
#include "shell.h"
#include "eq.h"
#include "files.h"
#include "fs.h"
#include "lists.h"
#include "load.h"
#include "lyrics.h"
#include "nand.h"
#include "orbit.h"
#include "powermenu.h"
#define FREE_AT AT_FIGURE
#include "storesay.h"

SHARED const uint8_t group_of[NSETTINGS] = {
	[SET_SHUFFLE] = G_SOUND, [SET_REPEAT] = G_SOUND, [SET_TONE] = G_SOUND, [SET_LIMIT] = G_SOUND,
	[SET_GUARD] = G_SOUND, [SET_SOUNDS] = G_SOUND,
	[SET_STYLE] = G_SCREEN, [SET_LIGHT] = G_SCREEN, [SET_OFF] = G_SCREEN, [SET_CHARGE] = G_SCREEN,
	[SET_SLEEP] = G_POWER, [SET_IDLE] = G_POWER, [SET_BATTERY] = G_POWER,
	[SET_OWN] = G_STORAGE, [SET_CARD] = G_STORAGE, [SET_COPY] = G_STORAGE,
	[SET_LANGUAGE] = G_SYSTEM, [SET_ABOUT] = G_SYSTEM, [SET_RESET] = G_SYSTEM, [SET_LEAVE] = G_SYSTEM,
	[SET_STAY] = G_LEAVE, [SET_ORIGINAL] = G_LEAVE, [SET_USB] = G_LEAVE };
SHARED const struct tile group_tile[G_LEAVE] = { { &i_sound, "Sound" }, { &i_screen, "Screen" }, { &i_battery, "Power" },
	{ &i_card, "Storage" }, { &i_tools, "System" }, { 0, "Other systems" } };
SHARED const char *const repeat_name[NREPEAT] = { "Off", "All", "One" };
SHARED const struct icon *const repeat_icon[NREPEAT] = { &s_once, &s_repeat, &s_repeat1 };
SHARED const char *const off_name[NSCROFF] = { "No", "15 s", "30 s", "60 s" };
SHARED const uint8_t off_secs[NSCROFF] = { 0, 15, 30, 60 };
SHARED const char *const idle_name[NIDLE] = { "30 min", "60 min", "No", "10 min" };
SHARED const uint8_t idle_mins[NIDLE] = { 30, 60, 0, 10 };
SHARED int group, unsaved, turn;
SHARED uint16_t spun;

/* which setting is in row i of the list on show. The song's menu begins with the first ones; then comes what is only there, and two of
 * those rows not always. Nor is the last one, but then there is no row i for it (list_count()). */
MORE int setting(int i)
{
	int s = i;
	if (screen == S_SETTINGS)
		for (s = 0; group_of[s] != group || i--; s++)
			;
	else if (i > SET_TONE) {
		s += SONG_FAVOURITE - (SET_TONE + 1);
		if (s >= SONG_CLIP && part < 2)
			s++;
		if (s >= SONG_LYRICS && !lyrics)
			s++;
	}
	return s;
}

MORE int group_size(void)
{
	int n = 0;
	for (int s = 0; s < NSETTINGS; s++)
		n += group_of[s] == group;
	return n;
}

/* The sign and the name of each */
static const struct tile rows[NROWS] = {
	[SET_SHUFFLE] = { &s_order, "Shuffle" }, [SET_REPEAT] = { &s_once, "Repeat" }, [SET_SLEEP] = { &s_sleep, "Sleep" },
	[SET_TONE] = { &s_tone, "Equalizer" }, [SET_LIMIT] = { &s_limit, "Vol. limit" },
	[SET_LIGHT] = { &s_sun, "Brightness" }, [SET_OFF] = { &s_screen, "Screen off" }, [SET_IDLE] = { &s_power, "Auto off" },
	[SET_CHARGE] = { &s_bolt, "Charging" }, [SET_STYLE] = { &s_theme, "Style" }, [SET_BATTERY] = { &s_bolt, "Battery" },
	[SET_GUARD] = { &s_pause, "Auto pause" }, [SET_SOUNDS] = { &s_vol, "Chimes" },
	[SET_OWN] = { &s_player, "Built-in" }, [SET_CARD] = { &s_card, "SD card" }, [SET_COPY] = { &s_folder, "Copy files" },
	[SET_LANGUAGE] = { &s_globe, "Language" }, [SET_ABOUT] = { &s_info, "This player" },
	[SET_RESET] = { &s_undo, "Reset settings" }, [SET_LEAVE] = { &s_power, "Other systems" },
	[SET_STAY] = { &s_back, "Stay here" }, [SET_ORIGINAL] = { &s_player, "Original system" }, [SET_USB] = { &s_usb, "USB recovery" },
	[SONG_SPEED] = { &s_speed, "Speed" }, [SONG_PART] = { &s_part, "Repeat part" }, [SONG_CLIP] = { &s_card, "Save this part" },
	[SONG_FOLDER] = { &s_folder, "Show in folder" }, [SONG_ALARM] = { &s_bell, "Use as alarm" },
	[SONG_LYRICS] = { &s_lyrics, "Lyrics" }, [SONG_DELETE] = { &s_bin, "Delete song" }, [SONG_FAVOURITE] = { &s_heart0, "Favorite" } };

/* What stands in the row of this setting; buf takes what is put together */
static void choice(int what, struct item *it, char *buf)
{
	it->icon = what == SET_SHUFFLE && set.shuffle ? &s_shuffle : what == SET_REPEAT ? repeat_icon[set.repeat] : rows[what].icon;
	it->label = rows[what].name;
	it->meta = buf;
	buf[0] = 0;
	switch (what) {
	case SET_SHUFFLE: it->meta = on_off(set.shuffle); break;
	case SET_REPEAT: it->meta = repeat_name[set.repeat]; break;
	case SET_SLEEP: it->meta = sleep_word(buf); break;
	case SET_TONE:
		it->meta = tone_name[set.tone];
		if (g_width(&f_body, it->meta) + g_width(&f_body, it->label) > 88) /* there is no room for both */
			it->label = "EQ";
		break;
	case SET_LIMIT:
		if (set.limit)
			num_str(buf, limits[set.limit]);
		else
			it->meta = on_off(0);
		break;
	case SET_LIGHT: num_str(buf, set.backlight); break;
	case SET_OFF: it->meta = off_name[set.screen_off]; break;
	case SET_CHARGE: it->meta = set.charge_dark ? "Dark" : "Liquid"; break;
	case SET_IDLE: it->meta = idle_name[set.idle_off]; break;
	case SET_STYLE: it->meta = T->name; break;
	case SET_GUARD: it->meta = on_off(jack_guard); break;
	case SET_SOUNDS: it->meta = on_off(!set.chime_off); break;
	case SET_BATTERY:
		if (battery_now >= 10) {
			it->meta = "Full";
			break;
		}
		if (battery_now & 1)
			it->label = "Charging";
		num_str(buf, (uint32_t)(battery_now >> 1) * 20);
		strcpy(buf + strlen(buf), "%");
		break;
	case SET_OWN:
	case SET_CARD:
		store_word(what == SET_OWN ? OWN : CARD, buf);
		break;
	case SET_LANGUAGE: it->meta = "A\xce\xa9\xd0\xaf"; break; /* for those who cannot read the word: letters of three scripts */
	case SONG_SPEED: it->meta = speed_name[set.speed]; break;
	case SONG_PART:
		if (part)
			it->label = part > 1 ? "Stop repeating" : "Repeat to here";
		break;
	case SONG_LYRICS: it->meta = on_off(!lyrics_off); break;
	case SONG_DELETE:
		if (is_rec(play_dir))
			it->label = song_sign(play_dir) == &i_mic ? "Delete memo" : "Delete it";
		break;
	case SONG_FAVOURITE:
		it->meta = favourite ? "" : "No";
		if (favourite > 0) {
			it->meta = "Yes";
			it->icon = &s_heart;
		}
		break;
	}
}

void choice_row(int i, struct item *it, char *buf)
{
	if (!menu_on()) {
		choice(setting(i), it, buf);
		return;
	}
	it->icon = group_tile[i].icon;
	it->label = group_tile[i].name;
}

/* Style: the themes, each with a drop of its color */
void style_row(int i, struct item *it)
{
	it->icon = i == theme_idx ? &s_check : 0;
	it->swatch = ui_theme(i);
	it->label = it->swatch->name;
}

/* A ring as in Files: `part` of 1024 of it is in light, clockwise from the top. Where that ends is found along a square on its corner instead of a circle:
 * right to a hundredth */
AT_FIGURE static void ring(int cy, int part)
{
	for (int y = -15; y < 16; y++) {
		uint16_t *p = g_line(cy + y);
		uint16_t full = part > 972 ? T->rec : g_mix(T->accent, T->glow, (y + 15) / 2);
		for (int x = -15; p && x < 16; x++) {
			int k = 40 - __builtin_abs((int)(16 * g_root((float)(x * x + y * y))) - 208);
			if (k <= 0)
				continue;
			int turn = 256 * y / (__builtin_abs(x) + __builtin_abs(y)), on = part - (x < 0 ? 768 - turn : 256 + turn);
			uint16_t *to = &p[LCD_W / 2 + x], c = g_mix(T->bg2, T->accent, 4);
			c = g_mix(c, full, on < 0 ? 0 : on > 16 ? 16 : on);
			*to = g_mix(*to, c, k > 16 ? 16 : k);
		}
	}
}

/* Between a short list of settings and the sentence, its middle at y: the sign of the chosen row, or what says more */
AT_FIGURE void setting_picture(int y, int size)
{
	int what = setting(sel), store = what == SET_OWN ? OWN : CARD, room, n = ui_nthemes();
	uint16_t c = T->accent;
	char name[NAME];
	struct item it;
	if (what == SET_OWN && or_closed(0)) /* up to four lines are in its place: setting_says() */
		return;
	list_item(sel, &it, name);
	if (what >= SET_LANGUAGE && what <= SET_STAY && what != SET_RESET) {
		int more = what == SET_STAY; /* where the others have their sentence */
		row_art(what == SET_LANGUAGE ? ART_GLOBE : what == SET_LEAVE ? ART_OTHERS : ART_PLAYER, y + 12 * more, size + 42 * more, spun);
		return;
	}
	for (int i = 0; what == SET_STYLE && i < n; i++) { /* all colors there are, and the one that is chosen */
		int r = i == theme_idx ? 7 : 3, x = LCD_W / 2 - r + (2 * i - n + 1) * 6;
		g_lit(x, y - r, 2 * r, 2 * r, r, ui_theme(i)->accent, r > 3 ? 2 : 0);
		size = 0;
	}
	if (what == SET_LIGHT) { /* a sun as bright as that */
		size = size * (6 + set.backlight) / 14;
		c = g_mix(T->bg2, c, 6 + set.backlight);
	} else if ((what == SET_OWN || what == SET_CARD) && HAS(store) && (room = f_free_mb(store)) >= 0) { /* how full it is */
		ring(y, 1024 - (int)((uint32_t)room * 1024u / (disk_mb(store) + 1)));
		size = 12;
	}
	if (size)
		g_large(it.icon, (LCD_W - size) / 2, y - size / 2, size, c);
}

/* A new version waits: the tile, or the row, that leads to it has a point of light */
AT_FIGURE void point_there(void)
{
	struct box b = entry(group ? SET_ABOUT - SET_LANGUAGE : G_SYSTEM - 1);
	if (!group || group == G_SYSTEM)
		new_there(group ? b.x + b.w - 11 : b.x + b.w / 2 - 14, b.y + 10); /* left of the sign: on the right the ring has its own */
}

/* Instead of the sentence about a storage, once that is known: how much is free there, in the words of Files, written to b; or why nothing can be
 * saved in the player itself: that is drawn at once */
AT_FIGURE const char *setting_says(int what, const char *sentence, char *b)
{
	if (what == SET_ABOUT && new_there(0, 0))
		return say_new();
	if (what == SET_SLEEP && !sleep_i) /* what it does then says nothing while it is off */
		return "";
	int store = what == SET_OWN ? OWN : CARD, room = (what == SET_OWN || what == SET_CARD) && HAS(store) ? f_free_mb(store) : -1;
	if (what == SET_OWN && or_closed(0)) { /* this needs more lines than ui_below() has */
		sentence = say_closed();
		FIT_LINES(sentence, 4);
		ui_lines(LCD_H - 2 - 16 * ui_lines(0, sentence, -1), sentence, T->dim);
		return "";
	}
	return store_free(store, room, b) ? b : sentence;
}

/* These are a part of the system that is read when it is needed (AT_FIGURE in hw.h), and there until a file is read: 1 = it is there. If it cannot
 * be read there is no picture */
MORE int figures(void)
{
	enum { MISSES = 1, THERE };
	int is = disk_holds(0);
	if (!is)
		is = disk_holds(load("NOCFIGURCOD", disk_lend(), DISK_LENT) ? THERE : MISSES);
	return is == THERE;
}

__attribute__((noinline)) uint8_t next_value(int v, int n) { return (uint8_t)((v + (turn < 0 ? n - 1 : 1)) % n); }

void light_step(void)
{
	if (!turn || set.backlight != (turn < 0 ? 2 : 10)) /* only Play goes round: nobody wants it dark all at once */
		set.backlight = (uint8_t)(2 + next_value(set.backlight - 2, 9));
	backlight_on(set.backlight);
}

/* Everything as on a new player, at once. Only the song and its place stay. */
MORE void start_afresh(void)
{
	settings_reset();
	speak();
	sleep_i = 0;
	pick_afresh();
	backlight_on(set.backlight);
	volume_as_set();
	unsaved = 1;
}

/* ---------- What Play does there ---------- */

/* Next and Prev change the value of these rows at once. The tone has a page for that */
int has_value(int what)
{
	enum { VALUED = 1u << SET_SHUFFLE | 1u << SET_REPEAT | 1u << SET_LIMIT | 1u << SET_GUARD | 1u << SET_SOUNDS | 1u << SET_LIGHT | 1u << SET_OFF
		| 1u << SET_CHARGE | 1u << SET_SLEEP | 1u << SET_IDLE | 1u << SONG_LYRICS | 1u << SONG_FAVOURITE | 1u << SONG_SPEED };
	_Static_assert(NROWS < 32, "too many rows");
	return VALUED >> what & 1;
}

/* A row that leads somewhere else, or asks, or draws by itself what it changes. 0 = it does none of that */
static int leads_on(int what)
{
	switch (what) {
	case SONG_PART: part_step(); break;
	case SONG_FOLDER: /* highlighted there */
		app_quit();
		app_next = 0;
		screen = S_MUSIC;
		show_dir(folder_of_song());
		break;
	case SONG_ALARM: row_open(sel, APP_ALARMS); break;
	case SONG_DELETE:
		app_ask(song_sign(play_dir), np_title(), 0, 0);
		ask = ASK_SONG;
		break;
	case SET_SLEEP: sleep_step(); break;
	case SET_STYLE: go(S_STYLE, theme_idx); break;
	case SET_OWN:
	case SET_CARD:
		app_page = what == SET_OWN ? PAGE_OWN : PAGE_CARD;
		row_open(what, APP_FILES);
		break;
	case SONG_CLIP:
		if (app_alone(APP_CLIP))
			row_from(sel);
		break;
	case SET_COPY:
		browse = MUSIC;
		if (app_alone(APP_USB))
			row_from(what);
		break;
	case SET_LANGUAGE: row_open(what, APP_LANG); break;
	case SET_ABOUT: row_open(what, APP_ABOUT); break;
	case SET_RESET: ask_first(ASK_RESET); break;
	case SET_LEAVE: go_setting(SET_STAY); break;
	case SET_STAY: go_setting(SET_LEAVE); break;
	default: return 0;
	}
	return 1;
}

/* The next value of a row, or the one before. What that means is told if the value alone does not say it */
static void change(int what)
{
	switch (what) {
	case SONG_SPEED: set_speed(next_value(set.speed, TEMPOS), turn >= 0); break;
	case SONG_LYRICS: lyrics_off = !lyrics_off; break;
	case SONG_FAVOURITE:
		fav_due = !fav_due;
		favourite = !favourite;
		settings_save();
		break;
	case SET_SHUFFLE:
		set.shuffle = !set.shuffle;
		pick_afresh();
		break;
	case SET_REPEAT: set.repeat = next_value(set.repeat, NREPEAT); break;
	case SET_TONE:
		set.tone = (uint8_t)tone_next(set.tone, 1);
		show_toast(SAID("\ue003 Edit"));
		break;
	case SET_LIMIT:
		turn = -turn; /* the first one is the loudest */
		set.limit = next_value(set.limit, NLIMITS);
		apply_volume();
		break;
	case SET_LIGHT: light_step(); break;
	case SET_OFF: set.screen_off = next_value(set.screen_off, NSCROFF); break;
	case SET_CHARGE: set.charge_dark = !set.charge_dark; break;
	case SET_IDLE: set.idle_off = next_value(set.idle_off, NIDLE); break;
	case SET_GUARD:
		jack_guard = !jack_guard;
		show_toast(jack_guard ? SAID("Unplug: it pauses") : SAID("Unplug: it plays on"));
		break;
	case SET_SOUNDS: set.chime_off = !set.chime_off; break;
	case SET_ORIGINAL:
	case SET_USB:
		settings_save();
		power_leave(what == SET_USB); /* and if it was called off, it is as if nothing had been */
		break;
	}
}

void choice_play(void)
{
	int what = menu_on() ? NROWS : setting(sel);
	if (what == NROWS) {
		group = sel + 1;
		go(S_SETTINGS, 0);
	} else if (!leads_on(what)) {
		change(what);
		draw_screen();
	}
}

void settings_back(void)
{
	int tile = group - 1;
	if (group == G_LEAVE) { /* this was a row of System */
		go_setting(SET_LEAVE);
	} else if (group) {
		group = 0;
		go(S_SETTINGS, tile);
	} else {
		go_home();
	}
}
