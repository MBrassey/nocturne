/* Voices and clips: a recording in another voice, or a part of a song, is heard round and round, and is kept as a recording of its own. What it comes
 * from stays as it is. See app.h. What it is opened with: clip.h; the voices: voice.h; its picture: clip_signs.h; all about it: docs/dev/voice.md.
 *
 * M and VOL go from voice to voice, and it sounds at once. Play saves what is heard, and Back leaves. So there is nothing to set, and no page behind this
 * one. */
#include <string.h>
#include "alarm.h"
#include "app.h"
#include "audio.h"
#include "bt.h"
#include "clip.h"
#include "codec.h"
#include "eq.h"
#include "files.h"
#include "fs.h"
#include "guard.h"
#include "hw.h"
#include "keys.h"
#include "lcd.h"
#include "library.h"
#include "load.h"
#include "place.h" /* diskio.h, nand.h, settings.h */
#include "player.h"
#include "ui.h"
#include "voice.h"
#include "clip_signs.h"

#ifdef SIM
#define STACK_LEFT() (1 << 30)
#else
extern uint8_t __stack_bottom[];
#define STACK_LEFT() ((int)((uint8_t *)__builtin_frame_address(0) - __stack_bottom))
#endif
#define VOICE_CODE 9216 /* so much of shared_buf belongs to voice.c (link.ld); behind it and in more_buf lies the sound */
#define SPARE ((int16_t *)(void *)more_buf)
#define SAVES (clip.to & CLIP_SAVES)
#define TO (clip.to & ~CLIP_SAVES)

static const char *const voice_name[VOICES] = { "Original", "Deep", "High", "Giant", "Robot", "Whisper", "Alien", "Telephone", "Echo", "Hall" };
static struct voice voice;

/* ---------- the recording, or the part of a song ---------- */

#define ENDLESS 0xf0000000u
static uint32_t hz;       /* samples a second, as they are heard */
static uint32_t whole;    /* so many it has, or ENDLESS: nobody knows yet */
static uint16_t held;     /* the last ones, if so many go with the next piece */
static uint32_t come;     /* so many of them have come since its beginning */
static uint8_t over;      /* that was the last one */
static uint32_t rounds_t; /* when it was last at its beginning */
static uint8_t buffers;   /* so many pieces of its sound have room */
static uint8_t starts;    /* it is to be heard, or saved. The way to its first sample goes on in every tick(), and buttons are answered meanwhile */
enum { BEGINS = 1, ON_ITS_WAY };

/* How long it is, if that is known: a part */
static void measure(void)
{
	come = over = held = 0;
	whole = TO ? (TO - clip.secs) * hz : ENDLESS;
}

/* Back to its beginning */
static void rewind(void)
{
	song.at = song.fill = song.played = song.jump = 0;
	if (song.codec->by_time || player_total_secs) /* else nothing was decoded yet */
		song.pos = song.codec->find(clip.secs);
	if (!song.codec->by_time)
		song.pos = clip.pos > song.start ? clip.pos : song.start;
	f_lseek(&song_file, song.pos); /* if that fails, reading does, too, and tries it all again (song_reads()) */
	measure();
	rounds_t = clock_ms();
}

/* The next samples go to p: how many; 0 = none yet, or that was the end */
static int next(int16_t *p)
{
	int n = song_decodes(p);
	over = !song.fill && song.pos >= song.end;
	if (hz && n && song.hz != hz) /* another song is joined to it */
		n = 0, over = 1;
	if ((uint32_t)n >= whole - come) {
		n = (int)(whole - come);
		over = 1;
	}
	come += (uint32_t)n;
	return n;
}

/* Opens it. If that fails at once, the card may only have lost its contact for a moment: then it goes three times */
static int opens(void)
{
	uint32_t t = clock_ms();
	for (int i = 0; i < 3 && clock_ms() - t < 1000; i++) {
		player_total_secs = hz = 0;
		buffers = (uint8_t)song_begins(song_path);
		if (buffers) {
			rewind();
			whole = ENDLESS;
			return 1;
		}
	}
	return 0;
}

/* Decodes until there is a sound: only then its rate is known. So many samples are in p then. 0 = not yet, the next tick() goes on: an APE song may have to
 * decode a second and a half before that, and in an Ogg file all songs before that one are opened. -1 = it cannot be read */
static int first_sound(int16_t *p)
{
	uint32_t t = clock_ms();
	int n = 0;
	if (starts == BEGINS && !opens())
		return -1;
	for (starts = ON_ITS_WAY; !n && clock_ms() - t < 60; wdt_feed()) {
		if (over || clock_ms() - rounds_t > 20000 || !song_reads())
			return -1;
		stopwatch(DECODING);
		n = next(p);
		stopwatch(DECODING);
	}
	if (!n)
		return 0;
	starts = 0;
	if (!song.exact && song.kbps)
		player_total_secs = (song.end - song.start) / (song.kbps * 125) + 1;
	hz = song.hz;
	measure();
	come = (uint32_t)n;
	voice_open(&voice, hz > 48000 ? 48000 : hz);
	voice_choose(&voice, clip.voice);
	return n;
}

/* Why it ends */
static const char *no_song(void)
{
	if (store_of(song_path) != CARD || disk_card())
		return "Can't read it";
	store_rev++; /* nobody else has seen it go yet, and the list below shows what was on it: outdated() */
	return "Card removed";
}

/* ---------- it is heard ---------- */

#define PER_SECOND 36  /* so many pieces at least, or a change would be heard later */
#define REST 180000    /* ms after the last button it falls silent */
static uint8_t sounds, failed; /* the output runs; the recording cannot be read any more */
static uint8_t moves;      /* the song is on its way to its beginning */
static uint8_t anyhow;     /* what is in memory may begin in the middle of something: that is found out in tick() only */
static uint8_t turn;       /* the buffer that is filled next, or of which something is left: */
static uint8_t parts;      /* so many pieces.. */
static int16_t left;       /* ..and samples.. */
static int16_t *rest;      /* ..from there on */
static uint8_t anew;       /* the next sample does not follow the last one */
static uint16_t bridge;    /* so many samples there are still to get over that */
static int step[2], last[2];
static uint32_t pause;     /* so many samples of silence before it begins again */
static uint32_t given;     /* so many pieces went into the queue, */
static uint16_t size[8];   /* the last ones with so many samples each, */
static uint32_t ended[5];  /* and this was the last one from each buffer */
static int16_t *back;      /* what has not gone with its piece (held) */

static int silent(void) { return !sounds && !starts; }

static int16_t *buffer(int i) { return (int16_t *)(void *)(i < 2 ? shared_buf + VOICE_CODE + i * AUDIO_BYTES : more_buf + (i - 2) * AUDIO_BYTES); }

/* There is no step where it begins again: what is missing to the last sample goes away within 10 ms */
static void join(int16_t *p, int n)
{
	int most = (int)(hz / 100);
	if (anew)
		bridge = (uint16_t)most;
	for (int c = 0; c < 2; c++) {
		if (anew)
			step[c] = last[c] - p[c];
		for (int i = 0; i < n && i < bridge; i++)
			p[2 * i + c] = voice_fits(p[2 * i + c] + step[c] * (bridge - i) / most);
		last[c] = p[2 * n - 2 + c];
	}
	bridge = (uint16_t)(bridge > n ? bridge - n : 0);
	anew = 0;
}

/* A shorter piece may be over before anybody looks after the queue again: a strip of a picture takes 6.4 ms. It would be heard twice then (audio.c) */
#define LEAST ((int)(hz / 90))

/* So many samples are in the queue */
static uint32_t waiting(void)
{
	uint32_t n = 0;
	for (int i = 1; i <= audio_n; i++)
		n += size[(given - (uint32_t)i) & 7];
	return n;
}

/* ..and so many of them are still to be heard: of one, only the rest */
static uint32_t to_come(void) { return audio_n ? waiting() - size[(given - (uint32_t)audio_n) & 7] + audio_left() / 4 : 0; }

/* The next samples into the buffer whose turn it is, from what of the file is in memory. The recording takes a breath before it begins again. A part of a
 * song does not, or only if the first sample is not there in time: an APE song may have to decode a second and a half before that one. If that part ends with
 * a few samples only, the piece before gives them some of its own. Where the file ends, silence follows in the same piece */
static void fill_buffer(void)
{
	int16_t *to = buffer(turn);
	int ends, late = (over || !come) && to_come() < hz / 100;
	if (!pause && (moves || over || !(anyhow || song.codec->whole()))) {
		if (!late)
			return;
		pause = hz / 100;
	}
	if (pause) {
		left = (int16_t)(pause < PIECE ? pause : PIECE);
		memset(to, 0, (size_t)left * 4);
		pause -= (uint32_t)left;
		ends = !pause;
	} else {
		left = (int16_t)next(to);
		int few = (int)(whole - come);
		if (held && (left || over)) { /* else the decoder goes on at the same place */
			memmove(to + 2 * held, to, (size_t)left * 4);
			memcpy(to, back, held * 4u);
			left = (int16_t)(left + held);
			held = 0;
		} else if (!over && whole - come < (uint32_t)LEAST && left > few) {
			held = (uint16_t)((left - few) / 2);
			left = (int16_t)(left - held);
			back = to + 2 * left;
		}
		ends = over;
		if (over && !TO)
			pause = hz / 2;
	}
	if (left)
		join(to, left);
	if (ends && left && left < LEAST) {
		memset(to + 2 * left, 0, (size_t)(LEAST - left) * 4);
		anew = 1;
		join(to + 2 * left, LEAST - left);
		left = (int16_t)LEAST;
	}
	anew |= (uint8_t)ends;
	rest = to;
	parts = (uint8_t)((uint32_t)left * PER_SECOND / hz + 1);
}

/* So many samples belong into the queue. Few, so that another voice is heard at once; but more where a part comes to its end: what follows has to be read
 * first, and a picture may be in between */
static uint32_t enough(void) { return whole - come < hz / 8 ? hz / 12 : hz / 18; }

/* The buffer whose turn it is can be filled: nothing in it is in the queue, and not the piece that has just ended either: the channel may still have that one
 * (audio.c) */
static int empty(void) { return (int32_t)(given - (uint32_t)audio_n - ended[turn]) > 1; }

/* The queue takes more, and there is something to put it in */
static int hungry(void) { return waiting() < enough() && (left || empty()); }

/* Run by everything that waits. Adds to the queue only while there is room, so that it never waits itself */
static void pump(void)
{
	static uint8_t within;
	if (within || !sounds || STACK_LEFT() < (song.codec->stack > TONE_STACK ? song.codec->stack : TONE_STACK))
		return;
	within = 1;
	if (bt_state == BT_CONNECTED) /* they may have come in the middle of a picture, before tick() has seen it: from now on it is all for them */
		guard_quiet();
	while (hungry()) {
		stopwatch(DECODING);
		if (!left)
			fill_buffer();
		int n = left / (parts ? parts-- : 1);
		if (n) {
			voice_piece(&voice, rest, n);
			tone(rest, n, 2, hz);
		}
		stopwatch(DECODING);
		if (!n)
			break;
		ended[turn] = given;
		size[given++ & 7] = (uint16_t)n;
		audio_queue(rest, (uint32_t)n * 4);
		rest += 2 * n;
		left = (int16_t)(left - n);
		if (!left && ++turn == buffers)
			turn = 0;
	}
	within = 0;
}

static void silence(void)
{
	sounds = starts = 0;
	audio_drop();
	guard_quiet();
}

/* What needs the file: from tick(), and when something else takes long (player_fill()). Behind a jump a decoder may leave out a lot until it is at the right
 * place, while the queue runs dry. So it does not stop before the first samples are there, but leaves time for the buttons */
static void reads(void)
{
	static uint8_t within;
	uint32_t t = clock_ms();
	if (within || !sounds)
		return;
	within = moves = 1;
	if (over && !come)
		failed = 1;
	else if (over)
		rewind();
	moves = 0;
	do {
		wdt_feed();
		failed |= !song_reads();
		anyhow = 1;
		pump();
		anyhow = 0;
	} while (!failed && !come && hungry() && clock_ms() - t < 60);
	within = 0;
}

/* It is to be heard. asked: a button was pressed for it. Else it only goes on, if it may */
static void sound(int asked)
{
	if (!asked || app_play(1))
		starts = BEGINS;
}

/* ..and is, as soon as its first samples are there */
static void first_piece(void)
{
	if (starts == BEGINS) {
		guard_settle();
		app_awake();
	}
	turn = parts = bridge = 0;
	pause = given = 0;
	memset(ended, 0xfe, sizeof(ended)); /* long ago */
	rest = buffer(0);
	left = (int16_t)first_sound(rest);
	failed = left < 0;
	if (left <= 0)
		return;
	last[0] = last[1] = 0;
	anew = 1;
	join(rest, left);
	parts = (uint8_t)((uint32_t)left * PER_SECOND / hz + 1);
	audio_start(hz, 0);
	audio_most = AUDIO_BUFS - 1; /* pump() counts for itself */
	sounds = 1;
	for (uint32_t t = clock_ms(); hungry() && !failed && clock_ms() - t < 60;) /* a head start: a large picture may follow */
		reads();
}

/* ---------- it is kept ---------- */

#define PART 8192        /* bytes at a time: half a page of the player's own storage (nand.c) */
#define CUT (512u << 10) /* a cut does not lose more of the room on the storage than that */
#define MARK 0x70696c63u /* "clip" */
#define CHUNK ((int16_t *)(void *)(shared_buf + VOICE_CODE)) /* where a part is put together */
static struct {
	FIL f;
	const char *dir;  /* its folder; 0 = nothing is being saved */
	uint32_t bytes;   /* of sound in the file */
	uint32_t late;    /* so many samples come out of the voice before the first one of the recording, */
	uint32_t rings;   /* and so many more when that is over */
	uint16_t have;    /* numbers of the next part */
	uint16_t number;  /* 2: "Memo 12 Robot 2.WAV" */
	const char *to, *refused; /* the other folder, if this one has refused it */
	uint8_t stereo;
} out;
static uint16_t kept;     /* the voices that it was saved with, a bit each */
static uint8_t kept_with; /* the last one of them, and its number: */
static uint16_t kept_number;
static const char *kept_in;

static void add(char *to, const char *s) { strcpy(to + strlen(to), s); }

/* "Memo 12 Robot.WAV", and from the second one on with a number */
static void name_it(char *to, int with, int number)
{
	pretty_name(to, 180, TO ? play_name : file_name);
	add(to, " ");
	add(to, with ? tr(voice_name[with]) : "clip");
	if (number > 1) {
		add(to, " ");
		num_str(to + strlen(to), (uint32_t)number);
	}
	add(to, ".WAV");
}

static void draft_path(void)
{
	strcpy(scratch, out.dir);
	add(scratch, "/");
	name_it(scratch + strlen(scratch), clip.voice, out.number);
}

/* What stands before the sound. It fills a part as well, so that all others begin where a page of the storage does, or its half */
static int head(void)
{
	uint32_t *h = (uint32_t *)(void *)CHUNK, each = 2u << out.stereo;
	const uint32_t begin[] = { 0x46464952, out.bytes + PART - 8, 0x45564157,       /* RIFF, size, WAVE */
		0x20746d66, 16, (1u + out.stereo) << 16 | 1, hz, hz * each, 16u << 16 | each, /* fmt: samples, channels; bytes a second and at a time, 16 bits */
		0x4b4e554a, PART - 52, MARK };                                             /* JUNK up to: data, size */
	UINT n;
	memset(h, 0, PART);
	memcpy(h, begin, sizeof(begin));
	h[PART / 4 - 2] = 0x61746164;
	h[PART / 4 - 1] = out.bytes;
	return f_lseek(&out.f, 0) == FR_OK && f_write(&out.f, h, PART, &n) == FR_OK && n == PART;
}

/* A draft in this folder: nobody sees it until it is whole. 1 = it is there */
static int draft(const char *dir)
{
	FRESULT r = FR_EXIST;
	out.dir = dir;
	out.bytes = out.number = out.have = 0;
	f_mkdir(dir); /* it may be there */
	while (r == FR_EXIST && ++out.number < 1000) {
		draft_path();
		r = f_draft(&out.f, scratch);
	}
	return r == FR_OK && head();
}

static void drop_draft(void)
{
	if (!out.dir)
		return;
	f_close(&out.f);
	draft_path();
	f_unlink(scratch);
	out.dir = 0;
}

/* What is there of a part goes into the file */
static int write_part(void)
{
	UINT n, all = out.have * 2u;
	out.have = 0;
	out.bytes += all;
	return f_write(&out.f, CHUNK, all, &n) == FR_OK && n == all && (out.bytes % CUT > PART || f_sync(&out.f) == FR_OK);
}

static int finish(void)
{
	return (!out.have || write_part()) && head() && f_sync(&out.f) == FR_OK && f_show(&out.f) == FR_OK && f_close(&out.f) == FR_OK;
}

/* The end is soft: the last 10 ms, if `after` more samples follow these */
static void soften(int16_t *p, int n, uint32_t after)
{
	uint32_t most = hz / 100;
	for (int i = n; i-- && after < most; after++)
		for (int c = 0; c < 2; c++)
			p[2 * i + c] = (int16_t)(p[2 * i + c] * (int)after / (int)most);
}

/* These go through the voice and into the file. 0 = the storage takes no more */
static int keep(int16_t *p, int n)
{
	int i = 0;
	stopwatch(DECODING); /* not what waits for the storage */
	voice_piece(&voice, p, n);
	stopwatch(DECODING);
	soften(p, n, whole - come + out.rings);
	for (; out.late && i < n; out.late--)
		i++;
	for (; i < n; i++) {
		CHUNK[out.have++] = p[2 * i];
		if (out.stereo)
			CHUNK[out.have++] = p[2 * i + 1];
		if (out.have == PART / 2 && !write_part())
			return 0;
	}
	return 1;
}

enum { GOES_ON, DONE, FULL, UNREAD };
static int a_little_more(void)
{
	int16_t *p = SPARE;
	int n;
	if (over) { /* the voice rings out */
		n = (int)(out.rings < PIECE ? out.rings : PIECE);
		if (!n)
			return finish() ? DONE : FULL;
		memset(p, 0, (size_t)n * 4);
		out.rings -= (uint32_t)n;
	} else {
		if (!song_reads())
			return UNREAD;
		stopwatch(DECODING);
		n = next(p);
		stopwatch(DECODING);
		if (over)
			whole = come;
	}
	return !n || keep(p, n) ? GOES_ON : FULL;
}

/* So many KB it will have, or a little more. 0 = nobody knows */
static int kilobytes(void)
{
	uint32_t secs = TO ? TO - clip.secs : player_total_secs;
	return secs ? (int)((secs + 4) * (hz / 512 + 1)) << out.stereo : 0;
}

/* The folder where there is room for so many; 0 = there is none */
static const char *folder_for(int kb)
{
	const char *dir = place_dir(), *other = other_file(dir);
	int room = dir ? place_room(dir) : 0;
	if (!dir || room < 0 || room > kb)
		return dir;
	return can_write(store_of(other)) && place_room(other) > kb ? other : 0;
}

static const char *full(void)
{
	const char *dir = place_dir();
	return !dir ? no_place() : store_of(dir) == OWN ? "The player is full" : "The card is full";
}

/* The first n samples are there (first_sound()), so it begins. 0 = it does, else why not */
static const char *save_begins(int n)
{
	if (n < 0)
		return no_song();
	out.stereo = clip.voice >= VOICE_ECHO || (!clip.voice && song.channels > 1);
	if (kilobytes() >> 22) /* 4 GB: a WAV file cannot be larger */
		return "Too long";
	const char *dir = out.to ? out.to : folder_for(kilobytes());
	if (!dir)
		return full();
	voice_piece(&voice, SPARE, 0); /* now it is that one */
	out.late = (uint32_t)voice_late(&voice);
	out.rings = out.late + (uint32_t)voice_rings(&voice);
	if (draft(dir) && keep(SPARE, n))
		return 0;
	drop_draft();
	return no_save(dir);
}

static void stop_saving(const char *says)
{
	clip.to &= ~CLIP_SAVES;
	sound(0);
	gather(clip.voice);
	app_say(says);
	app_draw(0, LCD_H);
}

static void save(void)
{
	silence();
	out.to = out.refused = 0;
	clip.to |= CLIP_SAVES;
	starts = BEGINS;
	come = 0;
	gather(VOICE_SAME);
	app_draw(0, LCD_H);
}

/* It has come to an end, one way or the other */
static void saved(int how)
{
	const char *dir = out.dir;
	if (how == DONE) {
		kept |= (uint16_t)(1 << clip.voice);
		kept_with = clip.voice;
		kept_number = out.number;
		kept_in = dir;
		out.dir = 0;
		stop_saving(place_said(store_of(dir), "Saved in Memos"));
		return;
	}
	drop_draft();
	if (how == FULL && !out.refused && (out.to = place_else(dir)) != 0) { /* what one storage refuses the other one may take */
		out.refused = dir;
		starts = BEGINS;
	} else {
		stop_saving(how == FULL ? no_save(dir) : no_song());
	}
}

/* As much as there is time for, before somebody presses a button */
static void saving(void)
{
	uint32_t t = clock_ms();
	int how;
	if (starts) {
		int n = first_sound(SPARE);
		const char *why = n ? save_begins(n) : 0;
		if (why)
			stop_saving(out.refused ? no_save(out.refused) : why);
		return;
	}
	do {
		how = a_little_more();
		player_fill(); /* this makes the processor as fast as it can be (speed.c) */
		wdt_feed();
	} while (how == GOES_ON && clock_ms() - t < 30);
	if (how != GOES_ON)
		saved(how);
}

/* What a cut has left half done: nobody sees it, but it takes up room */
static void tidy(const char *dir)
{
	DIR d;
	FILINFO info;
	FIL f;
	UINT n;
	uint32_t h[12];
	if (f_opendir(&d, dir) != FR_OK)
		return;
	while (f_readdir(&d, &info) == FR_OK && *info.fname) {
		const char *end = info.fname + strlen(info.fname) - 4;
		wdt_feed();
		if ((info.fattrib & (AM_HID | AM_SYS | AM_DIR)) != (AM_HID | AM_SYS) || end < info.fname || !same_name(end, ".WAV"))
			continue;
		if (info.fsize && (!f_found(&d, &f) || f_read(&f, h, sizeof(h), &n) != FR_OK || n < sizeof(h) || h[11] != MARK))
			continue; /* somebody else's */
		path_join(scratch, dir, info.fname);
		f_unlink(scratch);
	}
	f_closedir(&d);
}

/* ---------- the page ---------- */

#define BAR_Y 118

/* two small triangles: up and down */
static void arrows(int x, int y, uint16_t c)
{
	for (int i = 0; i < 4; i++) {
		g_rect(x + 3 - i, y + i, 1 + 2 * i, 1, c);
		g_rect(x + i, y + 7 + i, 7 - 2 * i, 1, c);
	}
}

static int is_kept(void) { return kept >> clip.voice & 1; }

static void bar(void)
{
	const char *name = voice_name[clip.voice];
	FIT(&f_body, name, 68); /* between the check mark and the arrows */
	ui_light(12, BAR_Y, 104, 17);
	if (!SAVES && (have_vol() || silent())) { /* else M and VOL are the volume */
		ui_ways = 2;
		arrows(103, BAR_Y + 3, T->sel_text);
	}
	if (is_kept())
		g_icon(&s_check, 17, BAR_Y + 2, T->sel_text);
	g_text(&f_body, 64 - g_width(&f_body, name) / 2, BAR_Y + 1, name, T->sel_text);
}

static void buttons(void)
{
	FIT(&f_body, "Save", 64);
	if (SAVES)
		ui_button(3, KEY_Y, &k_back, "Stop");
	else if (silent())
		ui_button(3, KEY_Y, &k_play, "Play");
	else if (!is_kept() && (TO || clip.voice))
		ui_button(3, KEY_Y, &k_play, "Save");
}

static void title(void)
{
	char name[80];
	pretty_name(name, sizeof(name), TO ? play_name : file_name);
	if (SAVES)
		ui_status("Saving...", T->dim);
	else
		ui_names(name, T->dim);
}

/* So many of the points are lit, as so much of it is saved */
static int lit(void)
{
	uint32_t all = whole != ENDLESS ? whole : player_total_secs * hz;
	return !SAVES ? -1 : (int)(come / (all / POINTS + 1));
}

static void scene(void)
{
	title();
	if (g_hit(TOP, TALL))
		points(lit());
	if (g_hit(BAR_Y - GLOW, 17 + 2 * GLOW))
		bar();
	if (g_hit(KEY_Y, LCD_H - KEY_Y))
		buttons();
}

static void draw_foot(void) { app_draw(BAR_Y - GLOW, LCD_H); }

/* The next picture, as often as the sound leaves time for it */
static void picture(void)
{
	static uint32_t drawn;
	uint32_t n = 0, now = clock_ms();
	const int16_t *p = sounds ? audio_playing(&n) : 0;
	if (now - drawn < (SAVES && now - gather_t > GATHER ? 200 : 33) || (sounds && audio_n < 2) || (!SAVES && now - hand_t > REST + 2000))
		return; /* while it saves, each picture makes it last longer */
	drawn = picture_t = now;
	listen(p, (int)(n / 4), hz);
	app_draw(TOP, TALL);
}

/* ---------- the buttons ---------- */

static void choose(int d)
{
	clip.voice = (uint8_t)((clip.voice + d + VOICES) % VOICES);
	voice_choose(&voice, clip.voice);
	gather(clip.voice);
	if (silent() && !guard_must_pause()) /* once headphones have been pulled out, only Play lets the speaker sound */
		sound(1);
	draw_foot();
}

static uint8_t to_song; /* it goes on when this is closed */

/* It is a part of a recording that was chosen in a program, not in Music: that program is closed by now */
static int was_listed(void) { return app_row.below.screen == SCREEN_MORE && !strcmp(play_dir + 2 * store_of(play_dir), REC_DIR); }

/* To where it was opened. A song goes on from where the part begins. In the list of recordings the new one is highlighted */
static int leave(void)
{
	if (TO && !(kept && was_listed())) {
		to_song = 1;
	} else {
		app_row.back = 0; /* the menu of that song is gone */
		app_next = NEXT_APPS(APP_RECORDER, -1);
		if (kept) {
			name_it(scratch, kept_with, kept_number);
			strcpy(file_name, scratch);
			strcpy(file_dir, kept_in);
		}
	}
	clip.to = 0;
	return 0;
}

static void play_key(void)
{
	if (silent())
		sound(1);
	else if (is_kept())
		app_say("Saved in Memos");
	else if (!TO && !clip.voice)
		app_say("Choose a voice first");
	else
		save();
	draw_foot();
}

static int key(int k)
{
	if (SAVES) { /* the power menu stands over it, and then it goes on */
		if (k == KEY_BACK) {
			drop_draft();
			stop_saving("Stopped");
		}
		return 1;
	}
	if ((k == KEY_MENU || k == KEY_DOWN) && !silent() && !have_vol()) { /* as on Now playing */
		key_inject = k == KEY_MENU ? KEY_VOLUP : KEY_VOLDN;
		return 1;
	}
	switch (k) {
	case KEY_BACK: return leave();
	case KEY_PLAY: play_key(); break;
	case KEY_NEXT:
	case KEY_DOWN: choose(1); break;
	case KEY_PREV:
	case KEY_MENU: choose(-1); break;
	case KEY_POWER:
		if (!silent()) {
			silence();
			starts = BEGINS; /* once the power menu is left again */
		}
		break;
	}
	return 1;
}

/* Silent: because headphones are gone, or nobody has pressed a button for long and all of it was heard */
static void may_sound(void)
{
	if (starts)
		first_piece();
	int gone = !silent() && guard_must_pause();
	if (!gone && !(sounds && clock_ms() - hand_t > REST && rounds_t - hand_t < 0x80000000u))
		return;
	silence();
	if (gone)
		app_play(0);
	draw_foot();
}

static void tick(void)
{
	guard_poll();
	guard_take_event();
	if (SAVES) {
		saving();
	} else {
		may_sound();
		player_fill(); /* reads() */
	}
	if (failed) {
		app_say(no_song());
		clip.to = 0;
		app_busy = APP_OVER;
		return;
	}
	app_busy = SAVES || !silent(); /* it goes on in the dark. An alarm comes first, and then it is saved from the beginning: open() */
	if (dark)
		return;
	if (sounds && clock_ms() - hand_t < REST)
		app_awake();
	picture();
}

static int open(void)
{
	path_join(song_path, TO ? play_dir : file_dir, TO ? play_name : file_name);
	if (!TO) {
		app_next = NEXT_APPS(APP_RECORDER, -1);
		clip.voice = clip.voice ? clip.voice : VOICE_DEEP;
	}
	if (!load("NOCVOICECOD", shared_buf, VOICE_CODE))
		return 0;
#ifndef SIM
	__asm__ volatile("dsb\n isb");
#endif
	mix_colors();
	shown = clip.voice;
	for (int s = 0; s < STORES; s++)
		if (can_write(s))
			tidy(s == OWN ? "1:" REC_DIR : REC_DIR);
	feed_also = pump;
	fill_also = reads;
	if (SAVES) {
		save();
	} else if (clock_ms() - hand_t < 3000) { /* not after an alarm */
		guard_user_play();
		sound(1);
	}
	return 1;
}

static void close(void)
{
	drop_draft(); /* clip.to says that it was being saved */
	feed_also = fill_also = 0;
	if (app_next && !ringing) /* now comes the list of the Recorder, with this one in the light */
		app_page = PAGE_FILE;
	int gone = guard_must_pause(); /* headphones: then the song waits for Play */
	silence();
	f_close(&song_file);
	if (to_song)
		play_request(play_dir, play_name, clip.pos ? clip.pos : FROM_START, clip.secs);
	if (!to_song || gone)
		guard_off();
}

APP_HEAD app_clip = { APP_MAGIC, open, scene, key, tick, close, 1, 0, 1 };
