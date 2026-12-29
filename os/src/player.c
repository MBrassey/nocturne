/* Streaming MP3 (minimp3) / WAV player. Decodes into rotating PCM buffers fed to audio_queue(). */
#include <string.h>
#include "player.h"
#include "viz.h"
#include "audio.h"
#include "keys.h"
#include "guard.h"
#include "powermenu.h"
#include "crash.h"
#include "ff.h"

#define MINIMP3_IMPLEMENTATION
#define MINIMP3_NO_SIMD
#define MINIMP3_ONLY_MP3
#include "minimp3.h"

#define INBUF 8192

/* What player_pump() and all below it need (16.8 KB by gcc -fcallgraph-info=su), and a reserve */
#define DECODE_STACK 17400
#ifdef SIM
#define STACK_LEFT() DECODE_STACK
#else
extern uint8_t __stack_bottom[];
#define STACK_LEFT() ((int)((uint8_t *)__builtin_frame_address(0) - __stack_bottom))
#endif

static FIL fil;
char player_title[64], player_artist[40];
uint32_t player_secs, player_total_secs, player_pos, player_resume_pos, player_resume_secs;
static mp3dec_t dec;
static uint8_t inbuf[INBUF] LOWBSS __attribute__((aligned(4)));
NOINIT uint8_t shared_buf[SHARED_BUF] __attribute__((aligned(4)));
#define NSHARED (SHARED_BUF / AUDIO_BYTES)
static uint8_t more_buf[AUDIO_BUFS - NSHARED][AUDIO_BYTES] LOWBSS __attribute__((aligned(4)));
_Static_assert(SHARED_BUF % AUDIO_BYTES == 0 && sizeof(int16_t[MINIMP3_MAX_SAMPLES_PER_FRAME]) == AUDIO_BYTES, "buffer size");

static int pcm_i;
static int16_t *pcm(void) /* the buffer to fill next */
{
	return (int16_t *)(pcm_i < NSHARED ? shared_buf + pcm_i * AUDIO_BYTES : more_buf[pcm_i - NSHARED]);
}

static int has_ext(const char *name, const char *ext)
{
	size_t n = strlen(name), e = strlen(ext);
	if (n < e)
		return 0;
	for (size_t i = 0; i < e; i++) {
		char c = name[n - e + i];
		if (c >= 'a' && c <= 'z')
			c -= 32;
		if (c != ext[i])
			return 0;
	}
	return 1;
}

int player_supported(const char *name)
{
	return has_ext(name, ".MP3") || has_ext(name, ".WAV");
}

static int put_utf8(char *d, int n, int cap, uint32_t c)
{
	int k = c < 0x80 ? 1 : c < 0x800 ? 2 : 3;
	if (c < 0x20)
		c = ' ';
	if (n + k >= cap)
		return n;
	if (k == 1) {
		d[n++] = (char)c;
	} else if (k == 2) {
		d[n++] = (char)(0xc0 | c >> 6);
		d[n++] = (char)(0x80 | (c & 63));
	} else {
		d[n++] = (char)(0xe0 | c >> 12);
		d[n++] = (char)(0x80 | (c >> 6 & 63));
		d[n++] = (char)(0x80 | (c & 63));
	}
	return n;
}

/* copy an ID3 text frame (Latin-1 / UTF-16 / UTF-8) as UTF-8 */
static void id3_text(char *dst, int cap, const uint8_t *p, uint32_t len)
{
	int n = 0;
	if (!len)
		return;
	uint8_t enc = *p++;
	len--;
	if (enc == 1 || enc == 2) {
		int be = enc == 2;
		if (len >= 2 && ((p[0] == 0xff && p[1] == 0xfe) || (p[0] == 0xfe && p[1] == 0xff))) {
			be = p[0] == 0xfe;
			p += 2;
			len -= 2;
		}
		for (uint32_t i = 0; i + 1 < len; i += 2) {
			uint32_t c = be ? (uint32_t)p[i] << 8 | p[i + 1] : (uint32_t)p[i + 1] << 8 | p[i];
			if (!c)
				break;
			n = put_utf8(dst, n, cap, c);
		}
	} else if (enc == 3) {
		for (uint32_t i = 0; i < len && p[i];) {
			int k = p[i] >= 0xf0 ? 4 : p[i] >= 0xe0 ? 3 : p[i] >= 0xc0 ? 2 : 1;
			if (n + k >= cap || i + (uint32_t)k > len)
				break; /* never cut a character in half */
			while (k--)
				dst[n++] = (char)p[i++];
		}
	} else {
		for (uint32_t i = 0; i < len && p[i]; i++)
			n = put_utf8(dst, n, cap, p[i]);
	}
	dst[n] = 0;
}

/* read TIT2/TPE1 from ID3v2.3/2.4 tags, then skip them (album art can be hundreds of KB) */
static void skip_id3(void)
{
	uint8_t h[10];
	uint32_t at = 0;
	UINT br;
	for (int tags = 0; tags < 4 && f_read(&fil, h, 10, &br) == FR_OK && br == 10 && !memcmp(h, "ID3", 3); tags++) {
		uint32_t sz = (uint32_t)(h[6] & 0x7f) << 21 | (h[7] & 0x7f) << 14 | (h[8] & 0x7f) << 7 | (h[9] & 0x7f);
		uint32_t n = sz < INBUF ? sz : INBUF;
		int v4 = h[3] == 4;
		if (h[3] >= 3 && f_read(&fil, inbuf, n, &br) == FR_OK) {
			for (uint32_t o = 0; o + 10 <= br;) {
				const uint8_t *f = inbuf + o;
				uint32_t fs = v4 ? (uint32_t)(f[4] & 0x7f) << 21 | (f[5] & 0x7f) << 14 | (f[6] & 0x7f) << 7 | (f[7] & 0x7f)
				                 : (uint32_t)f[4] << 24 | f[5] << 16 | f[6] << 8 | f[7];
				if (!f[0] || fs == 0 || fs > br - o - 10)
					break;
				if (!memcmp(f, "TIT2", 4))
					id3_text(player_title, sizeof(player_title), f + 10, fs);
				else if (!memcmp(f, "TPE1", 4))
					id3_text(player_artist, sizeof(player_artist), f + 10, fs);
				o += 10 + fs;
			}
		}
		at += 10 + sz + ((h[5] & 0x10) ? 10 : 0);
		if (f_lseek(&fil, at) != FR_OK)
			break;
	}
	f_lseek(&fil, at);
}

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
static void levels(struct player_ui *ui, const int16_t *s, int frames)
{
	uint8_t lv[NBANDS];
	int n = (frames > WIN ? WIN : frames) & ~3;
	if (!ui->on_levels || n < 64)
		return;
	viz_wave(s, frames);
	bands(lv, s, n);
	ui->on_levels(lv, NBANDS);
}

#define SEEK_STEP 5
static int seek_by; /* seconds, collected until the player gets to it */
void player_seek(int secs) { seek_by += secs; }

static uint32_t cur_hz; /* rate of the playing track, for restarting output after a pause */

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
		ui->on_start(cur_hz, 0, 0); /* both players' start callbacks just repaint */
	for (int i = 0; i < 2 * ROUTE_CONFIRM; i++) { /* the jack was not watched under the menu */
		guard_poll();
		delay(2);
	}
	if (guard_must_pause())
		return pause_loop(ui);
	audio_resume(cur_hz);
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

/* The song being played, from start to end in the file. inbuf[at..at+fill) is not decoded yet, pos is
 * where the file goes on. frame: bytes per sample of a WAV file, 0 = MP3.
 * failed: where reading failed last. */
static struct { uint32_t at, fill, pos, start, end, base, played, samples, bytes, frame, hz, failed; int exact; const char *path; } m;
#define PIECE (AUDIO_BYTES / 4) /* samples */
static int ahead; /* no piece is on its way to the queue: player_pump() may add the next */

/* After any failure, even that of saving the settings, the card is started anew and open files are lost.
 * Goes on in the same song, unless it fails twice at one place. */
static int reopen(void)
{
	FSIZE_t size = f_size(&fil);
	if (m.pos == m.failed)
		return 0;
	m.failed = m.pos;
	return f_open(&fil, m.path, FA_READ) == FR_OK && f_size(&fil) == size && f_lseek(&fil, m.pos) == FR_OK;
}

/* Tops inbuf up. Whole sectors to an aligned address: the card sends them in one go. Meanwhile
 * player_pump() may take from the front. */
static int fill_in(void)
{
	while (m.pos < m.end && m.fill <= INBUF - 2048) {
		uint32_t to = -m.fill & 3, want = m.pos & 511 ? 512 - (m.pos & 511) : (INBUF - to - m.fill) & ~511u;
		UINT br;
		if (want > m.end - m.pos)
			want = m.end - m.pos;
		memmove(inbuf + to, inbuf + m.at, m.fill);
		m.at = to;
		if (f_read(&fil, inbuf + to + m.fill, want, &br) != FR_OK)
			return 0;
		m.fill += br;
		m.pos += br;
		if (br < want)
			m.end = m.pos;
	}
	return 1;
}

/* Decodes the next frame into pcm() and counts it: samples, 0 = none there. */
static int decode(mp3dec_frame_info_t *info)
{
	int16_t *p = pcm();
	int n;
	uint32_t used;
	if (m.frame) {
		n = (int)(m.fill / m.frame);
		n = n > PIECE ? PIECE : n;
		used = (uint32_t)n * m.frame;
		memcpy(p, inbuf + m.at, used);
		info->hz = (int)m.hz;
		info->channels = (int)m.frame / 2;
	} else {
		n = mp3dec_decode_frame(&dec, inbuf + m.at, (int)m.fill, p, info);
		used = (uint32_t)info->frame_bytes;
	}
	if (!used) /* half a sample, or no sync at all: refill */
		used = m.fill;
	m.at += used;
	m.fill -= used;
	if (n <= 0)
		return 0;
	if (info->channels == 1)
		for (int i = n - 1; i >= 0; i--)
			p[2 * i] = p[2 * i + 1] = p[i];
	m.played += (uint32_t)n;
	m.samples += (uint32_t)n;
	m.bytes += used;
	return n;
}

static void count(void)
{
	uint32_t s = m.base + m.played / cur_hz;
	if (s != player_secs && !m.exact && m.samples > 100 * 1152) /* by the average so far */
		player_total_secs = (uint32_t)((uint64_t)(m.end - m.start) * m.samples / m.bytes / cur_hz);
	player_secs = s;
	player_pos = m.pos - m.fill;
}

/* Run by audio_pump() when the queue has room, so in every wait, card transfers included: hence no
 * file access. Takes only a whole frame that follows on from the last one and has the next behind
 * it, or ends the file; anything else is left to the player itself. */
void player_pump(void)
{
	mp3dec_frame_info_t info;
	const uint8_t *h = inbuf + m.at;
	uint32_t phase = REC->phase;
	int n = PIECE * (int)m.frame;
	if (!ahead || m.fill < 4 || STACK_LEFT() < DECODE_STACK)
		return;
	if (!n && hdr_compare(dec.header, h))
		n = hdr_frame_bytes(h, dec.free_format_bytes) + hdr_padding(h);
	if (m.pos >= m.end && (m.frame || m.fill == (uint32_t)n))
		; /* the last piece of the song */
	else if (!n || m.fill < (uint32_t)n + 4 || (!m.frame && !hdr_compare(h, h + n)))
		return;
	ahead = 0;
	PHASE(PH_DECODE);
	if ((n = decode(&info))) {
		count();
		audio_queue(pcm(), (uint32_t)n * 4);
		pcm_i = (pcm_i + 1) % AUDIO_BUFS;
	}
	PHASE(phase);
	ahead = 1;
}

/* For long work outside FatFs: reads on, for player_pump() to live on. */
void player_fill(void)
{
	if (ahead)
		fill_in(); /* the player meets a failure again */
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

static uint32_t be32(const uint8_t *p) { return (uint32_t)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3]; }

/* Song length from the Xing / Info / VBRI header in the first frame, which is then skipped: it is
 * silent. *toc = the Xing seek table (file part in 1/256 for each percent of the time). */
static int mp3_length(uint32_t *start, uint32_t total, uint8_t *toc, int *have_toc)
{
	mp3dec_frame_info_t info = { 0 };
	UINT br;
	if (f_lseek(&fil, *start) != FR_OK || f_read(&fil, inbuf, INBUF, &br) != FR_OK)
		return 0;
	int spf = mp3dec_decode_frame(&dec, inbuf, (int)br, 0, &info);
	const uint8_t *h = inbuf + info.frame_offset, *end = inbuf + info.frame_bytes, *x;
	if (spf <= 0 || end - h < 160)
		return 0;
	uint32_t frames = 0, bytes = 0, left = total - *start;
	x = h + 4 + (h[1] & 8 ? (info.channels == 1 ? 17 : 32) : (info.channels == 1 ? 9 : 17));
	if (!memcmp(x, "Xing", 4) || !memcmp(x, "Info", 4)) {
		uint32_t flags = be32(x + 4);
		x += 8;
		if (flags & 1) {
			frames = be32(x);
			x += 4;
		}
		if (flags & 2) {
			bytes = be32(x);
			x += 4;
		}
		if (flags & 4 && end - x >= 100) {
			memcpy(toc, x, 100);
			*have_toc = 1;
			for (int i = 1; i < 100; i++)
				*have_toc &= toc[i] >= toc[i - 1];
		}
	} else if (!memcmp(h + 36, "VBRI", 4)) {
		bytes = be32(h + 46);
		frames = be32(h + 50);
	} else {
		return 0;
	}
	*start += (uint32_t)info.frame_bytes;
	uint64_t secs = (uint64_t)frames * (uint32_t)spf / (uint32_t)info.hz;
	if (bytes > left) { /* cut short */
		secs = secs * left / bytes;
		*have_toc = 0;
	}
	/* not believable: 640 kbit/s at most; or the length of the first of several songs joined in one file */
	if (!secs || secs > 360000 || left / secs > 80000 || (bytes && bytes < left / 2))
		return *have_toc = 0;
	player_total_secs = (uint32_t)secs;
	return 1;
}

/* where the seek asked for leads, in seconds */
static uint32_t seek_target(void)
{
	int64_t t = (int64_t)player_secs + seek_by, last = player_total_secs ? (int64_t)player_total_secs - 1 : 0;
	seek_by = 0;
	return (uint32_t)(t < 0 ? 0 : t > last ? last : t);
}

#define JUNK_MAX (2u << 20) /* give up after this much without a single frame */

/* 1 = 16-bit PCM the DAC can play; *start..*end is the sound */
static int wav_header(uint32_t *start, uint32_t *end, uint32_t *rate, uint32_t *ch)
{
	uint8_t h[40];
	UINT br;
	uint32_t size = f_size(&fil) > 0xffffffff ? 0xffffffff : (uint32_t)f_size(&fil), at = 12;
	*rate = 0;
	if (f_read(&fil, h, 12, &br) != FR_OK || br != 12 || memcmp(h, "RIFF", 4) || memcmp(h + 8, "WAVE", 4))
		return 0;
	for (int n = 0; n < 64; n++) {
		if (f_lseek(&fil, at) != FR_OK || f_read(&fil, h, 8, &br) != FR_OK || br != 8)
			return 0;
		uint32_t len = h[4] | h[5] << 8 | h[6] << 16 | (uint32_t)h[7] << 24;
		at += 8;
		if (!memcmp(h, "data", 4)) { /* a recording cut off by a power loss has no length: up to the end */
			*start = at;
			*end = len && len < size - at ? at + len : size;
			return *rate != 0;
		}
		if (!memcmp(h, "fmt ", 4)) {
			if (len < 16 || f_read(&fil, h, len < 40 ? 16 : 40, &br) != FR_OK || br < 16)
				return 0;
			uint32_t tag = h[0] | h[1] << 8;
			if (tag == 0xfffe && br == 40)
				tag = h[24] | h[25] << 8;
			*ch = h[2] | h[3] << 8;
			*rate = h[4] | h[5] << 8 | h[6] << 16 | (uint32_t)h[7] << 24;
			if (tag != 1 || (*ch != 1 && *ch != 2) || h[14] != 16 || h[15] || !audio_divider(*rate))
				return 0;
		}
		if (len >= size - at)
			return 0;
		at += len + (len & 1);
	}
	return 0;
}

static int play_file(struct player_ui *ui, const char *path)
{
	uint32_t junk = 0, told = 0;
	int started = 0, r = PLAYER_DONE, have_toc = 0, samples, wav = has_ext(path, ".WAV");
	uint8_t toc[100];
	mp3dec_frame_info_t info = { 0 };

	memset(&m, 0, sizeof(m));
	m.path = path;
	mp3dec_init(&dec);
	if (wav) {
		uint32_t ch = 0;
		if (!wav_header(&m.start, &m.end, &m.hz, &ch))
			return PLAYER_ERROR;
		m.frame = ch * 2; /* recordings are mono */
		m.exact = 1;
		info.bitrate_kbps = (int)(m.hz * ch * 16 / 1000);
		player_total_secs = (m.end - m.start) / (m.hz * m.frame);
	} else {
		m.end = (uint32_t)f_size(&fil);
		skip_id3();
		m.start = (uint32_t)f_tell(&fil);
		m.exact = mp3_length(&m.start, m.end, toc, &have_toc);
		mp3dec_init(&dec);
	}
	m.pos = m.start;
	if (player_resume_pos > m.start && player_resume_pos < m.end) {
		m.pos = player_resume_pos;
		m.base = player_resume_secs;
		if (wav)
			m.pos -= (m.pos - m.start) % m.frame;
	}
	if (f_lseek(&fil, m.pos) != FR_OK)
		return PLAYER_ERROR;
	for (;;) {
		if (seek_by && started && player_total_secs) {
			uint32_t t = seek_target(), pc = t * 100 / player_total_secs, len = m.end - m.start;
			uint32_t part = wav ? t * m.hz * m.frame : (uint32_t)((uint64_t)len * t / player_total_secs);
			if (have_toc && pc < 100) { /* between two entries of the table */
				uint32_t lo = toc[pc], hi = pc < 99 ? toc[pc + 1] : 256, rest = t * 100 - pc * player_total_secs;
				part = (uint32_t)((uint64_t)len * (lo * player_total_secs + (hi - lo) * rest) / (256ull * player_total_secs));
			}
			ahead = 0; /* nothing more from the old place */
			m.pos = m.start + part;
			if (f_lseek(&fil, m.pos) != FR_OK && !reopen()) {
				r = PLAYER_ERROR;
				break;
			}
			audio_start(cur_hz);
			mp3dec_init(&dec);
			m.base = player_secs = t;
			m.at = m.fill = m.played = junk = 0;
		}
		PHASE(PH_READ);
		if (!fill_in() && !(reopen() && fill_in())) {
			r = PLAYER_ERROR;
			break;
		}
		if (!m.fill)
			break;
		ahead = 0;
		uint32_t before = m.fill;
		PHASE(PH_DECODE);
		if (!(samples = decode(&info))) {
			junk += before - m.fill;
			if (junk > JUNK_MAX)
				break;
			if (junk - told >= 65536) { /* stay usable meanwhile */
				told = junk;
				if (ui->on_progress)
					ui->on_progress(m.pos - m.fill, m.end);
				if ((r = after_queue(ui, 0)) != PLAYER_CONTINUE)
					break;
				r = PLAYER_DONE;
			}
			continue;
		}
		junk = told = 0;
		if (!started || (uint32_t)info.hz != cur_hz) {
			if (started) { /* files joined together */
				audio_stop();
				m.base = player_secs;
				m.played = m.samples = (uint32_t)samples;
				m.bytes = (uint32_t)info.frame_bytes;
			}
			cur_hz = (uint32_t)info.hz;
			audio_start(cur_hz);
		}
		if (!started) {
			started = 1;
			if (!m.exact && info.bitrate_kbps)
				player_total_secs = (m.end - m.start) / ((uint32_t)info.bitrate_kbps * 125);
			if (ui->on_start)
				ui->on_start(cur_hz, (uint32_t)info.channels, (uint32_t)info.bitrate_kbps);
		}
		count();
		r = play_pcm(ui, (uint32_t)samples, m.end);
		if (r != PLAYER_CONTINUE)
			break;
		r = PLAYER_DONE;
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
	if (f_open(&fil, path, FA_READ) != FR_OK)
		return PLAYER_ERROR;
	seek_by = 0;
	guard_settle();
	guard_take_event(); /* only changes during this track count */
	audio_set_wait_hook(guard_hook);
	r = play_file(ui, path);
	ahead = 0;
	audio_set_wait_hook(0);
	guard_quiet();
	f_close(&fil);
	PHASE(PH_UI);
	return r;
}
