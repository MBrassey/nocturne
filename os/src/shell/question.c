/* The question before anything that cannot be undone, and before whatever needs the sound for itself (app_ask() in app.h). */
#include "shell.h"
#include "recapp.h"
#include "tapes.h"

SHARED const struct quest *quest;
SHARED int ask, quest_y;
static int asked_on, asked_sel; /* where it was asked */

void scene_ask(void)
{
	char b[NAME];
	const char *line = (uint32_t)ask < ASK_SONG ? say(SAY_ASK + ask) : "You can't get it back", *own = quest->line;
	const char *name = ask == ASK_FORGET ? bt_name(dev) : quest->name;
	if (*own == '\n') { /* it can */
		line = own + 1;
		own = "";
	}
	ui_status("Are you sure?", T->dim);
	if (!name) {
		pretty_name(b, NAME, file_name);
		name = b;
	}
	FIT_LINES(own, 1);
	FIT_LINES(line, *own ? 1 : 2);
	quest_y = *own || ui_lines(0, line, -1) > 1 ? 52 : 61;
	title_runs = ui_page(quest_y - 19, quest->sign, name, "");
	ui_center(quest_y + 18, &f_body, tr(own), T->dim); /* one line, and no sentence: a date may have a period in it, where ui_lines() begins another line */
	ui_lines(quest_y + (*own ? 34 : 18), line, T->dim);
	entries(list_row, T->sel);
}

void ask_row(int i, struct item *it)
{
	it->icon = !i ? &s_back : ask < ASK_RESET ? &s_check : &s_bin;
	it->label = i ? quest->deed : quest->keep;
}

static void ask_now(int what, const struct quest *q)
{
	quest = q;
	ask = what;
	asked_on = screen;
	asked_sel = sel;
	screen = S_ASK;
	sel = top = ui_scroll = 0;
	ui_hush(); /* "Deleted" a moment ago is not said of this one */
	draw_screen();
}

void app_ask(const struct icon *sign, const char *name, const char *line, const char *deed)
{
	static struct quest q;
	q.sign = sign;
	q.name = name;
	q.line = line ? line : "";
	q.keep = "Keep it";
	q.deed = deed ? deed : "Delete it";
	app_busy = 0;
	ask_now(ASK_APP, &q);
}

/* This system's own */
void ask_first(int what)
{
	static const struct quest own[] = {
		[ASK_RESET] = { &i_gear, "All settings", "", "Keep them", "Reset them" },
		[ASK_FORGET] = { &i_phones, 0, "", "Keep it", "Remove it" } };
	ask_now(what, &own[what]);
}

/* The question whether to delete it was about the one before: a song; or a recording in the Recorder's list, and Next on the headphones has
 * chosen another one there. Now playing never opens over the question of a program: that would make room, and could not take the answer. */
void ask_no_more(void)
{
	if (screen == S_ASK && (ask == ASK_SONG || opening))
		ask_over(0);
}

/* Back to where it was asked, and the deed if that was the answer */
void ask_over(int yes)
{
	int stays = 1;
	screen = asked_on;
	sel = asked_sel;
	if (!yes) {
		if (app_shows())
			app->tick(); /* one that was only there to ask ends now: it is not to be seen again */
	} else if (ask == ASK_TAPE) {
		if (tape_on) /* else it has ended by itself, and the radio's code may be gone */
			tape_stop();
		key_inject = key_inject << 8 | KEY_PLAY; /* what was wanted; then a press from that time (tape_end()) */
	} else if (ask == ASK_APP) {
		stays = app->key(KEY_YES);
	} else if (ask == ASK_RESET) {
		start_afresh();
		show_toast(SAID("Settings are reset"));
	} else if (ask == ASK_FORGET) {
		forgot = dev == bt_cur && bt_state == BT_CONNECTED;
		bt_auto_scan = 2;
		bt_forget(dev);
		screen = S_BT;
		sel = dev + 1;
		show_toast(SAID("Removed"));
	} else { /* ASK_SONG: run_player() does it, before the next song */
		doomed = 1;
		remote_next = KEY_NEXT;
		over_close();
		return;
	}
	if (!stays)
		app_end(0);
	else if (app_busy != APP_OVER)
		go(screen, sel);
}

int ask_tape(void)
{
	static const struct quest q = { &i_radio, "Recording", "\nIt ends, and is saved", "Keep recording", "Stop it" };
	if (tape_on)
		ask_now(ASK_TAPE, &q);
	return tape_on;
}
