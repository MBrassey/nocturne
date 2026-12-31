/* See app.h. */
#include <string.h>
#include "app.h"
#include "library.h"
#include "covers.h"
#include "keys.h"
#include "style.h"
#include "load.h"
#include "player.h"
#include "hw.h"

const struct app *app;
uint8_t app_busy, app_works, app_under;

#ifdef SIM
const struct app *sim_program(int which, int keep); /* sim.c. Its variables and the wallpaper as on the player */
#define program sim_program
#else
/* where they go: link.ld */
extern uint8_t art_wall[], __app_most[], __lists_start[], __lists_end[];

/* -1 = none, but the wallpaper. keep: only that; what is on show stays, or the variables of the program */
static const struct app *program(int which, int keep)
{
	static const char word[PROGRAMS][5] __attribute__((nonstring)) = { [APP_PHOTOS] = "PHOTO", [APP_VIDEOS] = "VIDEO", [APP_BOOKS] = "BOOKS",
		[APP_RECORDER] = "MEMOS", [APP_CLOCK] = "CLOCK", [APP_TONE] = "TONE ", [APP_LIBRARY] = "LIBRA", [APP_RADIO] = "RADIO",
		[APP_FILES] = "FILES", [APP_STEPS] = "STEPS", [APP_FILEASK] = "FASK ", [APP_FILEJOB] = "FJOB ", [APP_CARD] = "CARD ", [APP_MIC] = "RECOR", [APP_USB] = "COPY " };
	const struct app *a = (const struct app *)art_wall;
	char file[] = "NOCWALL ART";
	if (which >= 0) {
		memcpy(file + 3, word[which], 5);
		memcpy(file + 8, "APP", 3);
	}
	int there = load(file, art_wall, (uint32_t)__app_most) && a->magic == APP_MAGIC;
	if (!keep)
		memset(__lists_start, 0, (size_t)(__lists_end - __lists_start));
	return there ? a : 0;
}
#endif

int app_load(int which)
{
	lists_drop();
	covers_drop();
	app_works = 0;
	app = program(which, 0);
	if (!app || (which == APP_RADIO && !player_radio())) /* its screen, and the radio itself */
		app_unload();
	style_art();
	return app != 0;
}

static void wall(int keep)
{
	cover_part = 0;
	program(-1, keep);
	style_art();
}

void app_unload(void)
{
	app = 0;
	app_busy = app_under = 0;
	wall(0);
}

void wall_back(void) { wall(1); }

void app_aside(void)
{
	app = 0;
	app_under = 1;
	wall_back();
}

int app_again(int which, int seen)
{
	int k = app_under > 1 ? KEY_ANEW : KEY_AGAIN;
	if (!app) {
		covers_drop();
		cover_part = A_PROGRAM;
		app = program(which, 1);
	} else if (!seen) {
		return 1;
	}
	if (seen)
		app_under = cover_part = 0;
	if (!app || !app->key(k)) {
		app_unload();
		return 0;
	}
	if (seen)
		style_art();
	return 1;
}
