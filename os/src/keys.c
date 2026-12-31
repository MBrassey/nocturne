/* Buttons: resistor ladder on PMU+0x64 (verified levels) + Play flag PMU+0x2c bit1 (read-only). */
#include "keys.h"
#include "lcd.h" /* clock_ms() */
#include "trial.h"
#include "alarm.h"
#include "hw.h"

#define LADDER   REG(PMU_BASE + 0x64)
#define PMU_KEY  REG(PMU_BASE + 0x2c)

#define SETTLE     9     /* 5 ms: a contact has stopped bouncing by then */
#define LONG_MS    2000u /* Back or Play held: KEY_POWER, KEY_LONG */
#define HOLD_MS    700u  /* Play held: KEY_NOW */

static int held;
/* Back and Play say what they are when they are let go, or while they are held. */
EXTRA static struct button {
	uint8_t down, told; /* 1 = that it is held, 2 = and for long: letting it go is no press then */
	uint32_t t0;
} back, play;
enum { PRESS = 1, HOLD, LONG };

AT_START void keys_init(void)
{
	PAD_CFG(17) = 0x303b;
	REG(0xc01c0304) = 0x80; /* the slide switch's pin is an input, as in the original system: power.c */
	CMU_DEVCLKEN |= 0x8000000;
	REG(CMU_BASE + 0x7c) = 0;
	REG(PMU_BASE + 0x38) |= 0x200 | 1;
	play.down = (PMU_KEY & 2) != 0;
	play.told = 2; /* if it has switched the player on, letting it go is no press, either */
	/* Volume buttons of their own, low while pressed. A player without them has these pins high. */
	for (int p = PIN_VOLDN; p <= PIN_VOLUP; p++)
		PAD_CFG(p) = (PAD_CFG(p) & ~0x1fu) | 0x80;
}

/* hold: a HOLD comes before the LONG */
static int look_at(struct button *b, int down, int hold)
{
	uint32_t now = clock_ms();
	if (down != b->down) {
		int press = !down && !b->told;
		b->down = (uint8_t)down;
		b->told = down ? 0 : 2;
		b->t0 = now;
		return press;
	}
	hold = hold > b->told;
	if (b->told == 2 || now - b->t0 <= (hold ? HOLD_MS : LONG_MS))
		return 0;
	b->told = (uint8_t)(2 - hold);
	return LONG - hold;
}

/* What the original system tells apart (A02T: 32, 256, 320, 640; the newer players: 32, 256, 336, 512, 608), a little wider
 * where nothing else can be. Above 624 is the headphone jack. */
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
	uint32_t in = GPIO_IN(PIN_VOLDN);
	for (int i = 0; i < 2; i++) {
		int down = !(in & GPIO_BIT(PIN_VOLDN + i));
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

int keys_seek, keys_lock;
EXTRA uint8_t keys_hold;

/* the player's own buttons */
static int pressed(void)
{
	static uint32_t rep;
	static int tap; /* Next / Prev waiting for its release */
	int tk = trial_key();
	if (tk != KEY_NONE)
		return tk;
	int vk = vol_key();
	if (vk != KEY_NONE)
		return vk;
	int k = ladder_key(LADDER & 0x3ff);
	if (k == KEY_BACK && !back.down && !held) {
		delay(SETTLE); /* other keys sweep through the Back band on the way down: confirm */
		k = ladder_key(LADDER & 0x3ff);
	}
	if (k != KEY_BACK && back.down) {
		delay(SETTLE); /* one odd reading is not a release */
		k = ladder_key(LADDER & 0x3ff);
	}
	if ((k == KEY_BACK && !held) || back.down) {
		int r = look_at(&back, k == KEY_BACK, 0);
		if (r == PRESS)
			return KEY_BACK;
		if (k == KEY_BACK)
			return r && !ringing ? KEY_POWER : KEY_NONE; /* or that was to stop the alarm: clockapp.c */
		k = ladder_key(LADDER & 0x3ff); /* Back just released: look at the rest normally */
	}
	if (k != KEY_NONE) {
		if (held) { /* hold M / Down to scroll */
			if ((k == KEY_NEXT || k == KEY_PREV) && k == held && keys_seek && (int32_t)(clock_ms() - rep) >= 0) {
				tap = 0;
				rep = clock_ms() + 250 / (uint32_t)keys_seek;
				return k == KEY_NEXT ? KEY_FWD : KEY_RWD;
			}
			if ((k == KEY_MENU || k == KEY_DOWN) && k == held && (int32_t)(clock_ms() - rep) >= 0) {
				rep = clock_ms() + 90;
				return k;
			}
			return KEY_NONE;
		}
		delay(SETTLE); /* settle, then confirm */
		k = ladder_key(LADDER & 0x3ff);
		if (k == KEY_NONE)
			return KEY_NONE;
		held = k;
		rep = clock_ms() + 450;
		tap = keys_seek == 1 && (k == KEY_NEXT || k == KEY_PREV) ? k : KEY_NONE;
		return tap ? KEY_NONE : k;
	}
	if (held) {
		delay(SETTLE); /* here too */
		if (ladder_key(LADDER & 0x3ff) != KEY_NONE)
			return KEY_NONE;
	}
	held = 0;
	if (tap) {
		k = tap;
		tap = KEY_NONE;
		return k;
	}
	int p = (PMU_KEY & 2) != 0;
	if (p)
		PMU_KEY |= 2; /* acknowledged, as the original system does: power.c */
	if (p != play.down) {
		delay(SETTLE); /* neither one odd reading nor a bouncing contact is a press or a release */
		if (((PMU_KEY & 2) != 0) != p)
			return KEY_NONE;
	}
	int r = look_at(&play, p, keys_hold);
	return r == LONG ? KEY_LONG : r == HOLD ? KEY_NOW : r ? KEY_PLAY : KEY_NONE;
}

int keys_down(void)
{
	static uint8_t before; /* one odd reading is no press */
	int was = before;
	before = (PMU_KEY & 2) || ladder_key(LADDER & 0x3ff) != KEY_NONE
		|| (keys_have_vol && (~GPIO_IN(PIN_VOLDN) & (GPIO_BIT(PIN_VOLDN) | GPIO_BIT(PIN_VOLUP))));
	return was && before;
}

int keys_poll(void)
{
	static uint32_t locked_t;
	int k = (int)key_inject;
	if (k) {
		key_inject = 0;
		return k;
	}
	k = pressed();
	keys_hold &= k == KEY_NOW; /* whoever looks at the buttons elsewhere wants a press */
	if (!keys_lock || k == KEY_NONE)
		return k;
	uint32_t before = locked_t;
	locked_t = clock_ms();
	if (k == KEY_POWER)
		keys_lock = 0;
	else if (locked_t - before < 1000) /* held down, or one after the other in a pocket: said once */
		return KEY_NONE;
	return KEY_LOCKED;
}
