/* Pages with rows: what stands in each of them, and what is told below a short list. */
#include "shell.h"
#include "lists.h"
#include "lyrics.h"
#include "nand.h"
#include "orbit.h"

SHARED int title_runs;

const char *on_off(int on) { return on ? "On" : "Off"; }

/* three dots, one lit in turn */
void dots(int x, int y, uint16_t on, uint16_t off)
{
	int k = (int)(clock_ms() / 300 % 3);
	for (int i = 0; i < 3; i++)
		g_rrect(x + i * 5, y, 3, 3, 1, i == k ? on : off);
}

int list_count(void)
{
	switch (screen) {
	case S_HOME: return NHOME;
	case S_MUSIC: return nent;
	case S_BT: return bt_ready() ? bt_ndev + 2 : 1; /* switch, devices, search */
	case S_DEV:
	case S_ASK:
	case S_OUT: return 2;
	case S_SONG: return SET_TONE + 6 + lyrics + can_go + part / 2;
	case S_STYLE: return ui_nthemes();
	case S_APP:
	case S_RADIO: return 0;
	case S_MORE: return APPS + 1; /* with the gap */
	default: return group ? group_size() : GROUPS;
	}
}

void list_item(int i, struct item *it, char *buf)
{
	it->icon = 0;
	it->swatch = 0;
	it->meta = "";
	it->busy = 0;
	switch (screen) {
	case S_MUSIC: music_row(i, it, buf); break;
	case S_MORE: more_row(i, it); break;
	case S_BT: phones_row(i, it); break;
	case S_DEV: phone_row(i, it); break;
	case S_OUT: out_row(i, it); break;
	case S_ASK: ask_row(i, it); break;
	case S_STYLE: style_row(i, it); break;
	default: choice_row(i, it, buf); /* Settings, and the menu of the song */
	}
}

/* where the label of row i ends: value, dots or colors follow */
int label_w(const struct item *it)
{
	int mw = it->busy ? (it->icon ? 0 : 16) : it->swatch ? 24 : g_width(&f_body, it->meta);
	return (mw ? 115 - mw : 121) - (it->icon || screen == S_STYLE ? 27 : 11);
}

/* These lists have a picture of the chosen row in the room below them, and words if there is more to say. That of Sound has no such room */
int explained(void) { return (screen == S_SETTINGS && group > G_SOUND) || screen == S_DEV || screen == S_BT; }

static int below(void) { return screen == S_BT ? phones_say() : screen == S_DEV ? SAY_NO : setting(sel); }

/* What Play does there, where the row alone does not tell */
static const char *leads_to(int what)
{
	switch (what) {
	case SAY_BT_OFF: return "Switch on";
	case SAY_BT_CHOSEN: return "Connect";
	case SAY_BT_ERROR:
	case SAY_BT_AWAY: return "Try again";
	case SAY_BT_THERE: return on_air ? "Radio" : "Music";
	}
	return 0;
}

void scroll_bar(int at, int sight, int all)
{
	if (all <= sight)
		return;
	int y = screen == S_SONG ? SONG_Y : 21, way = 157 - y, h = way * sight / all < 14 ? 14 : way * sight / all;
	at = at > all - sight ? all - sight : at; /* the last part of a long folder may be shorter than the screen */
	g_rect(LCD_W - 2, y, 2, way, T->surface);
	g_rect(LCD_W - 2, y + (way - h) * at / (all - sight), 2, h, T->dim);
}

void list_row(int i, struct box b, int s)
{
	char buf[NAME];
	struct item it;
	int y = b.y;
	list_item(i, &it, buf);
	uint16_t c = s ? ui_ink : T->dim;
	if (it.busy || it.swatch) {
		int x = it.icon || screen == S_STYLE ? 27 : 11;
		if (it.icon && it.busy) /* in place of the icon, so that the name keeps its room */
			dots(10, y + 9, s ? ui_ink : T->accent, g_mix(s ? T->sel : T->bg, c, 6));
		else if (it.icon)
			g_icon(it.icon, 11, y + 4, s ? ui_ink : T->accent);
		ui_text(&f_body, x, y + 2, label_w(&it), it.label, s ? ui_ink : T->text, s);
	} else {
		ui_row(y, it.icon, it.label, it.meta, s);
	}
	if (it.busy && !it.icon)
		dots(104, y + 9, c, g_mix(s ? T->sel : T->bg, c, 6));
	else if (it.swatch) { /* a drop of its accent, and in the light, which has the same colour, its shadow */
		if (s)
			g_rrect(103, y + 2, 17, 17, 8, c);
		g_lit(105, y + 4, 13, 13, 6, it.swatch->accent, 0);
	}
}

static MORE void song_head(void)
{
	if (!g_hit(0, SONG_Y))
		return;
	ui_free = 0; /* what is told for a moment has the cover below it */
	title_runs = ui_text(&f_bold, SONG_X, *player_artist ? 18 : 25, SONG_W, np_title(), T->text, 1);
	title_runs |= ui_text(&f_body, SONG_X, 33, SONG_W, player_artist, T->dim, 1);
}

/* Then a star runs round the sign of the headphones, and also from when Bluetooth starts until it has looked for some, as long as it has none to show: a
 * longer list has no room for the sign */
int waits(void)
{
	if (screen != S_BT || bt_ndev)
		return screen == S_OUT;
	return bt_state == BT_STARTING || bt_state == BT_SCANNING || (bt_state == BT_IDLE && bt_auto_scan == 1);
}

/* Nothing is in this folder, or nothing can be read: says why, and leads to what helps */
static void scene_empty(void)
{
	int first = at_top(), bad = first && card_bad, none = first && (bad || !other_files), what = none ? SAY_NONE + (bad ? KINDS : browse) : SAY_INSIDE + 2 * browse;
	/* a computer can copy some only if one of the storages takes them. One that has closed just now does so again before the computer gets it: store_first() */
	int stays = none && !bad && !can_write(CARD) && (!HAS(OWN) || nand_closed() < 0);
	ui_page(first && (stays || !none) ? 52 : 66, bad ? &i_card : sign[browse], say(what), stays ? no_place() : none ? "" : say(what + 1));
	if (first)
		ui_button(0, KEY_Y, &k_play, bad ? "SD card" : "Copy files");
}

/* It passes behind the sign, so it comes before that */
static void star(void)
{
	if (waits() && figures())
		orbit_draw(STAR_Y);
}

/* Below a list of n rows: what is to be said of the chosen one, what Play and Next do there, and a picture of it */
static void scene_explained(int n)
{
	int what = below(), there = what == SAY_BT_THERE;
	const char *play = n > 5 ? 0 : leads_to(what); /* beside a long word, and in a long list, "Menu" has no room */
	char b[TR_ROOM];
	const char *text = say(what); /* first: it may read the sentences to where the code of the pictures is */
	if (screen == S_SETTINGS && figures())
		text = setting_says(what, text, b);
	star();
	int y = ui_below(n, n == 1 && !waits() ? &i_bt : &i_phones, text, play, (play ? !there : n > 3) || !bt_menu() || !bt_devs[sel - 1].paired ? 0 : "Menu");
	if (y && screen == S_SETTINGS && figures())
		setting_picture(y, n > 3 ? 28 : 32);
	if (y && screen == S_BT && n > 2) /* below fewer of them ui_below() has shown it */
		g_sign(&i_phones, (LCD_W - i_phones.w) / 2, y - i_phones.h / 2, T->accent);
}

static void list_title(void)
{
	const char *t = screen == S_STYLE ? "Style" : screen == S_SETTINGS ? group_tile[group - 1].name : screen == S_BT ? "Bluetooth"
		: screen == S_OUT ? "Play where?" : screen == S_SONG ? "" : 0;
	if (t)
		ui_status(t, T->dim);
	else
		ui_names(screen == S_DEV ? bt_name(dev) : folder_name(), T->dim);
}

void scene_list(void)
{
	int n = list_count(), song = cover_top();
	list_title();
	if (screen == S_SONG)
		song_head();
	if (screen == S_MUSIC && !n)
		scene_empty();
	ui_ways = n > 1 && screen != S_OUT; /* the title of that one is its question */
	if (screen == S_OUT) {
		const char *waiting = on_air ? "The radio waits" : APP_ALONE ? "The video waits" : "The music waits";
		star();
		g_sign(&i_phones, (LCD_W - i_phones.w) / 2, STAR_Y - i_phones.h / 2, T->accent);
		title_runs = ui_middle(OUT_Y, &f_bold, bt_awaited(), T->text, 1);
		ui_center(OUT_Y + 18, &f_body, waiting, T->dim);
	} else if (explained() && g_hit(ROW_Y0 + (n < 4 ? n : 4) * ROW_H, LCD_H)) { /* all of it is below the rows: further up nobody has to read its code */
		scene_explained(n);
	}
	if (n)
		entries(list_row, T->sel);
	if (song >= 0)
		picture(song, cover_at.x, cover_at.y, cover_at.w, song_sign(cover_of[0]), 0, 0, 0);
	if (screen == S_MUSIC)
		scroll_bar(top + win_at, in_sight(), win_all);
	else
		scroll_bar(top, in_sight(), n);
}
