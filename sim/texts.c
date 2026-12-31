/* Playlists and lyrics by the thousand, for lists_test.py and lyrics_test.py:
 *   sim IMAGE lists FOLDER           every playlist in it: which song each entry stands for, or "- " and the entry
 *   sim IMAGE lyrics FOLDER TIMES    every .lrc in it: what is to be sung at the times (ms) in this file on the computer. The song's
 *                                    length in seconds comes after the - in its name
 * and the step queue:N=PATH|PATH...  these songs are played one after another, from number N on. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "app.h"
#include "library.h"
#include "lists.h"
#include "lyrics.h"
#include "player.h"
#include "codec.h"

static void die(const char *what, const char *path) { printf("FAILED: %s: %s\n", path, what); exit(3); }

static void one_list(const char *path)
{
	enum { MOST = 100 };
	char there[MOST];
	int n = 0;
	printf("list %s\n", strrchr(path, '/') + 1);
	list_open(path);
	for (; list_next(); n++) {
		if (strlen(WORK->line) >= sizeof WORK->line) die("too long", path);
		if (n < MOST) there[n] = (char)list_find();
	}
	for (int k = 0; k < n && k < MOST; k++) { /* each for itself: that is how it is played */
		int found;
		if (k % 3 == 1) list_open(path); /* from its start, or on from where it was */
		found = list_take(k);
		if (found != there[k]) die("found only sometimes", path);
		if (found) path_join(WORK->path, WORK->path, list_name());
		printf("%s%s\n", found ? "" : "- ", found ? WORK->path : WORK->line);
	}
	if (list_take(n) || list_take(n + 1000)) die("more than all", path);
	if (n > 1 && list_take(0) != there[0]) die("found only sometimes", path);
}

static void one_text(const char *path, const char *times)
{
	char s[600];
	const char *dash = strrchr(path, '-');
	strcpy(s, path);
	strcpy(strrchr(s, '.'), ".mp3");
	song.hz = 48000;
	player_total_secs = dash ? (uint32_t)atoi(dash + 1) : 0;
	player_secs = song.played = 0;
	lyrics_open(s);
	printf("lyrics %s %d\n", strrchr(path, '/') + 1, lyrics != 0);
	FILE *f = fopen(times, "r");
	for (int t; f && fscanf(f, "%d", &t) == 1;) {
		player_secs = (uint32_t)t / 1000;
		song.played = 48000u * 7 + (uint32_t)t % 1000 * 48;
		lyrics_tick();
		if (lyrics_tick()) die("due twice", path);
		const char *now = lyrics_now();
		for (int most = 1; now && most < 2000; most = most * 3 + 1)
			if (lyrics_moved(most) < 0 || lyrics_moved(most) > most) die("moved too far", path);
		printf("%s\n", now ? now : "-");
	}
	if (f) fclose(f);
}

int texts_all(int c, char **v)
{
	DIR d;
	static FILINFO i;
	char path[600];
	store_mount(CARD);
	store_mount(OWN);
	if (f_opendir(&d, v[3])) return 0;
	while (!f_readdir(&d, &i) && i.fname[0]) {
		if (i.fattrib & AM_DIR) continue;
		snprintf(path, sizeof path, "%s/%s", v[3], i.fname);
		if (c < 5) one_list(path);
		else if (strstr(path, ".lrc")) one_text(path, v[4]);
	}
	return 0;
}

/* as a program does it */
void texts_queue(char *t)
{
	FIL f;
	UINT n;
	player_fill(); /* a song may be playing: it gets its turn before anything that takes time */
	int from = atoi(t), ok = f_open(&f, own_file(QUEUE), FA_WRITE | FA_CREATE_ALWAYS) == FR_OK;
	char *p = strchr(t, '=') + 1, *path;
	while (ok && (path = strsep(&p, "|"))) player_fill(), f_write(&f, path, strlen(path), &n), f_write(&f, "\n", 1, &n);
	player_fill();
	ok = ok && f_close(&f) == FR_OK && play_from(own_file(QUEUE), from);
	printf("queue: %s\n", ok ? "plays" : "not there");
}
