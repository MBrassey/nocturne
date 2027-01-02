/* Buttons: resistor ladder on PMU+0x64 (verified levels) + Play flag PMU+0x2c bit1 (read-only). */
#include "keys.h"
#include "lcd.h" /* clock_ms() */
#include "trial.h"
#include "alarm.h"
#include "hw.h"

#define PMU_KEY  REG(PMU_BASE + 0x2c)
#ifdef SIM
void sim_told(int k);
#else
#define sim_told(k)
#endif

#define SETTLE     9     /* 5 ms: a contact has stopped bouncing by then */
#define LONG_MS    2000u /* Back or Play held: KEY_POWER, KEY_LONG */
#define HOLD_MS    700u  /* Play held: KEY_NOW */
#define SLIP_MS    150   /* two at once: below */
#define MORE_MS    450   /* one of the common wire is held, and comes once more */
#define NO_KEY     255

/* The original system tells these levels apart (A02T: 32, 256, 320, 640; the newer players: 32, 256, 336, 512, 608), and this is a little wider where nothing
 * else can be. Above 624 is the headphone jack. */
int ladder_key(void)
{
	static const uint16_t from[] = { [KEY_NONE] = 624, [KEY_NEXT] = 0, [KEY_PREV] = 50, [KEY_MENU] = 256, [KEY_DOWN] = 336, [KEY_BACK] = 512 };
	uint32_t v = REG(PMU_BASE + 0x64) & 0x3ff;
	int k = v < from[KEY_NONE] ? KEY_BACK : KEY_NONE;
	while (v < from[k])
		k--;
	return k;
}

EXTRA uint32_t pressed_t; /* while keys_poll() looks: what time it is */
EXTRA uint32_t starter_t;
/* On the common wire. held: the one that went down last, until it is let go; NO_KEY: nothing more comes of it. tap: it has not been told yet */
static uint8_t held, tap;
/* Back and Play say what they are when they are let go, or while they are held. DOWN: letting it go is a press. USED: it is none any more, for it has been
 * told that it is held, or another page has come since, or another button was first; but what it means after two seconds still comes. DONE: nothing does.
 * Bit 1 is set in all but UP, as it is for Play in its register */
enum { UP, DOWN = 2, USED = 6, DONE };
EXTRA static struct button {
	uint8_t is;
	uint32_t t0; /* when it went down */
} back, play;

AT_START void keys_init(void)
{
	PAD_CFG(17) = 0x303b;
	REG(0xc01c0304) = 0x80; /* the slide switch's pin is an input, as in the original system: power.c */
	CMU_DEVCLKEN |= 0x8000000;
	REG(CMU_BASE + 0x7c) = 0;
	REG(PMU_BASE + 0x38) |= 0x200 | 1;
	play.is = PMU_KEY & 2 ? DONE : UP; /* if it has switched the player on, letting it go is no press */
	/* Volume buttons of their own, low while pressed. A player without them has these pins high. */
	for (int p = PIN_VOLDN; p <= PIN_VOLUP; p++)
		PAD_CFG(p) = (PAD_CFG(p) & ~0x1fu) | 0x80;
}

/* What comes of it just now: KEY_PLAY for a press, KEY_LONG, and before that KEY_NOW if hold is 1 */
static int look_at(struct button *b, int down, int hold)
{
	int was = b->is, k = KEY_NONE;
	if (was == UP) {
		if (!down)
			return k;
		b->t0 = pressed_t;
	} else if (!down) {
		if (was == DOWN)
			k = KEY_PLAY;
	} else {
		hold &= was == DOWN;
		if (was == DONE || pressed_t - b->t0 <= (hold ? HOLD_MS : LONG_MS))
			return k;
		down = DONE - hold;
		k = KEY_LONG - hold;
	}
	b->is = (uint8_t)down;
	if (k != KEY_NONE)
		pressed_t = b->t0;
	return k;
}
_Static_assert(KEY_NOW == KEY_LONG - 1 && USED == DONE - 1, "look_at() counts on it");

int keys_have_vol;
volatile uint32_t key_inject;

/* The volume buttons have pins of their own. Each counts only after it has been seen high: on a board without these buttons it may sit low, and that is no
 * stuck one */
static int vol_key(void)
{
	static EXTRA uint8_t looks[2]; /* 0 = it has always been low; 1 = it is high; else one more for each look that has found it low */
	static uint32_t rep[2];        /* when it comes once more */
	uint32_t in = GPIO_IN(PIN_VOLDN) >> (PIN_VOLDN & 31);
	for (int i = 0; i < 2; i++) {
		uint32_t apart = 110;
		if (in >> i & 1) {
			looks[i] = 1;
			continue;
		}
		if (!looks[i])
			continue;
		if (looks[i] < 5) { /* it may bounce */
			if (++looks[i] < 5)
				continue;
			keys_have_vol = 1;
			apart = 450;
		} else if ((int32_t)(pressed_t - rep[i]) < 0) {
			continue;
		}
		rep[i] = pressed_t + apart;
		return KEY_VOLDN - i;
	}
	return KEY_NONE;
}

int keys_seek, keys_lock;
static uint32_t keys_rep; /* when the held one comes once more */
EXTRA uint8_t keys_hold, keys_again, keys_past;

/* down: it is, also if nobody has noticed yet */
static void use_up(struct button *b, int down)
{
	if (b->is > DOWN || !(b->is | down))
		return;
	if (!b->is)
		b->t0 = clock_ms();
	b->is = USED;
}

static void use_up_wire(void)
{
	int k = ladder_key();
	use_up(&back, k == KEY_BACK);
	held = held || (k != KEY_NONE && k != KEY_BACK) ? NO_KEY : 0;
	tap = KEY_NONE;
}

void keys_anew(void)
{
	use_up_wire();
	use_up(&play, PMU_KEY & 2);
	keys_past = 1;
}

/* Two buttons at once. If the second one comes within SLIP_MS, a thumb is on the edge between them, or slides from the one to the other: the first
 * counts, and the second does nothing until it is let go. Else VOL and Play together would go down to "Delete it", and say yes to that. Later than
 * that it is another thumb, which means it: both are told, in the order in which they went down. Play has a wire for itself, so this is known of Play
 * and any other one. Of two on the common wire it is not: together they read lower than either, perhaps as a third. There the second never counts. */
enum { SLIP = 1, MEANT };
static uint8_t both; /* Play and another one have been down together, and the second was one of these. 0 = they have not, or all are up again */
static uint8_t any;  /* one is down */

void keys_look(uint32_t now)
{
	static uint32_t since; /* when that has changed: when the first one went down */
	int p = PMU_KEY & 2, k = ladder_key(), is = p || k != KEY_NONE;
	if (is != any) {
		any = (uint8_t)is;
		since = now;
	}
	now -= since;
	if (!is) {
		if (now > 6) /* two that are let go together bounce for a while */
			both = 0;
	} else if (p && k != KEY_NONE && !both) {
		both = now < SLIP_MS ? SLIP : MEANT;
	}
}

/* Neither one odd reading nor a bouncing contact is a press or a release, and on its way down the wire sweeps through the bands of others. This waits until
 * that is over: which one is down on it then? */
static int settled(void)
{
	delay(SETTLE);
	pressed_t = clock_ms();
	keys_look(pressed_t); /* the second one may have bounced until now */
	return ladder_key();
}

static int play_key(void)
{
	uint32_t is = PMU_KEY;
	int p = is & DOWN;
	if (p)
		PMU_KEY = is; /* acknowledged, as the original system does: power.c */
	if ((p ^ play.is) & DOWN) {
		int other = settled();
		if ((int)(PMU_KEY & DOWN) != p)
			return KEY_NONE;
		if (p && both && (back.is == DOWN || (both == SLIP && (held || other != KEY_NONE))))
			p = USED; /* that was first */
	}
	int k = look_at(&play, p, keys_hold);
	if (k == KEY_PLAY && both == SLIP)
		use_up_wire(); /* what has come to it may still be down, and nobody has noticed */
	return k;
}

/* The one on the common wire that has not been told yet. Next or Prev waits until it is let go, if holding it winds, or until Play comes to it */
static int tapped(void)
{
	int k = tap;
	if (k == KEY_NONE || (keys_seek == 1 && k <= KEY_PREV && held && play.is != DOWN))
		return KEY_NONE;
	tap = KEY_NONE;
	pressed_t = keys_rep - MORE_MS; /* it has not come once more yet */
	return k;
}

/* One is held: M and VOL scroll, Next and Prev wind */
static int once_more(int k)
{
	uint32_t apart = 90;
	if (k != held || (int32_t)(pressed_t - keys_rep) < 0)
		return KEY_NONE;
	if (k > KEY_PREV) {
		keys_again = 1;
	} else {
		if (!keys_seek)
			return KEY_NONE;
		tap = KEY_NONE;
		_Static_assert(KEY_RWD - KEY_PREV == KEY_FWD - KEY_NEXT, "");
		k += KEY_FWD - KEY_NEXT;
		apart = 250 / (uint32_t)keys_seek;
	}
	keys_rep = pressed_t + apart;
	return k;
}

static void goes_down(int k)
{
	held = tap = (uint8_t)k;
	keys_rep = pressed_t + MORE_MS;
	keys_again = 0;
}

/* Those on the common wire */
static int wire_key(void)
{
	int k = ladder_key(), after_play = 0;
	if (back.is ? k != KEY_BACK : k != KEY_NONE && !held) {
		k = settled();
		if (k != KEY_NONE && !back.is && play.is == DOWN) {
			if (both == SLIP) {
				use_up_wire();
				return KEY_NONE;
			}
			after_play = 1;
			play.is = DONE; /* that was a press, and letting it go is none. The other one is told with the next look, also if it has been let go by then */
		}
	}
	if (back.is || (k == KEY_BACK && !held)) {
		if (k != KEY_BACK && k != KEY_NONE) /* another one has come to it, and Back may still be held */
			return KEY_NONE;
		k = look_at(&back, k == KEY_BACK ? DOWN : UP, 0);
		if (k != KEY_NONE)
			k = k == KEY_PLAY ? KEY_BACK : ringing ? KEY_NONE : KEY_POWER; /* or that was to stop the alarm: ringapp.c */
	} else if (held) {
		if (k != KEY_NONE)
			return once_more(k);
		if (settled() == KEY_NONE)
			held = keys_again = 0;
	} else if (k != KEY_NONE) {
		goes_down(k);
		k = KEY_NONE;
	}
	if (after_play) {
		pressed_t = play.t0;
		k = KEY_PLAY;
	}
	return k;
}

/* the player's own buttons */
static int pressed(void)
{
	int k = vol_key();
	if (k == KEY_NONE)
		k = play_key();
	if (k == KEY_NONE)
		k = tapped();
	if (k == KEY_NONE)
		k = wire_key();
	return k != KEY_NONE ? k : tapped();
}

int keys_down(void)
{
	static uint8_t before; /* one odd reading is no press */
	int was = before;
	before = any || (keys_have_vol && (~GPIO_IN(PIN_VOLDN) & (GPIO_BIT(PIN_VOLDN) | GPIO_BIT(PIN_VOLUP))));
	return was & before; /* each is 0 or 1 */
}

EXTRA uint32_t keys_t, polled_t;
/* A press while the buttons are locked */
static int locked(int k)
{
	static uint32_t locked_t;
	uint32_t since = polled_t - locked_t;
	locked_t = polled_t;
	if (k == KEY_POWER)
		keys_lock = 0;
	else if (since < 1000) /* held down, or one after the other in a pocket: said once */
		return KEY_NONE;
	return KEY_LOCKED;
}

int keys_poll(void)
{
	uint32_t before = pressed_t;
	pressed_t = polled_t = clock_ms();
	keys_past = 0;
	int k = key_inject & 255;
	if (k) {
		key_inject >>= 8;
	} else {
		/* What a computer presses waits while Play is down and may still be a press: that says first what it was. After the other one it would be a press
		 * for a page, or a line, on which nobody has pressed it */
		if (play.is != DOWN)
			k = trial_key();
		if (k == KEY_NONE) {
			k = pressed();
			sim_told(k);
		}
		if (k != KEY_NOW)
			keys_hold = 0; /* whoever looks at the buttons elsewhere wants a press */
		polled_t = clock_ms();
		if (k != KEY_NONE && keys_lock)
			k = locked(k);
	}
	if (k == KEY_NONE)
		pressed_t = before;
	else if (!(1u << k & (1u << KEY_VOLUP | 1u << KEY_VOLDN | 1u << KEY_BACK | 1u << KEY_POWER | 1u << KEY_LOCKED)))
		starter_t = pressed_t;
	keys_t = polled_t - (k ? 1000 : 0);
	return k;
}
