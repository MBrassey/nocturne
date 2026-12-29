/* Buttons: resistor ladder on PMU+0x64 (verified levels) + Play flag PMU+0x2c bit1 (read-only). */
#include "keys.h"
#include "lcd.h" /* clock_ms() */

#define PMU_BASE 0xc0010000
#define LADDER   REG(PMU_BASE + 0x64)
#define PMU_KEY  REG(PMU_BASE + 0x2c)

#define LONG_MS    2000u /* hold time for KEY_POWER / to cancel a Play press */

static int held, play_prev, back_down, back_long;
static uint32_t back_t0, play_t0;

void keys_init(void)
{
	PAD_CFG(17) = 0x303b;
	REG(0xc01c0304) = 0x80; /* the USB power pin as an input, as the original does */
	CMU_DEVCLKEN |= 0x8000000;
	REG(CMU_BASE + 0x7c) = 0;
	REG(PMU_BASE + 0x38) |= 0x200 | 1;
	play_prev = (PMU_KEY & 2) != 0;
	/* 2025 board (A02XT/A02PLT): volume buttons on GPIO55/56, active low. Same pad setup as its
	 * stock key.drv: function 0, input enable. */
	for (int p = 55; p <= 56; p++)
		PAD_CFG(p) = (PAD_CFG(p) & ~0x1fu) | 0x80;
	play_t0 = clock_ms() - LONG_MS - 1; /* Play already held at start: its release is not a press */
}

/* Back: report on release (short) or once after ~2 s held (KEY_POWER). */
static int back_key(int down)
{
	if (down) {
		if (!back_down) {
			back_down = 1;
			back_long = 0;
			back_t0 = clock_ms();
		} else if (!back_long && clock_ms() - back_t0 > LONG_MS) {
			back_long = 1;
			return KEY_POWER;
		}
		return KEY_NONE;
	}
	if (back_down) {
		back_down = 0;
		if (!back_long)
			return KEY_BACK;
	}
	return KEY_NONE;
}

/* Bands = the comparison tables in the stock key drivers (A02T: 32/256/320/640, 2025 board:
 * 32/256/336/512/608), widened only where nothing else can be. Above 624 is the headphone jack. */
static int ladder_key(uint32_t v)
{
	if (v < 50)  return KEY_NEXT;
	if (v < 256) return KEY_PREV;
	if (v < 336) return KEY_MENU;
	if (v < 512) return KEY_DOWN;
	if (v < 624) return KEY_BACK;
	return KEY_NONE;
}

int keys_have_vol;
volatile uint32_t key_inject;

/* A pin counts only after it has been seen released (high): on boards without these buttons the pins
 * may sit low, which must not read as a stuck key. */
static int vol_key(void)
{
	static uint8_t seen[2], cnt[2];
	static uint32_t t_rep[2];
	uint32_t in = REG(0xc01c0234);
	for (int i = 0; i < 2; i++) {
		int down = !(in >> (23 + i) & 1);
		if (!down) {
			seen[i] = 1;
			cnt[i] = 0;
			continue;
		}
		if (!seen[i])
			continue;
		if (cnt[i] < 4) { /* debounce */
			if (++cnt[i] == 4) {
				keys_have_vol = 1;
				t_rep[i] = clock_ms() + 450;
				return i ? KEY_VOLUP : KEY_VOLDN;
			}
		} else if ((int32_t)(clock_ms() - t_rep[i]) >= 0) {
			t_rep[i] = clock_ms() + 110;
			return i ? KEY_VOLUP : KEY_VOLDN;
		}
	}
	return KEY_NONE;
}

int keys_seek;

int keys_poll(void)
{
	static uint32_t rep;
	static int tap; /* Next / Prev waiting for its release */
	if (key_inject) {
		int j = (int)key_inject;
		key_inject = 0;
		return j;
	}
	int vk = vol_key();
	if (vk != KEY_NONE)
		return vk;
	int k = ladder_key(LADDER & 0x3ff);
	if (k == KEY_BACK && !back_down && !held) {
		delay(1); /* other keys sweep through the Back band on the way down: confirm */
		k = ladder_key(LADDER & 0x3ff);
	}
	if (k != KEY_BACK && back_down) {
		delay(1); /* one odd reading is not a release */
		k = ladder_key(LADDER & 0x3ff);
	}
	if ((k == KEY_BACK && !held) || back_down) {
		int r = back_key(k == KEY_BACK);
		if (r != KEY_NONE || k == KEY_BACK)
			return r;
		k = ladder_key(LADDER & 0x3ff); /* Back just released: look at the rest normally */
	}
	if (k != KEY_NONE) {
		if (held) { /* hold M / Down to scroll */
			if ((k == KEY_NEXT || k == KEY_PREV) && k == held && keys_seek && (int32_t)(clock_ms() - rep) >= 0) {
				tap = 0;
				rep = clock_ms() + 250;
				return k == KEY_NEXT ? KEY_FWD : KEY_RWD;
			}
			if ((k == KEY_MENU || k == KEY_DOWN) && k == held && (int32_t)(clock_ms() - rep) >= 0) {
				rep = clock_ms() + 90;
				return k;
			}
			return KEY_NONE;
		}
		delay(1); /* settle, then confirm */
		k = ladder_key(LADDER & 0x3ff);
		if (k == KEY_NONE)
			return KEY_NONE;
		held = k;
		rep = clock_ms() + 450;
		tap = keys_seek && (k == KEY_NEXT || k == KEY_PREV) ? k : KEY_NONE;
		return tap ? KEY_NONE : k;
	}
	if (held) {
		delay(1); /* here too */
		if (ladder_key(LADDER & 0x3ff) != KEY_NONE)
			return KEY_NONE;
	}
	held = 0;
	if (tap) {
		k = tap;
		tap = KEY_NONE;
		return k;
	}
	/* Play fires on release of a short press. */
	int p = (PMU_KEY & 2) != 0;
	if (p != play_prev) {
		delay(1); /* neither one odd reading nor a bouncing contact is a press or a release */
		if (((PMU_KEY & 2) != 0) != p)
			return KEY_NONE;
	}
	if (p && !play_prev) {
		play_t0 = clock_ms();
	} else if (!p && play_prev) {
		play_prev = p;
		return clock_ms() - play_t0 < LONG_MS ? KEY_PLAY : KEY_NONE;
	}
	play_prev = p;
	return KEY_NONE;
}
