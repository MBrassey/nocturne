/* Recorder app: Ready, Recording, Paused, Saved (with playback) and Error screens. One scene draws
 * them all; while recording only the parts that move are repainted. */
#include <string.h>
#include "recapp.h"
#include "ui.h"
#include "keys.h"
#include "adc.h"
#include "recorder.h"
#include "ff.h"
#include "player.h"
#include "guard.h"

/* ---- layout ---- */
#define METER_X 8
#define METER_Y 62
#define METER_READY 122
#define METER_W (LCD_W - 16)
#define METER_H 7
#define SC_Y 76
#define SC_H 34

enum { RS_READY, RS_REC, RS_PAUSED, RS_SAVED, RS_FULL, RS_PLAY };

static int rs = RS_READY;

/* ---- file bookkeeping ---- */
static char fdir[] = REC_DIR;
static char fname[16];  /* "MEMO0001.WAV" */
static char title[16];  /* "Memo 1" */
static char fpath[24];  /* "/REC/MEMO0001.WAV" */
static char mpath[24];  /* "/REC/MEMO0001.MRK" */
static int fnum = 1;
static int marks, held_song;

/* ---- live display state ---- */
static uint8_t hist[METER_W];
static int hpos;
static uint8_t peak_hold, level_cur;
static int hold_cnt, pumps, last_sec, mark_flash, mark_ok, blink_on;
static uint32_t saved_bytes, saved_secs;
static char space[24];

static void scene(void);
static void draw(void) { gfx_paint(scene, 0, LCD_H); }

/* ---------- tiny string helpers (no printf on this box) ---------- */

static char *cp(char *p, const char *s)
{
	while (*s)
		*p++ = *s++;
	*p = 0;
	return p;
}

/* h:mm:ss, always 7 chars so the big timer never changes width */
static char *hms(char *b, uint32_t s)
{
	char t[12], *p = b;
	num_str(t, s / 3600);
	p = cp(p, t);
	*p++ = ':';
	num_str(t, (s / 60) % 60);
	if (t[1] == 0)
		*p++ = '0';
	p = cp(p, t);
	*p++ = ':';
	num_str(t, s % 60);
	if (t[1] == 0)
		*p++ = '0';
	cp(p, t);
	return b;
}

static void num4(char *b, int v) /* zero-padded 4 digits */
{
	b[0] = (char)('0' + (v / 1000) % 10);
	b[1] = (char)('0' + (v / 100) % 10);
	b[2] = (char)('0' + (v / 10) % 10);
	b[3] = (char)('0' + v % 10);
	b[4] = 0;
}

/* "18.9 MB" (or GB past a gigabyte) */
static char *size_str(char *b, uint64_t bytes)
{
	int gb = bytes >= (1u << 30), sh = gb ? 30 : 20;
	uint32_t tenths = (uint32_t)((bytes * 10) >> sh);
	num_str(b, tenths / 10);
	b += strlen(b);
	*b++ = '.';
	*b++ = (char)('0' + tenths % 10);
	return cp(b, gb ? " GB" : " MB");
}

/* peak hold: sit at the peak for ~1 s, then fall slowly */
static void levels(int lv)
{
	level_cur = (uint8_t)lv;
	if (level_cur > peak_hold) {
		peak_hold = level_cur;
		hold_cnt = 24;
	} else if (hold_cnt) {
		hold_cnt--;
	} else {
		peak_hold = peak_hold > 3 ? (uint8_t)(peak_hold - 3) : 0;
		if (peak_hold < level_cur)
			peak_hold = level_cur;
	}
}

/* ---------- Ready screen: live mic check before you commit to a recording ---------- */

static uint8_t (*const pbuf)[2048] = (void *)shared_buf;
static int peek, pidx;

static void peek_start(void)
{
	peek = 0;
	pidx = 0;
	if (adc_open(REC_RATE, REC_AGAIN, REC_DGAIN))
		return;
	if (adc_queue(pbuf[0], sizeof(pbuf[0])) || adc_queue(pbuf[1], sizeof(pbuf[0]))) {
		adc_close();
		return;
	}
	peek = 1;
}

static void peek_stop(void)
{
	if (peek) {
		adc_close();
		peek = 0;
	}
}

/* peak of the completed buffer, same signed-16 reading as recorder.c */
static int peek_pump(void)
{
	volatile uint32_t *in;
	uint32_t peak = 0;
	if (!peek)
		return 0;
	if (adc_queue(pbuf[(pidx + 2) % 3], sizeof(pbuf[0]))) {
		peek_stop(); /* don't repeatedly block on a failed ADC */
		return 0;
	}
	in = (volatile uint32_t *)pbuf[pidx];
	pidx = (pidx + 1) % 3;
	for (int i = 0; i < 512; i++) {
		int16_t v = (int16_t)(in[i] >> 16);
		uint32_t a = (uint32_t)(v < 0 ? -v : v);
		if (a > peak)
			peak = a;
	}
	return peak >= 32768u ? 255 : (int)(peak >> 7);
}

/* Find the next free number in /REC (older recordings are called LECT####). Returns 0 when all
 * 9999 numbers are used; rec_start_now() turns that into the Name limit screen instead of wrapping
 * to 1 and overwriting an existing recording. */
static int next_num(void)
{
	DIR d;
	FILINFO fno;
	int max = 0;
	if (f_opendir(&d, fdir) != FR_OK)
		return 1;
	while (f_readdir(&d, &fno) == FR_OK && fno.fname[0]) {
		const char *n = fno.fname;
		if (memcmp(n, "MEMO", 4) && memcmp(n, "LECT", 4))
			continue;
		int v = 0, ok = 1;
		for (int i = 4; i < 8; i++) {
			if (n[i] < '0' || n[i] > '9') {
				ok = 0;
				break;
			}
			v = v * 10 + (n[i] - '0');
		}
		if (ok && v > max)
			max = v;
	}
	f_closedir(&d);
	return max >= 9999 ? 0 : max + 1;
}

static void build_names(void)
{
	fnum = next_num();
	strcpy(fname, "MEMO");
	num4(fname + 4, fnum);
	strcpy(fname + 8, ".WAV");
	cp(cp(cp(fpath, fdir), "/"), fname);
	strcpy(mpath, fpath);
	strcpy(mpath + strlen(mpath) - 3, "MRK");
	num_str(cp(title, "Memo "), (uint32_t)fnum);
	marks = 0;
}

/* "12.4 GB free"; left out when the card does not know it, as counting would take half a minute */
static void find_space(void)
{
	DWORD n = 0;
	FATFS *fs = &card_fs;
	space[0] = 0;
	if (fs->fs_type != FS_EXFAT && fs->free_clst > fs->n_fatent - 2)
		return;
	if (f_getfree("", &n, &fs) == FR_OK)
		cp(size_str(space, (uint64_t)n * fs->csize * 512u), " free");
}

/* ---------- SD full / write error / other engine failures ---------- */

static const char *err_title = "Card full";
static const char *err_sub = "No space left";
static const char *err_hint1 = "Recording stopped";
static const char *err_hint2 = "Free up space";

/* Pick honest wording for the engine's error code instead of calling everything SD FULL. */
static void set_engine_error(int e)
{
	err_hint1 = "Recording stopped";
	switch (e) {
	case -3:
	case -7:
		err_title = "Save error";
		err_sub = "Write problem";
		err_hint2 = "Check the card";
		break;
	case -5:
		err_title = "Mic error";
		err_sub = "Microphone lost";
		err_hint2 = "Try again";
		break;
	case -8:
		err_title = "File limit";
		err_sub = "4 GB file limit";
		err_hint2 = "Saved as is";
		break;
	case -2:
	case -10:
		err_title = "Card error";
		err_sub = "Can't create file";
		err_hint2 = "Check the card";
		break;
	default: /* -6 card full / write error */
		err_title = "Card full";
		err_sub = "No space left";
		err_hint2 = "Free up space";
		break;
	}
}

/* Leave the recording states for the error screen, remembering how much landed. */
static void fail_to_error(int e)
{
	saved_bytes = rec_pcm_bytes();
	saved_secs = rec_secs();
	set_engine_error(e);
	rs = RS_FULL;
	draw();
}

/* ---------- playback of the file you just made ---------- */

static int sv_sec, sv_paused, sv_w;

static void sv_start(uint32_t hz, uint32_t ch, uint32_t kbps)
{
	(void)hz;
	(void)ch;
	(void)kbps;
	sv_sec = sv_paused = sv_w = 0;
	draw();
}

static void sv_progress(uint32_t pos, uint32_t total)
{
	recapp_background();
	sv_w = total ? (int)((uint64_t)pos * METER_W / total) : 0;
	if ((int)player_secs != sv_sec) {
		sv_sec = (int)player_secs;
		gfx_paint(scene, 116, 26);
	}
}

static void sv_pause(int paused)
{
	sv_paused = paused;
	draw();
}

static void sv_key(int k)
{
	char b[12];
	int v = recapp_volume(k == KEY_VOLUP || k == KEY_MENU ? 1 : -1);
	num_str(cp(b, "Volume "), (uint32_t)v);
	ui_message_now(b);
}

static void sv_levels(const uint8_t *lv, int n)
{
	int m = 0;
	for (int i = 0; i < n; i++)
		m = lv[i] > m ? lv[i] : m;
	level_cur = (uint8_t)m;
	hist[hpos] = level_cur;
	gfx_box(scene, METER_X + hpos, SC_Y, 2, SC_H);
	hpos = (hpos + 1) % METER_W;
}

static int sv_wake(int k) { (void)k; return 0; }
static struct player_ui sv_ui = { sv_start, sv_progress, sv_pause, sv_key, sv_levels, recapp_background, sv_wake };

/* ---------- the screens ---------- */

static void meter(int y)
{
	int a = METER_W * 66 / 100, b = METER_W * 86 / 100, w = METER_W * level_cur / 255;
	g_rrect(METER_X, y, METER_W, METER_H, 2, T->surface);
	g_rrect(METER_X, y, w, METER_H, 2, T->text);
	if (w > a)
		g_rect(METER_X + a, y, (w > b ? b : w) - a, METER_H, T->accent);
	if (w > b)
		g_rrect(METER_X + b, y, w - b, METER_H, 2, T->rec);
	g_rect(METER_X + (METER_W - 2) * peak_hold / 255, y - 2, 2, 1, T->rec);
}

static void scope(void)
{
	g_rrect(METER_X - 2, SC_Y, METER_W + 4, SC_H, 5, T->surface);
	for (int i = 0; i < METER_W; i++) {
		int amp = hist[i] * (SC_H / 2 - 2) / 255 + 1;
		if (METER_X + i >= g_x0 && METER_X + i < g_x1 && i != hpos)
			g_rect(METER_X + i, SC_Y + SC_H / 2 - amp, 1, amp * 2, T->accent);
	}
}

static void scene(void)
{
	static const char *const head[] = { "Recorder", "Recording", "Paused", "Saved", "Recorder", "Recording" };
	char b[24], *p;
	int live = rs == RS_REC || rs == RS_PAUSED;
	g_grad(T->bg, T->bg2);
	if (live && blink_on)
		g_rrect(6, 6, 7, 7, 3, T->rec);
	ui_status(live ? "" : head[rs], T->dim);
	if (live)
		g_text(&f_body, 17, 2, head[rs], T->dim);
	switch (rs) {
	case RS_READY:
		g_icon(&i_mic, 52, 26, T->accent);
		ui_center(52, &f_bold, title, T->text);
		ui_center(71, &f_body, space, T->dim);
		if (held_song)
			ui_center(87, &f_body, "Your song is paused", T->text);
		ui_center(103, &f_body, "Microphone", T->dim);
		meter(METER_READY);
		ui_hints("Back", "Play: record");
		break;
	case RS_REC:
	case RS_PAUSED:
		ui_center(21, &f_bold, hms(b, rec_secs()), rs == RS_REC ? T->text : T->dim);
		ui_center(38, &f_body, title, T->dim);
		meter(METER_Y);
		scope();
		size_str(b, rec_pcm_bytes());
		if (mark_flash && mark_ok)
			num_str(cp(b, "Mark "), (uint32_t)marks);
		ui_center(112, &f_body, mark_flash && !mark_ok ? "Mark failed" : b, !mark_flash ? T->text : mark_ok ? T->accent : T->rec);
		ui_center(128, &f_body, rs == RS_REC ? "M: add a mark" : "", T->dim);
		ui_hints("Back: save", rs == RS_REC ? "Pause" : "Resume");
		break;
	case RS_SAVED:
		g_icon(&s_check, 58, 30, T->accent);
		ui_center(48, &f_bold, title, T->text);
		hms(b, saved_secs);
		size_str(cp(b + strlen(b), "  "), saved_bytes);
		ui_center(68, &f_body, b, T->dim);
		ui_center(94, &f_body, "Find it in Music,", T->text);
		ui_center(110, &f_body, "under Recordings", T->text);
		ui_hints("Back", "Play: listen");
		break;
	case RS_PLAY:
		ui_center(24, &f_bold, title, T->text);
		ui_center(48, &f_body, sv_paused ? "Paused" : "Playing", T->accent);
		scope();
		g_rrect(METER_X, 119, METER_W, 4, 2, T->surface);
		g_rrect(METER_X, 119, sv_w, 4, 2, T->accent);
		time_str(b, player_secs);
		g_text(&f_body, 8, 126, b, T->dim);
		time_str(b, player_total_secs);
		g_text(&f_body, LCD_W - 8 - g_width(&f_body, b), 126, b, T->dim);
		ui_hints("Back", sv_paused ? "Play" : "Pause");
		break;
	default:
		for (int i = 0; i < 15; i++) /* warning triangle */
			g_rect(63 - i, 23 + i, 2 + 2 * i, 1, T->rec);
		g_rect(63, 28, 2, 5, T->bg);
		g_rect(63, 34, 2, 2, T->bg);
		ui_center(44, &f_bold, err_title, T->rec);
		ui_center(62, &f_body, err_sub, T->dim);
		/* Only claim it was saved when finalize() really wrote the header, synced and closed. */
		p = cp(b, title);
		cp(p, rec_finalized() ? " saved" : " not saved");
		ui_center(82, &f_body, fnum ? b : "", T->text);
		ui_center(104, &f_body, err_hint1, T->text);
		ui_center(120, &f_body, err_hint2, T->dim);
		ui_hints("Back", "");
	}
}

/* live parts: one waveform column and the meter; once a second timer and size */
static void rec_update(void)
{
	int s = (int)rec_secs(), old = METER_W * level_cur / 255;
	levels(rec_level());
	hist[hpos] = level_cur;
	hpos = (hpos + 1) % METER_W;
	gfx_box(scene, METER_X + (hpos + METER_W - 1) % METER_W, SC_Y, 2, SC_H);
	if (METER_W * level_cur / 255 != old || peak_hold)
		gfx_box(scene, METER_X, METER_Y - 2, METER_W, METER_H + 2);
	if (s != last_sec) {
		last_sec = s;
		blink_on = s & 1;
		gfx_box(scene, 30, 21, 68, 17);
		gfx_box(scene, 0, 2, 17, 14);
		gfx_box(scene, 20, 112, 88, 16);
	}
}

/* ---------- marks: a plain text sidecar with the seconds of each M press ---------- */

/* Append "h:mm:ss MARK n\n" to the sidecar. Returns 1 only when the whole line was
 * written, synced and closed; the caller must not count or acknowledge a failed mark. */
static int mark_add(void)
{
	FIL f;
	UINT bw;
	char t[28], n[12];
	size_t len, nl;

	if (!rec_active())
		return 0; /* a mark outside a live take has no timestamp to record */
	if (!marks) {
		/* first mark: create the sidecar, then append to it */
		if (f_open(&f, mpath, FA_CREATE_ALWAYS | FA_WRITE) != FR_OK)
			return 0;
	} else if (f_open(&f, mpath, FA_OPEN_APPEND | FA_WRITE) != FR_OK) {
		return 0;
	}
	hms(t, rec_secs());
	len = strlen(t); /* 7 chars */
	memcpy(t + len, " MARK ", 6);
	len += 6;
	num_str(n, (uint32_t)(marks + 1));
	nl = strlen(n);
	if (len + nl + 2 > sizeof(t)) { /* should be unreachable; never overflow the line */
		f_close(&f);
		return 0;
	}
	memcpy(t + len, n, nl);
	len += nl;
	t[len++] = '\n';
	/* One close on every path: a failed f_close must not be followed by a second one. */
	if (f_write(&f, t, (UINT)len, &bw) != FR_OK || bw != len || f_sync(&f) != FR_OK ||
	    f_close(&f) != FR_OK)
		return 0;
	marks++;
	return 1;
}

/* ---------- transitions ---------- */

static void saved_from_rec(void)
{
	rec_stop();
	/* Claim SAVED only when the engine confirmed header + sync + close. */
	if (rec_error() || !rec_finalized()) {
		fail_to_error(rec_error() ? rec_error() : -7);
		return;
	}
	saved_bytes = rec_pcm_bytes();
	saved_secs = rec_secs();
	rs = RS_SAVED;
	draw();
}

/* All 9999 numbers are taken: refuse rather than wrap to 1 and overwrite. */
static void draw_name_limit(void)
{
	err_title = "Name limit";
	err_sub = "9999 recordings";
	err_hint1 = "Delete old ones,";
	err_hint2 = "then record again";
	rs = RS_FULL;
	draw();
}

static void rec_start_now(void)
{
	peek_stop();
	peak_hold = level_cur = 0;
	hold_cnt = 0;
	hpos = 0;
	memset(hist, 0, sizeof(hist));
	pumps = 0;
	mark_flash = 0;
	blink_on = 1;
	if (!fnum) {
		draw_name_limit();
		return;
	}
	if (rec_start(fpath, REC_RATE)) {
		fail_to_error(rec_error());
		return;
	}
	rs = RS_REC;
	last_sec = 0;
	draw();
}

void recapp_open(int song)
{
	f_mkdir(fdir); /* it may exist already */
	build_names();
	held_song = song;
	rs = RS_READY;
	peak_hold = level_cur = 0;
	hold_cnt = 0;
	space[0] = 0;
	draw();
	find_space();
	gfx_paint(scene, 71, 16);
	peek_start();
}

static void leave(void)
{
	peek_stop();
	if (rec_active())
		rec_stop();
	rs = RS_READY;
}

/* ---------- per-iteration work ---------- */

void recapp_pump(void)
{
	pumps++;
	if (rs == RS_READY && peek) {
		levels(peek_pump());
		gfx_box(scene, METER_X, METER_READY - 2, METER_W, METER_H + 2);
	} else if (rs == RS_REC) {
		if (rec_pump() < 0) {
			fail_to_error(rec_error());
			return;
		}
		rec_update();
		if (mark_flash && --mark_flash == 0)
			gfx_box(scene, 20, 112, 88, 16);
	} else if (rs == RS_PAUSED && !(pumps % 500)) {
		blink_on = !blink_on;
		gfx_box(scene, 0, 2, 17, 14);
	}
}

/* ---------- keys ---------- */

int recapp_key(int k)
{
	int go = k == KEY_PLAY || k == KEY_NEXT, back = k == KEY_BACK || k == KEY_PREV;
	switch (rs) {
	case RS_READY:
		if (go)
			rec_start_now();
		else if (back)
			leave();
		return !back;

	case RS_REC:
		if (go) {
			if (rec_pause() == 0) {
				rs = RS_PAUSED;
				pumps = mark_flash = 0;
				blink_on = 1;
				draw();
			} else {
				fail_to_error(rec_error()); /* card stopped accepting data */
			}
		} else if (k == KEY_MENU) {
			mark_ok = mark_add(); /* only acknowledge a mark that really landed */
			mark_flash = 24;
			gfx_box(scene, 20, 112, 88, 16);
		} else if (back) {
			saved_from_rec();
		}
		return 1;

	case RS_PAUSED:
		if (go) {
			if (rec_resume() == 0) {
				rs = RS_REC;
				draw();
			}
		} else if (back) {
			saved_from_rec();
		}
		return 1;

	case RS_SAVED:
		if (go) {
			guard_user_play();
			rs = RS_PLAY;
			memset(hist, 0, sizeof(hist));
			hpos = 0;
			player_play(fpath, &sv_ui);
			guard_off();
			rs = RS_SAVED;
			draw();
		}
		return !back;
	}
	return !back;
}

void recapp_redraw(void) { draw(); }
