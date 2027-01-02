/* An alarm by way of the player: it plays the song, and has its own again afterwards. For the two programs in which one is heard: Alarms, where a sound is
 * tried (alarmsapp.c), and what rings (ringapp.c). On the page of Copy files there is no player, only the tunes (usbalarm.c). */
#ifndef A02_ALARMPLAY_H
#define A02_ALARMPLAY_H
#include <stddef.h>
#include <string.h>
#include "alarms.h"
#include "audio.h"
#include "library.h"
#include "names.h"
#include "player.h"
#include "settings.h"
#include "tunes.h"

static const char *const tune_names[] = { "First light", "Nocturne", "Orbit", "Bells", "Rising", "Beeps" };
_Static_assert(sizeof(tune_names) / sizeof(tune_names[0]) == TUNES, "each has one");

/* The song at this place of the file; 0 = nobody knows */
static int track_read(uint32_t at, struct track *t)
{
	if (!alarm_file(0, at, t, sizeof(*t)))
		return 0;
	t->dir[sizeof(t->dir) - 1] = t->name[sizeof(t->name) - 1] = 0;
	return 1;
}

/* What is the player's own, while it plays for an alarm */
static struct { char dir[256], name[256], list[256]; int idx, total; uint32_t at[2]; uint8_t speed, one, there, sounds; } aside FAR;

/* What is the player's own goes aside, and by the next call it is there again: but only once nothing plays any more */
static __attribute__((noinline)) void swap(void)
{
	_Static_assert(offsetof(struct settings, secs) == offsetof(struct settings, pos) + 4, "both at once");
	static const struct { void *theirs, *ours; uint32_t bytes; } all[] = {
		{ play_dir, aside.dir, 256 }, { play_name, aside.name, 256 }, { play_list, aside.list, 256 }, { &np_idx, &aside.idx, 4 },
		{ &np_total, &aside.total, 4 }, { &set.pos, aside.at, 8 }, { &set.speed, &aside.speed, 1 }, { &play_one, &aside.one, 1 } };
	for (unsigned i = 0; i < sizeof(all) / sizeof(all[0]); i++)
		memcpy(aside.there ? all[i].theirs : all[i].ours, aside.there ? all[i].ours : all[i].theirs, all[i].bytes);
	aside.there ^= 1;
	pretty_name(np_name, sizeof(np_name), play_name); /* Home shows it, also while nothing plays */
}

/* A song from its beginning, or from this second on, as it was recorded; and it leads to no other. */
static void play_it(const char *dir, const char *name, uint32_t secs)
{
	if (!aside.there)
		swap();
	set.speed = 0;
	play_request(dir, name, secs ? 0 : FROM_START, secs);
	play_one = 1;
}

/* How loud the piece is that is heard now: 0 to 16, or -1 if there is none. Below a peak of 160 (-46 dB) nobody hears it: 0 */
static int loud_now(void)
{
	uint32_t n = 0;
	const int16_t *p = audio_playing(&n);
	int peak = 0;
	if (!p || n < 64)
		return -1;
	for (uint32_t i = 0; i < n / 2 && i < 1024; i += 3)
		peak = __builtin_abs(p[i]) > peak ? __builtin_abs(p[i]) : peak;
	return peak > 16000 ? 16 : (peak + 840) / 1000;
}

#endif
