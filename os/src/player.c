/* Plays a song: reads the file, has it decoded (codec.h) into rotating buffers, and feeds them to audio_queue(). */
#include <string.h>
#include "player.h"
#include "codec.h"
#include "eq.h"
#include "tempo.h"
#include "places.h"
#include "settings.h"
#include "viz.h"
#include "covers.h"
#include "audio.h"
#include "keys.h"
#include "guard.h"
#include "powermenu.h"
#include "crash.h"
#include "load.h"
#include "fs.h"
#include "library.h"
#include "bits.h"

#define NEAR __attribute__((no_reorder)) /* the variables that are used most lie in front, where short instructions reach them: 56 bytes less */

#ifdef SIM
#define STACK_LEFT() (1 << 30)
#else
extern uint8_t __stack_bottom[];
#define STACK_LEFT() ((int)((uint8_t *)__builtin_frame_address(0) - __stack_bottom))
#endif

EXTRA char player_title[128], player_artist[40];
uint32_t player_secs, player_total_secs, player_pos, player_resume_pos, player_resume_secs;
FIL song_file;
NEAR struct song song;
uint8_t song_in[INBUF + AFTER] LOWBSS_AS("song"); /* behind more_buf */
uint32_t codec_mem[CODEC_MEM / 4] __attribute__((section(".bss.codec_mem"))); /* where: link.ld */
uint32_t codec_more[CODEC_MORE / 4] XTRA;
NOINIT uint8_t shared_buf[SHARED_BUF] __attribute__((aligned(4)));
#define NSHARED (SHARED_BUF / AUDIO_BYTES)
uint8_t more_buf[MORE_BUF + sizeof(song_wide)] LOWBSS_AS("more");
_Static_assert(SHARED_BUF % AUDIO_BYTES == 0 && SHARED_BUF + MORE_BUF == AUDIO_BUFS * AUDIO_BYTES && PIECE * 4 == AUDIO_BYTES, "buffer size");

NEAR static int pcm_i; /* the one to fill next: they take turns */
NEAR static int held;  /* samples that wait there for more: piece() */
/* At another speed tempo.c makes the pieces, and needs two places in a row for itself: the last one and song_wide behind it. But
 * Vorbis and WMA use that: then the last two. The others go on taking turns. */
NEAR static int few;   /* so many are left */
NEAR static int turns; /* so many take turns now: these, or all */
static int16_t *pcm(int i)
{
	return (int16_t *)(i < NSHARED ? shared_buf + i * AUDIO_BYTES : more_buf + (i - NSHARED) * AUDIO_BYTES);
}
/* So many may wait. With all of them a piece is made before there is room for it; where something is held it takes one more */
static void room(void) { audio_most = turns - 1 - (turns == AUDIO_BUFS || held); }
static void turn(void)
{
	pcm_i++;
	if (pcm_i == few && turns > few && set.speed && !held) { /* those behind it are free now, and stay so */
		turns = few;
		tempo_begin(pcm(few));
	}
	if (pcm_i == turns)
		pcm_i = 0;
	room();
}

enum { NO_SONG, MP3, WAV, FLAC, AAC, M4A, VORBIS, WMA, APE, MP2, FILM, RADIO, START, LIGHT };

/* By the end of the name. Its letters are one number here: if there are three, with a 1 in front of them; 2 and more in that place is no ending */
#define E(a, b, c) (1 << 24 | (a) << 16 | (b) << 8 | (c))
static int kind_of(const char *name)
{
	static const uint32_t ends[] = { E('M', 'P', '3'), E('W', 'A', 'V'), 0x464c4143 /* FLAC */, E('A', 'A', 'C'), E('M', '4', 'A'), E('M', '4', 'B'),
		E('M', 'P', '4'), E('O', 'G', 'G'), E('O', 'G', 'A'), E('W', 'M', 'A'), E('A', 'P', 'E'), E('M', 'P', '2'), E('M', 'P', '1'), E('M', 'P', 'A') };
	static const uint8_t kinds[] = { MP3, WAV, FLAC, AAC, M4A, M4A, M4A, VORBIS, VORBIS, WMA, APE, MP2, MP2, MP2 };
	uint32_t end = 2;
	for (uint8_t c; (c = (uint8_t)*name); name++)
		end = c == '.' ? 1 : end >> 25 ? 2 : end << 8 | (c >= 'a' && c <= 'z' ? c - 32u : c);
	for (unsigned i = 0; i < sizeof(kinds); i++)
		if (end == ends[i])
			return kinds[i];
	return NO_SONG;
}

int player_supported(const char *name) { return kind_of(name) != NO_SONG; }

/* Files get wrong names: what most of them begin with, behind the tags with the title, tells for sure. */
static int kind_inside(int named)
{
	uint8_t b[10] = { 0 };
	uint32_t at = 0;
	UINT br;
	for (int tags = 0; tags < 5 && (!tags || !memcmp(b, "ID3", 3)); tags++) {
		if (f_lseek(&song_file, at) != FR_OK || f_read(&song_file, b, sizeof(b), &br) != FR_OK)
			return NO_SONG;
		at += 10 + (b[5] & 0x10 ? 10u : 0) + ((uint32_t)b[6] << 21 | (uint32_t)b[7] << 14 | (uint32_t)b[8] << 7 | b[9]);
	}
	if (f_lseek(&song_file, 0) != FR_OK)
		return NO_SONG;
	if (b[0] == 0xff && b[1] >= 0xe0 && (b[2] & 0xf0) != 0xf0) /* MPEG: the layer, and 0 for AAC */
		return ((const uint8_t[]){ b[1] >= 0xf0 ? AAC : named, MP3, MP2, MP2 })[b[1] >> 1 & 3];
	switch (le32(b)) {
	case TEXT4('R', 'I', 'F', 'F'): return WAV;
	case TEXT4('f', 'L', 'a', 'C'): return FLAC;
	case TEXT4('O', 'g', 'g', 'S'): return VORBIS;
	case TEXT4('M', 'A', 'C', ' '): return APE;
	case 0x75b22630: return WMA;
	}
	return le32(b + 4) == TEXT4('f', 't', 'y', 'p') ? M4A : named;
}

/* The decoders. They share their place in memory (link.ld). */
#ifdef SIM
__attribute__((aligned(4))) uint8_t codec_place[CODEC_PLACE];
#endif
static const char word[][5] __attribute__((nonstring)) = { [MP3] = "MP3  ", [WAV] = "MP2  ", [FLAC] = "FLAC ", [AAC] = "AAC  ", [M4A] = "AAC  ", [VORBIS] = "OGG  ",
	[WMA] = "WMA  ", [APE] = "APE  ", [MP2] = "MP2  ", [FILM] = "FILM ", [RADIO] = "RADIO", [START] = "START", [LIGHT] = "LIGHT" };
static const char *there = word[NO_SONG]; /* at first it is the start's code, but without what is AT_AGAIN: player_start_code() has to read that */
void codec_lend(void) { there = word[NO_SONG]; }

__attribute__((noinline)) static const struct codec *decoder(int kind) /* noinline: tools/test_nand.py calls it */
{
	static const struct codec *const codec[] = { 0, &codec_mp3, &codec_wav, &codec_flac, &codec_aac, &codec_m4a,
		&codec_vorbis, &codec_wma, &codec_ape, &codec_mp2, &codec_mp3, &codec_mp3, &codec_mp3, &codec_mp3 /* these four only say that it is there */ };
	if (kind != NO_SONG && memcmp(there, word[kind], sizeof(word[0]))) {
		char file[] = "NOC     COD";
		memcpy(file + 3, word[kind], sizeof(word[0]));
		there = word[NO_SONG];
		if (!load(file, codec_place, kind == LIGHT ? LIGHT_PLACE : CODEC_PLACE))
			return 0;
		there = word[kind];
	}
	return codec[kind];
}

int player_film(void) { return decoder(FILM) != 0; }
int player_radio(void) { return decoder(RADIO) != 0; }
int player_start_code(void) { return decoder(START) != 0; }
int player_light(void) { return decoder(LIGHT) != 0; }

/* Spectrum: loudness at 24 pitches from 55 Hz to 14.5 kHz (Goertzel filters), on a log scale. The low
 * ones run on every fourth sample, summed, which saves most of the work. */
#define LOWB 13
#define WIN 1152
__attribute__((noinline)) static void bands(uint8_t *lv, const int16_t *s, int n)
{
	static const float co[NBANDS] = { 1.999018f, 1.998405f, 1.997410f, 1.995795f, 1.993174f, 1.988920f, 1.982019f, 1.970831f, 1.952708f, 1.923399f, 1.876116f, 1.800151f, 1.678918f, 1.966597f, 1.945856f, 1.912332f, 1.858301f, 1.771629f, 1.633663f, 1.416830f, 1.083213f, 0.588180f, -0.100851f, -0.950246f };
	float x[WIN], y[WIN / 4];
	for (int i = 0; i < n; i++) { /* mono, faded in and out so notes stay in their own band */
		int w = i < n / 2 ? i : n - i;
		x[i] = (float)((s[2 * i] + s[2 * i + 1]) * w) * (1.0f / WIN);
	}
	for (int i = 0; i < n / 4; i++)
		y[i] = x[4 * i] + x[4 * i + 1] + x[4 * i + 2] + x[4 * i + 3];
	for (int b = 0; b < NBANDS; b++) {
		float p = 0, q = 0, c = co[b];
		const float *v = b < LOWB ? y : x;
		for (int i = 0, m = b < LOWB ? n / 4 : n; i < m; i++) {
			float r = v[i] + c * p - q;
			q = p;
			p = r;
		}
		union { float f; uint32_t u; } e = { p * p + q * q - c * p * q + 1 };
		int l = (int)((e.u >> 15) - (127 << 8)) + b * 50; /* log2 in 1/256ths; treble lifted a little */
		l = (l - 30 * 256) * 255 / (16 * 256);
		lv[b] = (uint8_t)(l < 0 ? 0 : l > 255 ? 255 : l);
	}
}

static uint32_t cur_hz; /* rate of the sound that waits, 0 = there is none */

/* apart from bands(), whose 6 KB of stack are free again while the picture is drawn */
int player_levels(uint8_t lv[NBANDS], const int16_t *s, int frames)
{
	int n = (frames > WIN ? WIN : frames) & ~3;
	if (s && n < 64)
		return 0;
	if (cover_part == A_VIZ)
		return VIZ_PART->hear(lv, s, n);
	viz_wave(s, frames);
	if (s)
		bands(lv, s, n);
	else
		memset(lv, 0, NBANDS);
	return 1;
}

static void levels(struct player_ui *ui, const int16_t *s, int frames)
{
	uint8_t lv[NBANDS];
	if (!dark && ui->on_levels && player_levels(lv, s, frames))
		ui->on_levels(lv, NBANDS);
}

#define SEEK_STEP 5
static int seek_by; /* seconds, collected until the player gets to it */
NEAR static uint32_t seek_from; /* ..from there on: it decodes on meanwhile */
NEAR static int wound;   /* ..while it paused: it goes on at player_secs */

void player_seek(int secs)
{
	if (!seek_by)
		seek_from = player_secs;
	seek_by += secs;
}

void player_go(uint32_t secs)
{
	seek_from = player_secs;
	seek_by = (int)(secs - seek_from);
}

/* where the seek asked for leads, in seconds */
static uint32_t seek_target(void)
{
	int64_t t = (int64_t)(seek_by ? seek_from : player_secs) + seek_by, last = player_total_secs ? (int64_t)player_total_secs - 1 : 0;
	seek_by = 0;
	return (uint32_t)(t < 0 ? 0 : t > last ? last : t);
}

static int other_key(struct player_ui *ui, int k)
{
	switch (k) {
	case KEY_FWD:
		player_seek(SEEK_STEP);
		break;
	case KEY_RWD:
		player_seek(-SEEK_STEP);
		break;
	case KEY_NEXT:
		return PLAYER_NEXT;
	case KEY_PREV:
		return PLAYER_PREV;
	case KEY_BACK:
		return PLAYER_BACK;
	case KEY_MENU:
	case KEY_DOWN:
	case KEY_VOLUP:
	case KEY_VOLDN:
		if (ui->on_key)
			ui->on_key(k);
		break;
	}
	return PLAYER_CONTINUE;
}

/* Winding while paused: seen, and kept if the player goes off, at once; heard with Play. */
__attribute__((noinline)) ONCE static void wind_paused(struct player_ui *ui)
{
	player_secs = seek_target();
	player_pos = 0; /* only the time is known */
	wound = 1;
	audio_drop(); /* nothing more from the old place */
	if (ui->on_progress)
		ui->on_progress((uint32_t)((uint64_t)song.end * player_secs / player_total_secs), song.end);
}

/* Paused: output halted at once (reload-mode DMA would otherwise keep replaying). Only an
 * explicit Play resumes, and only onto an audible route (phones, or a speaker armed by that
 * Play with the jack settled empty). Jack changes while paused never resume anything. */
static int pause_loop(struct player_ui *ui)
{
	audio_halt();
	guard_quiet();
	if (ui->on_pause)
		ui->on_pause(1);
	for (;;) {
		guard_poll();
		guard_take_event();
		int k = keys_poll(), w = ui->on_wake(k);
		if (w == 2)
			return PLAYER_BACK;
		if (w)
			k = KEY_NONE;
		if (k == KEY_PLAY) {
			guard_user_play();
			if (!guard_must_pause())
				break;
		} else if (k == KEY_POWER) {
			powermenu();
			if (ui->on_start)
				ui->on_start();
			if (ui->on_pause)
				ui->on_pause(1);
		} else if (k != KEY_NONE) {
			int r = other_key(ui, k);
			if (r != PLAYER_CONTINUE)
				return r;
		}
		if (seek_by && player_total_secs)
			wind_paused(ui);
		if (ui->on_tick)
			ui->on_tick();
		delay(1);
	}
	if (ui->on_pause)
		ui->on_pause(0);
	audio_resume(cur_hz); /* last: a piece may still wait to be queued */
	return PLAYER_CONTINUE;
}

/* Hold Back: silence first, then the POWER menu; cancel repaints and plays on, unless the jack or the
 * Bluetooth headphones changed meanwhile. */
static int power_key(struct player_ui *ui)
{
	audio_halt();
	guard_quiet();
	powermenu();
	if (ui->on_start)
		ui->on_start(); /* both players' start callbacks just repaint */
	guard_settle(); /* the button that closed the menu may still be held */
	if (guard_must_pause())
		return pause_loop(ui);
	audio_resume(cur_hz);
	return PLAYER_CONTINUE;
}

/* Its page is there. More than 1: for so many pieces less one everything else has waited. But a button that has waited for it since the song before waits
 * for no other one: songs of a second would pass it on for ever */
NEAR static int shown;
enum { PATIENCE = 6 };
static int waits(void) { return key_inject ? PATIENCE : 1; }

/* Less than 80 ms of the song are not decoded yet: with what waits in front of them that is not much more than it takes to draw a page and to open the
 * next song. So that comes first, and hears of the button that is pressed now. But there may be seconds of silence in these few bytes */
static int nearly_over(void) { return song.end - song.pos + song.fill <= 10 * song.kbps && song.samples > song.hz / 3 && shown < PATIENCE; }

/* After each queued buffer: jack guard first, then keys. */
static int after_queue(struct player_ui *ui, int queued)
{
	PHASE(PH_KEYS);
	guard_poll();
	if (queued == -1 || guard_must_pause())
		return pause_loop(ui);
	int k = keys_poll();
	if (!queued && nearly_over()) {
		shown++;
		key_inject = key_inject << 8 | (uint32_t)k;
		return PLAYER_CONTINUE;
	}
	int w = ui->on_wake(k);
	if (k && shown)
		shown = waits();
	if (w == 2)
		return PLAYER_BACK;
	if (w || (k == KEY_NEXT && song.follows && song.samples < song.hz / 3)) /* the last one was still heard when somebody wanted this: here is the next */
		k = KEY_NONE;
	if (queued) /* stuck: set it up again */
		audio_resume(cur_hz);
	if (k == KEY_PLAY)
		return pause_loop(ui);
	if (k == KEY_POWER)
		return power_key(ui);
	return other_key(ui, k);
}

static int guard_hook(void)
{
	guard_poll();
	return guard_must_pause();
}

NEAR static int ahead; /* 1 = no piece is on its way to the queue: player_pump() may add the next. 2 = the song is over, and the next one is not here yet */

/* So far a song is read. Places in it have 32 bits: what lies further on in a longer file is left out. And so is an end that nobody can read (opened()) */
#define LONGEST 0xfff00000
static uint32_t limit;

static FRESULT song_open(const char *path)
{
	FRESULT r = f_open(&song_file, path, FA_READ);
	if (store_again(r, path))
		r = f_open(&song_file, path, FA_READ);
	if (r == FR_OK) /* whoever has missed it meanwhile may count on it again */
		stores |= 1 << store_of(path);
	if (f_size(&song_file) > limit)
		f_size(&song_file) = limit;
	return r;
}

/* After any failure, even that of saving the settings, the card is started anew and open files are lost.
 * Goes on in the same song, after three more tries at one place at most. */
static int reopen(void)
{
	FSIZE_t size = f_size(&song_file);
	if (song.pos != song.failed)
		song.tries = 0;
	song.failed = song.pos;
	while (song.tries++ < 3) {
		FRESULT r = song_open(song.path);
		if (r == FR_OK && f_size(&song_file) == size && f_lseek(&song_file, song.pos) == FR_OK)
			return 1;
		if (r == FR_NOT_READY)
			break;
	}
	return 0;
}

/* Nobody can read that place, but the storage is there: the song goes on a second later. If that is no better, two, four, eight seconds later. If it
 * is over by then, it is over here: what of it is in memory is heard, and the next one follows. */
static int past_hole(void)
{
	uint32_t on = 1u << song.holes++;
	if (song.tries <= 3 || on > 8)
		return 0;
	song.tries = 0;
	if (player_secs + on >= player_total_secs) {
		song.end = song.pos;
		return reopen(); /* for what its decoder looks up in the file */
	}
	ahead = 0;
	audio_stop(); /* what waits is heard: the end of the song before may be among it */
	player_go(player_secs + on);
	return 1;
}

/* What the last pieces of the song have cost: to decode them, in cycles() times the processor's speed, as effort.speed has it; to read them,
 * in cycles(), as a card is no faster with the processor. How many samples that were. And how long all that were ever decoded have taken */
static uint32_t took, waited, gave, busy;

/* Tops song_in up. Whole sectors to an aligned address: the card sends them in one go. Meanwhile
 * player_pump() may take from the front. */
#define FULL (INBUF - 2048)
NEAR static int brim; /* something is about to take long: however little there is room for, and as long as it takes */
static int unread(void)
{
	song.unread += song_file.err != 0; /* else somebody else has failed, and the card was started anew */
	return 0;
}

static int fill_in(void)
{
	if (song.codec->more && !song.codec->more())
		return 0;
	for (;;) {
		uint32_t jump = song.jump, lead = 0;
		if (jump) { /* from the beginning of its sector: that is one command for the card, not two */
			if (jump < song.end) {
				lead = jump & 511;
				if (f_lseek(&song_file, jump - lead) != FR_OK)
					return unread();
			} else {
				jump = song.end; /* the rest of the file is missing */
			}
			song.pos = jump - lead;
			song.at = song.fill = 0;
		}
		if (song.pos >= song.end || song.fill > (brim ? INBUF - 516 : FULL)) {
			song.jump = 0;
			return 1;
		}
		uint32_t to = -song.fill & 3, want = song.pos & 511 ? 512 - (song.pos & 511) : (INBUF - to - song.fill) & ~511u;
		UINT br;
		if (want > song.end - song.pos)
			want = song.end - song.pos;
		memmove(song_in + to, song_in + song.at, song.fill);
		song.at = to;
		uint32_t from = cycles() - busy;
		if (f_read(&song_file, song_in + to + song.fill, want, &br) != FR_OK)
			return unread();
		from = cycles() - busy - from; /* but not what was decoded meanwhile */
		waited += from < 20 * CYCLES_PER_MS ? from : 20 * CYCLES_PER_MS; /* that is slow for a card; more is a pause that it makes now and then */
		song.pos += br;
		if (jump) {
			song.jump = 0;
			song.at = lead < br ? lead : br;
			br -= song.at;
			want -= lead;
		}
		song.fill += br;
		if (br < want)
			song.end = song.pos;
	}
}

static int16_t ended[2] __attribute__((aligned(4))); /* the last sample that was decoded */

/* Another song, or another place in it */
static void afresh(void)
{
	tone_reset();
	turns = AUDIO_BUFS;
	pcm_i = few - 1;
	held = ended[0] = ended[1] = 0;
	turn();
	took = waited = gave = 0;
}

/* A soft bell in the song, struck at a loud moment: there it belongs to the music, which makes way for it by an eighth at first. */
int player_bell;
static void ring(int16_t *p, int n)
{
	for (; player_bell && n; n--, p++)
		if (player_bell < BELL || *p > 9000) {
			int at = (int)((uint32_t)--player_bell * 0x6000000u); /* its pitch */
			*p = (int16_t)(*p + (((at ^ at >> 31) >> 15) - 32768 - *p) * (player_bell >> 8) / 2048);
		}
}

/* Two parts of one recording go over into each other. Elsewhere there may be a step between two songs, or between a song and silence: far larger
 * than those that follow, and that clicks. So what comes begins there where the last one has ended, and comes to itself within a few ms. */
static int away[2]; /* so far what comes now is moved yet: always less */
__attribute__((noinline)) static void join(int16_t *s, int n, int first)
{
	if (first && n > 16) {
		int steps = 1000;
		for (int i = 0; i < 32; i++)
			steps += __builtin_abs(s[i + 2] - s[i]);
		for (int i = 0; i < 2; i++) {
			away[i] = ended[i] - s[i];
			steps -= 4 * __builtin_abs(away[i]);
		}
		if (steps > 0)
			away[0] = away[1] = 0;
	}
	for (int i = 0; i < 2 * n && (away[0] | away[1]); i++) {
		int *d = &away[i & 1];
		s[i] = sat16(s[i] + *d);
		*d = *d * 63 / 64;
	}
	memcpy(ended, s + 2 * n - 2, sizeof(ended));
}

NEAR static int over;  /* 1 = nothing follows the last song but silence, which joins it as a song would. More: that has come, too */
NEAR static int rests; /* and no other song will come */

/* Decodes the next samples into p and counts them: how many, 0 = none there yet. */
static int decode(int16_t *p)
{
	if (over) {
		if (over++ > 1)
			return 0;
		memset(p, 0, DIE_AWAY * 4);
		join(p, DIE_AWAY, 1);
		return DIE_AWAY;
	}
	uint32_t before = song.fill;
	int n = before ? song.codec->frame(p) : 0;
	if (!n && song.fill == before && (before > FULL || song.pos >= song.end)) /* and there will not be more for it */
		song_used(before);
	if (n) /* less than none: it has worked on some that are not ready yet */
		song.bytes += before - song.fill;
	if (n <= 0)
		return 0;
	song.played += (uint32_t)n;
	song.samples += (uint32_t)n;
	if (song.channels == 1)
		for (int i = n - 1; i >= 0; i--)
			p[2 * i] = p[2 * i + 1] = p[i];
	join(p, n, song.samples == (uint32_t)n);
	return n;
}

/* So many samples a second has what was decoded last. Of some songs that is not known before, and where nothing follows a song it is still that one's */
static uint32_t rate(void) { return over ? cur_hz : song.hz; }

/* Where the next samples go, or what comes after them: behind what is held there is no room for a whole piece */
static int16_t *place(int after)
{
	int i = pcm_i + (held != 0) + after;
	return pcm(i < turns ? i : i - turns);
}

#define LEAST_LAST 192 /* samples in the last piece of all: a shorter one may be over before the output is told to go on with silence, and is heard twice */

/* Fills pcm(pcm_i): with how many samples, 0 = none there yet. It decodes once at most: before the next time player_pump()
 * has to look again. */
static int piece(void)
{
	uint32_t from = effort.time[DECODING], before = song.samples;
	/* What lasts less than 20 ms may be over before the next one is in the registers, and would be heard twice. So it waits for more, which goes to
	 * the next place first. If all of that does not fit into one piece, the first is as short as it may be: after a few of them the others
	 * have their places for themselves again. */
	int least = cur_hz < 48000 ? (int)cur_hz / 50 : 960, n = 0;
	int16_t *at = pcm(pcm_i), *to = place(0), *p = turns == AUDIO_BUFS || over ? to : pcm(few + 1);
	stopwatch(DECODING);
	if (held <= least) { /* else that is the next piece. <=: the rate may not be known before */
		if (turns < AUDIO_BUFS)
			n = tempo_piece(to, set.speed, over); /* behind the last song first all that it still has */
		if (!n && (n = decode(p)) && p != to) {
			tempo_feed(n, song.hz);
			n = tempo_piece(to, set.speed, 0);
		}
	}
	if (n) { /* the last ones: they cost the same at any speed then, and the bell sounds as it should */
		tone(to, n, 2, rate());
		ring(to, 2 * n);
	}
	stopwatch(DECODING);
	from = effort.time[DECODING] - from;
	busy += from;
	took += from * effort.speed - took / 64;
	waited -= waited / 64;
	gave += song.samples - before - gave / 64;
	int now = n;
	if (held + n > PIECE) /* of the silence as much as there is room for, as the sound has to come down in it. But nothing may follow its last piece */
		now = !over ? least - held : held > PIECE + LEAST_LAST - n ? PIECE - held : n - LEAST_LAST;
	if (held) {
		memcpy(at + 2 * held, to, (size_t)now * 4);
		memmove(to, to + 2 * now, (size_t)(n - now) * 4);
	}
	n -= now;
	now += held;
	held = n;
	if (now < least && !(rests && over > 1)) {
		held = now;
		now = 0;
		room();
	}
	return now;
}

/* After a song that has come to its end the output goes on: what waits lasts for about a tenth of a second, and the next song joins it. cur_hz says so */
void player_rest(void)
{
	if (cur_hz) {
		ahead = 2;
		rests = 1;
		while (!audio_queue(0, 0) && player_pump())
			;
		ahead = over = rests = 0;
		audio_stop();
		cur_hz = 0;
	}
	guard_quiet();
}

/* Are the processor and the card fast enough for that speed? Something has to be left for the screen and the buttons, and for tempo.c if that
 * does not run yet. What plays already may take a little more, so it does not go to and fro. For a second of sound tempo.c takes as long at any
 * speed: so a slower one saves less than the measure by samples says. */
int player_can(int speed)
{
	uint32_t known = gave << song.halved; /* so many samples of the file, as its work is that for all of them */
	if (known < 6 * PIECE)
		return 1;
	uint32_t half = song.hz / 8 * (uint32_t)(4 + speed); /* a second; so many of its samples */
	uint32_t work = took / gave * half, most = effort.most, percent = set.speed ? 94u - 4u * (uint32_t)__builtin_abs(set.speed - speed) : 84;
	uint32_t reading = known < 32 * PIECE ? 0 : waited / gave * half; /* at first a single pause of the card would count for too much */
	if (most > MHZ_144 && work < CYCLES_PER_MS * 1125) /* less than 3/4 of 144 MHz: it gets no more then (speed.c) */
		most = MHZ_144;
	return work + reading * most < CYCLES_PER_MS * 5 * percent * most;
}

static void count(void)
{
	uint32_t s = song.base + song.played / cur_hz;
	if (s != player_secs && !song.exact && song.samples > 100 * PIECE) /* by the average so far */
		player_total_secs = (uint32_t)((uint64_t)(song.end - song.start) * song.samples / song.bytes / cur_hz);
	player_secs = s;
	player_pos = song.pos - song.fill;
}

/* Run by audio_pump() when the queue has room, so in every wait, card transfers included: hence no
 * file access, only what is in memory. Anything unusual is left to the player itself. Between two songs it is run when the last piece has
 * begun and the next song is still not here: then the sound falls into silence, and that song will join this. */
int player_pump(void)
{
	uint32_t phase = REC->phase, before = song.fill;
	int16_t *begun = 0;
	int n, was = ahead, stack = TONE_STACK;
	if (was == 1) {
		if (speed_too_low() || !song.codec->whole())
			return 0;
		if (stack < song.codec->stack)
			stack = song.codec->stack;
	}
	if (!was || STACK_LEFT() < stack)
		return 0;
	over |= was >> 1;
	ahead = 0;
	PHASE(PH_DECODE);
	if (over == 1 && audio_n < 2 && turns == AUDIO_BUFS) { /* the next song may have begun: behind the silence its decoder has to find what it has made */
		begun = place(1);
		memcpy(begun, place(0), AUDIO_BYTES);
	}
	if ((n = piece())) {
		count();
		audio_queue(pcm(pcm_i), (uint32_t)n * 4);
		turn();
		if (begun)
			memmove(place(0), begun, AUDIO_BYTES);
	} else if (!song.fill && song.pos >= song.end && (!song.jump || song.jump >= song.end)) { /* that was all. But play_file() may be busy for long */
		audio_ending = 1;
		was = 2;
	}
	PHASE(phase);
	ahead = was;
	return n || song.fill < before || over == 1; /* the silence comes next */
}

void (*fill_also)(void);

/* For long work outside FatFs: reads on, and has the queue filled, until neither has room. That never happens if the song needs more than the
 * processor can do; and at a speed that is too high, the sooner this ends the sooner it goes down (set_speed() in shell/playing.c). What it reads may
 * lead here again (disk_watch), in the middle of fill_in(): that does nothing. */
static uint32_t filled; /* then it was the last time */
uint8_t player_within;
void player_fill(void)
{
	uint32_t before, from = cycles();
	if (player_within)
		return;
	player_within = 1;
	speed_look();
	if (fill_also)
		fill_also();
	do {
		if (ahead != 1 || !fill_in()) /* the player meets a failure again */
			break;
		speed_look();
		before = song.fill;
		wdt_feed();
	} while (song.fill < before && cycles() - from < 300 * CYCLES_PER_MS && (brim || !set.speed || player_can(set.speed)));
	filled = cycles();
	if (filled - from > 299 * CYCLES_PER_MS)
		song.late = 1;
	player_within = 0;
}

/* With what goes on beside it, the song may seem too much for the processor and the card (player_can()), but all it needs is a pause in that. */
static void brimful(void)
{
	brim = !song.late;
	player_fill();
	brim = 0;
}

/* A song that reads on takes from a folder what of it is in memory already: its sector, and those that came along with that (diskio.c). If it
 * did so at each name, both would need the card many times as often, and a slow one has no time for that. */
void player_turn(void)
{
	if (cycles() - filled > 16 * CYCLES_PER_MS)
		brimful();
}

uint32_t player_needs(void)
{
	unsigned times = set.speed ? AUDIO_BUFS + 1u - few : 1; /* faster, and less of it is ready */
	return ahead ? (uint32_t)((uint64_t)song.bytes * song.hz * times / (song.samples + 1)) + 1 : 0;
}

void song_first(FATFS *fs)
{
	f_unload(fs);
	brimful();
}

/* A file that grows is written in up to six places for each piece, and some cards take longer for those than the sound in memory lasts. So
 * this goes sector by sector, what FatFs still holds is written at once, and before each the song reads as much as there is room for. */
FRESULT write_well(FIL *f, const void *from, UINT bytes, UINT *done)
{
	FRESULT r = FR_OK;
	UINT n = 0, now;
	for (*done = 0; f->obj.fs; *done += n) {
		song_first(f->obj.fs);
		if (r == FR_OK && *done < bytes)
			f_ahead(f, song_first);
		now = f->obj.fs->ssize - (UINT)f_tell(f) % f->obj.fs->ssize;
		if (now > bytes - *done)
			now = bytes - *done;
		if (!now || r != FR_OK)
			break;
		r = f_write(f, (const char *)from + *done, now, &n);
		if (r == FR_OK && n < now)
			r = FR_DENIED; /* it is full */
	}
	return r;
}

/* The song lets go of the sound output, for good: the player is about to go off. */
void player_end(void)
{
	ahead = 0;
	audio_set_wait_hook(0);
}

/* Its page */
static void show(struct player_ui *ui)
{
	if (shown)
		return;
	shown = waits();
	if (ui->on_start)
		ui->on_start();
}

/* Queues the filled buffer, shows it, sees to the keys. */
static int play_pcm(struct player_ui *ui, uint32_t frames, uint32_t total)
{
	const int16_t *p = pcm(pcm_i);
	turn();
	if (!shown && song.hz < 28800 && audio_most > 3) /* its name is not to be there long before it is heard: two pieces are a tenth of a second then */
		audio_most = 3;
	for (;;) {
		PHASE(PH_QUEUE);
		int e = audio_queue(p, frames * 4);
		if (!e && !song.samples) { /* only what the one before has left. Nothing is drawn before the first of this one is there: player_pump() cannot begin it */
			ahead = 2;
			return PLAYER_CONTINUE;
		}
		ahead = !e;
		audio_ending = 0;
		if (!e && !shown && audio_n < 3 && song.samples < 6 * PIECE) /* it has come late: first some more of it, as to draw takes as long as three pieces */
			return PLAYER_CONTINUE;
		show(ui);
		if (!e && !nearly_over()) {
			uint32_t bytes;
			const int16_t *now = audio_playing(&bytes);
			PHASE(PH_DRAW);
			levels(ui, now, (int)(bytes / 4));
			if (ui->on_progress)
				ui->on_progress(player_pos, total);
		}
		int r = after_queue(ui, e);
		if (!e || r != PLAYER_CONTINUE)
			return r;
	}
}

/* All of it is in memory, and player_pump() can go on with that, whatever happens now */
static int all_read(struct player_ui *ui)
{
	if (!shown || ahead != 1 || audio_n < 2 || song.pos < song.end || song.jump)
		return 0;
	if (ui->on_read)
		ui->on_read();
	return 1;
}

/* Its decoder finds out what it is and how long. Many look at its end for that. If something there cannot be read it tries once more, as a card may
 * only have lost its contact for a moment. After that the file ends before that place. One in the first half is left alone, if the decoder can do
 * without it; if not, play_it() tries all of it once more. */
static int opened(const char *path, int kind)
{
	for (int tries = 0; tries < 8; tries++) {
		memset(&song, 0, sizeof(song));
		song.follows = cur_hz != 0;
		song.path = path;
		if (!(song.codec = decoder(kind)))
			return kind == NO_SONG ? PLAYER_ERROR : PLAYER_UNREAD;
		int ok = song.codec->open();
		uint32_t at = (uint32_t)f_tell(&song_file), behind = at >= f_size(&song_file) / 2;
		if (f_lseek(&song_file, 0) == FR_OK)
			return ok ? PLAYER_DONE : PLAYER_ERROR;
		if (tries && behind)
			limit = (at - 1) & ~16383u; /* the built-in storage has pages of that size */
		if (!(ok | behind) || song_open(path) != FR_OK)
			break;
		if (tries && !behind)
			return PLAYER_DONE;
	}
	return PLAYER_ERROR;
}

/* What play_file() has to know of its song from one turn to the next */
struct heard {
	uint32_t junk; /* so many bytes since its last sample */
	uint32_t told; /* when the screen and the buttons had their turn last */
	int read;      /* all_read() has said so */
	int silent;    /* the one before has fallen into silence: it is too late to join that */
};

/* Where it begins: with its first sample, or where somebody has left it */
static void from_where(void)
{
	place_recall();
	song.pos = song.start;
	if (song.codec->by_time) {
		if (player_resume_secs && player_resume_secs == player_total_secs) /* its last moment: then its last second once more, but not all of it */
			player_resume_secs--;
		if (player_resume_secs && player_resume_secs < player_total_secs) {
			song.base = player_resume_secs;
			song.pos = song.codec->find(player_resume_secs);
		}
	} else if (player_resume_pos > song.start && player_resume_pos < song.end) {
		song.pos = player_resume_pos;
		song.base = player_resume_secs;
	} else if (!player_resume_pos) {
		player_go(player_resume_secs); /* only the time is known */
	}
}

/* Opens it. If it has the same rate and begins at its beginning, it joins the song before; else that one is heard to its end first. */
static int begins(const char *path, struct heard *h)
{
	int kind = kind_inside(kind_of(path)), room = AUDIO_BUFS - 1 - (kind == VORBIS || kind == WMA), r;
	if (turns < AUDIO_BUFS && (!set.speed || few != room))
		player_rest(); /* before that one's decoder takes the place */
	few = room;
	shown = 0;
	effort.time[DECODING] = effort.sound = 0;
	if ((r = opened(path, kind)) != PLAYER_DONE)
		return r;
	from_where();
	if (!cur_hz || song.hz != cur_hz || song.base || seek_by) {
		player_rest();
		guard_settle();
		guard_take_event(); /* only changes during this sound count */
		afresh();
		if (song.hz) /* else its first samples tell */
			audio_start(cur_hz = song.hz, song.base != 0);
	}
	if (f_lseek(&song_file, song.pos) != FR_OK)
		return PLAYER_ERROR;
	h->told = clock_ms(); /* not before: to open it may take a while, and its first piece is next. Nothing is to be drawn in between */
	return PLAYER_DONE;
}

/* To the place somebody has asked for; 0 = the card is gone */
static int jumps(struct heard *h)
{
	uint32_t t = seek_target();
	int ready;
	ahead = wound = h->read = 0; /* nothing more from the old place */
	audio_start(cur_hz, 1);
	afresh();
	song.at = song.fill = song.played = h->junk = 0;
	song.base = player_secs = t;
	do { /* again, if the card failed meanwhile or before */
		song.pos = song.codec->find(t);
		if (t && t == player_resume_secs && player_resume_pos && !song.codec->by_time)
			song.pos = player_resume_pos; /* known exactly */
	} while (!(ready = f_lseek(&song_file, song.pos) == FR_OK) && reopen());
	return ready;
}

#define JUNK_MAX (2u << 20) /* give up after this much without a single sample */

/* So many bytes of it are used up, and there is no sample yet */
static int nothing_yet(struct player_ui *ui, struct heard *h, uint32_t used)
{
	wdt_feed();
	h->junk += used;
	if (h->junk > JUNK_MAX)
		return PLAYER_DONE;
	/* Stay usable meanwhile. But while a program works here, nobody adds to the queue: so not before that has run out, which
	 * takes 576 ms at most. */
	uint32_t left;
	audio_playing(&left);
	if (clock_ms() - h->told <= (left ? 600 : 100))
		return PLAYER_CONTINUE;
	if (ui->on_progress)
		ui->on_progress(song.pos - song.fill, song.end);
	int r = after_queue(ui, 0);
	h->told = clock_ms();
	return r;
}

/* Here are samples, made of so many bytes. The output gets ready for them, and the page is shown in time. 0 = they are not to be heard */
static int welcome(struct player_ui *ui, struct heard *h, int samples, uint32_t used)
{
	uint32_t left;
	h->junk = song.holes = 0;
	if (song.hz != cur_hz || h->silent) { /* too late to join: it begins as the first song does, with two pieces at once */
		audio_stop();
		audio_start(cur_hz = song.hz, !shown && song.base);
		if (shown) { /* files joined together; or else one that begins with rubbish */
			song.base = player_secs;
			song.played = song.samples = (uint32_t)samples;
			song.bytes = used;
		}
	}
	if (!shown) {
		if (!song.exact && song.kbps)
			player_total_secs = (song.end - song.start) / (song.kbps * 125);
		if (seek_by && player_total_secs) {
			show(ui);
			return 0; /* there at once, without a sound from the beginning */
		}
	}
	audio_playing(&left);
	/* A hard song needs all the time there is as soon as it is heard. Any other is shown when its first piece waits: drawing takes as long as some */
	if (!left && !h->silent)
		show(ui);
	h->silent = 0;
	return 1;
}

/* One turn: reads, makes a piece, queues it, and sees to the screen and the buttons. PLAYER_CONTINUE = there is more to come */
static int plays_on(struct player_ui *ui, struct heard *h)
{
	int ready = 1, r, was, samples;
	if ((seek_by || wound) && shown && player_total_secs)
		ready = jumps(h);
	wdt_feed(); /* what was drawn may have taken long */
	PHASE(PH_READ);
	while (ready && !(ready = fill_in()))
		ready = reopen();
	if (!ready)
		return shown && past_hole() ? PLAYER_CONTINUE : PLAYER_ERROR;
	if (song.end - song.pos < 125 * song.kbps && effort.most > MHZ_96) /* its last second: what is drawn now, and the next song, have to be there in time */
		effort.need = MHZ_144;
	speed_look(); /* before the next piece, and after what has been decoded while it was reading */
	h->read = h->read || all_read(ui);
	was = ahead;
	ahead = 0;
	if (over && !song.fill) /* player_pump() has met its end already */
		return PLAYER_DONE;
	h->silent |= over > 1;
	over = 0;
	PHASE(PH_QUEUE);
	if ((held || turns < AUDIO_BUFS) && (r = audio_queue(0, 0))) { /* until there is room, all the others are in use */
		show(ui);
		return after_queue(ui, r);
	}
	uint32_t before = song.fill;
	PHASE(PH_DECODE);
	if (!(samples = piece())) {
		if (!before)
			return PLAYER_DONE; /* that was all */
		/* The end of the one before is still to be heard. But the next piece of this one is not for player_pump(): with it the buttons are asked for.
		 * And if the first samples of this one wait already, it is too late for silence between the two. Once is enough, too */
		ahead = song.samples || h->silent ? 0 : was & 2;
		return nothing_yet(ui, h, before - song.fill);
	}
	if (!welcome(ui, h, samples, before - song.fill))
		return PLAYER_CONTINUE;
	count();
	r = play_pcm(ui, (uint32_t)samples, song.end);
	h->told = clock_ms();
	return r;
}

static int play_file(struct player_ui *ui, const char *path)
{
	struct heard h = { 0 };
	int r = begins(path, &h);
	if (r != PLAYER_DONE)
		return r;
	while ((r = plays_on(ui, &h)) == PLAYER_CONTINUE)
		;
	ahead = 0;
	if (r == PLAYER_DONE && !song.samples)
		r = PLAYER_ERROR;
	if (r == PLAYER_DONE) { /* if it is too short for a piece it will be heard together with what comes next */
		if (!cur_hz) /* and nobody has told the output its rate */
			audio_start(cur_hz = song.hz, song.base != 0);
		audio_ending = 1;
		ahead = 2;
		if (!shown) { /* over before it was anybody's turn, and many like it may follow */
			show(ui);
			if ((r = after_queue(ui, 0)) == PLAYER_CONTINUE)
				return PLAYER_DONE;
		}
	}
	if (r != PLAYER_DONE && r != PLAYER_ERROR) { /* somebody wants something else now. But nobody has to miss the end of the song before because this one is damaged */
		ahead = over = cur_hz = 0;
		audio_drop();
	}
	return r;
}

/* ---------- a song for a program that is alone (codec.h) ---------- */

int song_begins(const char *path)
{
	memset(&song, 0, sizeof(song));
	limit = LONGEST;
	if (song_open(path) != FR_OK)
		return 0;
	int kind = kind_inside(kind_of(path));
	few = AUDIO_BUFS - 1 - (kind == VORBIS || kind == WMA);
	held = ended[0] = ended[1] = 0;
	song.path = path;
	return (song.codec = decoder(kind)) && song.codec->open() ? few : 0;
}

int song_reads(void)
{
	int ready;
	while (!(ready = fill_in()) && reopen())
		;
	return ready;
}

int song_decodes(int16_t *to) { return decode(to); }

int player_play(const char *path, struct player_ui *ui)
{
	int r = PLAYER_ERROR;
	player_title[0] = player_artist[0] = 0;
	player_secs = player_total_secs = player_pos = 0;
	PHASE(PH_READ);
	limit = LONGEST;
	if (song_open(path) == FR_OK) {
		seek_by = wound = 0;
		audio_set_wait_hook(guard_hook);
		r = play_file(ui, path);
		audio_set_wait_hook(0);
		f_close(&song_file);
	}
	if (r != PLAYER_DONE)
		player_rest();
	PHASE(PH_UI);
	return r;
}
