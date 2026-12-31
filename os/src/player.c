/* Plays a song: reads the file, has it decoded (codec.h) into rotating buffers, and feeds them to audio_queue(). */
#include <string.h>
#include "player.h"
#include "codec.h"
#include "eq.h"
#include "viz.h"
#include "audio.h"
#include "keys.h"
#include "guard.h"
#include "powermenu.h"
#include "crash.h"
#include "load.h"
#include "fs.h"

#ifdef SIM
#define STACK_LEFT() (1 << 30)
#else
extern uint8_t __stack_bottom[];
#define STACK_LEFT() ((int)((uint8_t *)__builtin_frame_address(0) - __stack_bottom))
#endif

char player_title[128], player_artist[40];
uint32_t player_secs, player_total_secs, player_pos, player_resume_pos, player_resume_secs;
FIL song_file;
struct song song;
uint8_t song_in[INBUF + AFTER] LOWBSS_AS("song"); /* behind more_buf */
uint32_t codec_mem[CODEC_MEM / 4] __attribute__((section(".bss.codec_mem"))); /* where: link.ld */
uint32_t codec_more[CODEC_MORE / 4] XTRA;
NOINIT uint8_t shared_buf[SHARED_BUF] __attribute__((aligned(4)));
#define NSHARED (SHARED_BUF / AUDIO_BYTES)
uint8_t more_buf[MORE_BUF] LOWBSS_AS("more");
_Static_assert(SHARED_BUF % AUDIO_BYTES == 0 && SHARED_BUF + MORE_BUF == AUDIO_BUFS * AUDIO_BYTES && PIECE * 4 == AUDIO_BYTES, "buffer size");

static int pcm_i;
int16_t song_wide[2 * PIECE];   /* a song with a very high rate, before that is halved */
static int have;                /* samples of it that are in pcm() already */
static int16_t *pcm(void) /* the buffer to fill next */
{
	return (int16_t *)(pcm_i < NSHARED ? shared_buf + pcm_i * AUDIO_BYTES : more_buf + (pcm_i - NSHARED) * AUDIO_BYTES);
}

enum { NO_SONG, MP3, WAV, FLAC, AAC, M4A, VORBIS, WMA, APE, MP2, FILM, RADIO, START };

/* by the end of the name */
static int kind_of(const char *name)
{
	static const struct { char ext[7], kind; } kinds[] = {
		{ ".MP3", MP3 }, { ".WAV", WAV }, { ".FLAC", FLAC }, { ".AAC", AAC }, { ".M4A", M4A }, { ".M4B", M4A }, { ".MP4", M4A },
		{ ".OGG", VORBIS }, { ".OGA", VORBIS }, { ".WMA", WMA }, { ".APE", APE }, { ".MP2", MP2 }, { ".MP1", MP2 },
		{ ".MPA", MP2 },
	};
	const char *dot = "";
	for (; *name; name++)
		if (*name == '.')
			dot = name;
	for (unsigned i = 0; i < sizeof(kinds) / sizeof(kinds[0]); i++) {
		int n = 0;
		while (dot[n] && (dot[n] >= 'a' && dot[n] <= 'z' ? dot[n] - 32 : dot[n]) == kinds[i].ext[n])
			n++;
		if (!dot[n] && !kinds[i].ext[n])
			return kinds[i].kind;
	}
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
	return !memcmp(b, "RIFF", 4) ? WAV : !memcmp(b, "fLaC", 4) ? FLAC : !memcmp(b + 4, "ftyp", 4) ? M4A : !memcmp(b, "OggS", 4) ? VORBIS :
		!memcmp(b, "MAC ", 4) ? APE : !memcmp(b, "\x30\x26\xb2\x75\x8e\x66\xcf\x11", 8) ? WMA : named;
}

/* The decoders. They share their place in memory (link.ld). */
#ifdef SIM
__attribute__((aligned(4))) uint8_t codec_place[CODEC_PLACE];
#endif
static const char word[][5] __attribute__((nonstring)) = { [MP3] = "MP3  ", [WAV] = "MP2  ", [FLAC] = "FLAC ", [AAC] = "AAC  ", [M4A] = "AAC  ", [VORBIS] = "OGG  ",
	[WMA] = "WMA  ", [APE] = "APE  ", [MP2] = "MP2  ", [FILM] = "FILM ", [RADIO] = "RADIO", [START] = "START" };
static const char *there = word[START];
void codec_lend(void) { there = word[NO_SONG]; }

__attribute__((noinline)) static const struct codec *decoder(int kind) /* noinline: tools/test_nand.py calls it */
{
	static const struct codec *const codec[] = { 0, &codec_mp3, &codec_wav, &codec_flac, &codec_aac, &codec_m4a,
		&codec_vorbis, &codec_wma, &codec_ape, &codec_mp2, &codec_mp3, &codec_mp3, &codec_mp3 /* these three only say that it is there */ };
	if (kind != NO_SONG && memcmp(there, word[kind], sizeof(word[0]))) {
		char file[] = "NOC     COD";
		memcpy(file + 3, word[kind], sizeof(word[0]));
		there = word[NO_SONG];
		if (!load(file, codec_place, CODEC_PLACE))
			return 0;
		there = word[kind];
	}
	return codec[kind];
}

int player_film(void) { return decoder(FILM) != 0; }
int player_radio(void) { return decoder(RADIO) != 0; }
int player_start_code(void) { return decoder(START) != 0; }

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

/* apart from bands(), whose 6 KB of stack are free again while the picture is drawn */
int player_levels(uint8_t lv[NBANDS], const int16_t *s, int frames)
{
	int n = (frames > WIN ? WIN : frames) & ~3;
	if (s && n < 64)
		return 0;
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
static int wound;   /* ..while it paused: it goes on at player_secs */
void player_seek(int secs) { seek_by += secs; }

static uint32_t cur_hz; /* rate of the playing track */

/* Above 64 kHz it is halved: the queue lasts as long as for other songs then, and Bluetooth gets a rate it knows. */
static int fast(uint32_t hz) { return hz > 64000; }
static uint32_t out_hz(void) { return cur_hz >> fast(cur_hz); }

/* where the seek asked for leads, in seconds */
static uint32_t seek_target(void)
{
	int64_t t = (int64_t)player_secs + seek_by, last = player_total_secs ? (int64_t)player_total_secs - 1 : 0;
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
				ui->on_start(cur_hz, 0, 0);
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
	audio_resume(out_hz()); /* last: a piece may still wait to be queued */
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
		ui->on_start(cur_hz, 0, 0); /* both players' start callbacks just repaint */
	guard_settle(); /* the button that closed the menu may still be held */
	if (guard_must_pause())
		return pause_loop(ui);
	audio_resume(out_hz());
	return PLAYER_CONTINUE;
}

/* After each queued buffer: jack guard first, then keys. */
static int after_queue(struct player_ui *ui, int queued)
{
	PHASE(PH_KEYS);
	guard_poll();
	if (queued == -1 || guard_must_pause())
		return pause_loop(ui);
	int k = keys_poll(), w = ui->on_wake(k);
	if (w == 2)
		return PLAYER_BACK;
	if (w)
		k = KEY_NONE;
	if (queued) /* stuck: set it up again */
		audio_resume(out_hz());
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

static int ahead; /* no piece is on its way to the queue: player_pump() may add the next */

/* Places in a song have 32 bits: what lies further on in a longer file is left out. */
static FRESULT song_open(const char *path)
{
	FRESULT r = f_open(&song_file, path, FA_READ);
	if (f_size(&song_file) > 0xfff00000)
		f_size(&song_file) = 0xfff00000;
	return r;
}

/* After any failure, even that of saving the settings, the card is started anew and open files are lost.
 * Goes on in the same song, after three more tries at one place at most. If there is no card, it may be a jolt that has moved it: then it
 * is back within a moment. */
static int reopen(void)
{
	FSIZE_t size = f_size(&song_file);
	if (song.pos != song.failed)
		song.tries = 0;
	song.failed = song.pos;
	while (song.tries++ < 3) {
		uint32_t t = clock_ms();
		FRESULT r;
		while ((r = song_open(song.path)) == FR_NOT_READY && clock_ms() - t < 600)
			delay(20);
		if (r == FR_OK && f_size(&song_file) == size && f_lseek(&song_file, song.pos) == FR_OK)
			return 1;
		if (r == FR_NOT_READY)
			break;
	}
	return 0;
}

/* Tops song_in up. Whole sectors to an aligned address: the card sends them in one go. Meanwhile
 * player_pump() may take from the front. */
#define FULL (INBUF - 2048)
static int brim; /* however little there is room for: something is about to take long */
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
					return 0;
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
		if (f_read(&song_file, song_in + to + song.fill, want, &br) != FR_OK)
			return 0;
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

/* Decodes the next samples into pcm() and counts them: how many, 0 = none there yet. */
static int decode_next(void)
{
	int half = fast(song.hz), over;
	int16_t *p = pcm();
	uint32_t before = song.fill;
	int n = before ? song.codec->frame(half ? song_wide : p) : 0;
	if (!n && song.fill == before && (before > FULL || song.pos >= song.end)) /* and there will not be more for it */
		song_used(before);
	over = !song.fill && song.pos >= song.end;
	if (n > 0) {
		song.played += (uint32_t)n;
		song.samples += (uint32_t)n;
		song.bytes += before - song.fill;
	} else if (!have || !over) {
		return 0;
	}
	if (half) {
		have += halve(p + have * (int)song.channels, song_wide, n > 0 ? n : 0, song.channels);
		if (!have || (have <= PIECE / 2 && !over)) /* one last sample alone makes none; or another half fits */
			return 0;
		n = have;
		have = 0;
	}
	tone(p, n, song.channels, song.hz >> half);
	ring(p, n * (int)song.channels);
	if (song.channels == 1)
		for (int i = n - 1; i >= 0; i--)
			p[2 * i] = p[2 * i + 1] = p[i];
	return n;
}

__attribute__((noinline)) static int decode(void)
{
	stopwatch(DECODING);
	int n = decode_next();
	stopwatch(DECODING);
	return n;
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
 * file access, only what is in memory. Anything unusual is left to the player itself. */
int player_pump(void)
{
	uint32_t phase = REC->phase, before = song.fill;
	int n;
	if (!ahead || speed_too_low() || STACK_LEFT() < (song.codec->stack > TONE_STACK ? song.codec->stack : TONE_STACK) || !song.codec->whole())
		return 0;
	ahead = 0;
	PHASE(PH_DECODE);
	if ((n = decode())) {
		count();
		audio_queue(pcm(), (uint32_t)n * 4);
		pcm_i = (pcm_i + 1) % AUDIO_BUFS;
	}
	PHASE(phase);
	ahead = 1;
	return n || song.fill < before;
}

void (*fill_also)(void);

/* For long work outside FatFs: reads on, and has the queue filled, until neither has room. What it reads may lead
 * here again (disk_watch), in the middle of fill_in(): that does nothing. */
void player_fill(void)
{
	static uint8_t within;
	uint32_t before;
	if (within)
		return;
	within = 1;
	speed_look();
	if (fill_also)
		fill_also();
	do {
		if (!ahead || !fill_in()) /* the player meets a failure again */
			break;
		speed_look();
		before = song.fill;
		wdt_feed();
	} while (song.fill < before);
	within = 0;
}

uint32_t player_needs(void) { return ahead ? (uint32_t)((uint64_t)song.bytes * song.hz / (song.samples + 1)) + 1 : 0; }

/* A file that grows is written in up to four places for each piece, and some cards take longer for those than the sound in memory lasts. So
 * this goes sector by sector, what FatFs still holds is written at once, and before each the song reads as much as there is room for. */
FRESULT write_well(FIL *f, const void *from, UINT bytes, UINT *done)
{
	FRESULT r = FR_OK;
	UINT n = 0, now;
	for (*done = 0; f->obj.fs; *done += n) {
		f_unload(f->obj.fs);
		brim = 1;
		player_fill();
		brim = 0;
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

/* Queues the filled buffer, shows it, sees to the keys. */
static int play_pcm(struct player_ui *ui, uint32_t frames, uint32_t total)
{
	const int16_t *p = pcm();
	pcm_i = (pcm_i + 1) % AUDIO_BUFS;
	for (;;) {
		PHASE(PH_QUEUE);
		int e = audio_queue(p, frames * 4);
		if (!e) {
			ahead = 1;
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

#define JUNK_MAX (2u << 20) /* give up after this much without a single sample */

static int play_file(struct player_ui *ui, const char *path)
{
	uint32_t junk = 0, told = clock_ms();
	int started = 0, r = PLAYER_DONE, samples, ready, kind = kind_inside(kind_of(path));

	memset(&song, 0, sizeof(song));
	tone_reset();
	effort.time[DECODING] = effort.sound = 0;
	have = 0;
	song.path = path;
	if (!(song.codec = decoder(kind)))
		return kind == NO_SONG ? PLAYER_ERROR : PLAYER_UNREAD;
	if (!song.codec->open())
		return PLAYER_ERROR;
	song.pos = song.start;
	if (song.codec->by_time) {
		if (player_resume_secs && player_resume_secs < player_total_secs) {
			song.base = player_resume_secs;
			song.pos = song.codec->find(player_resume_secs);
		}
	} else if (player_resume_pos > song.start && player_resume_pos < song.end) {
		song.pos = player_resume_pos;
		song.base = player_resume_secs;
	} else if (!player_resume_pos) {
		seek_by = (int)player_resume_secs; /* only the time is known */
	}
	if (f_lseek(&song_file, song.pos) != FR_OK)
		return PLAYER_ERROR;
	for (;;) {
		if ((seek_by || wound) && started && player_total_secs) {
			uint32_t t = seek_target();
			ahead = wound = 0; /* nothing more from the old place */
			audio_start(out_hz(), 1);
			tone_reset();
			song.at = song.fill = song.played = junk = 0;
			have = 0;
			song.base = player_secs = t;
			do /* again, if the card failed meanwhile or before */
				song.pos = song.codec->find(t);
			while (!(ready = f_lseek(&song_file, song.pos) == FR_OK) && reopen());
			if (!ready) {
				r = PLAYER_ERROR;
				break;
			}
		}
		wdt_feed(); /* what was drawn may have taken long */
		PHASE(PH_READ);
		while (!(ready = fill_in()) && reopen())
			;
		if (!ready) {
			r = PLAYER_ERROR;
			break;
		}
		if (!song.fill && !have)
			break;
		speed_look(); /* before the next piece, and after what has been decoded while it was reading */
		ahead = 0;
		uint32_t before = song.fill;
		PHASE(PH_DECODE);
		if (!(samples = decode())) {
			wdt_feed();
			junk += before - song.fill;
			if (junk > JUNK_MAX)
				break;
			/* Stay usable meanwhile. But while a program works here, nobody adds to the queue: so not before that has run out, which
			 * takes 576 ms at most. At 96 kHz every other time is without a sound, and nothing is wrong with the song. */
			uint32_t left;
			audio_playing(&left);
			if (clock_ms() - told > (left ? 600 : 100)) {
				if (ui->on_progress)
					ui->on_progress(song.pos - song.fill, song.end);
				if ((r = after_queue(ui, 0)) != PLAYER_CONTINUE)
					break;
				r = PLAYER_DONE;
				told = clock_ms();
			}
			continue;
		}
		junk = 0;
		if (!started || song.hz != cur_hz) {
			if (started) { /* files joined together */
				audio_stop();
				song.base = player_secs;
				song.played = song.samples = (uint32_t)samples;
				song.bytes = before - song.fill;
			}
			cur_hz = song.hz;
			audio_start(out_hz(), !started && song.base);
		}
		if (!started) {
			started = 1;
			if (!song.exact && song.kbps)
				player_total_secs = (song.end - song.start) / (song.kbps * 125);
			if (ui->on_start)
				ui->on_start(cur_hz, song.channels, song.kbps);
			if (seek_by && player_total_secs)
				continue; /* there at once, without a sound from the beginning */
		}
		count();
		r = play_pcm(ui, (uint32_t)samples, song.end);
		if (r != PLAYER_CONTINUE)
			break;
		r = PLAYER_DONE;
		told = clock_ms();
	}
	if (r == PLAYER_DONE)
		audio_stop();
	else
		audio_drop();
	return started || r != PLAYER_DONE ? r : PLAYER_ERROR;
}

int player_play(const char *path, struct player_ui *ui)
{
	int r;
	player_title[0] = player_artist[0] = 0;
	player_secs = player_total_secs = player_pos = 0;
	PHASE(PH_READ);
	if (song_open(path) != FR_OK)
		return PLAYER_ERROR;
	seek_by = wound = 0;
	guard_settle();
	guard_take_event(); /* only changes during this track count */
	audio_set_wait_hook(guard_hook);
	r = play_file(ui, path);
	ahead = 0;
	audio_set_wait_hook(0);
	guard_quiet();
	f_close(&song_file);
	PHASE(PH_UI);
	return r;
}
