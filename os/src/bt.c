/* Frame: AA len_hi len_lo op payload.. checksum; len counts op + payload, all bytes after AA sum to 0.
 * The module acknowledges every command with op 0 (payload: the command's op). */
#include <string.h>
#include "bt.h"
#include "settings.h"
#include "keys.h"
#include "lcd.h"

/* commands */
enum { C_INQ = 0x00, C_INQ_STOP = 0x01, C_CONNECT = 0x03, C_DISCONNECT = 0x04, C_VERSION = 0x06,
	C_POWEROFF = 0x24, C_GETVOL = 0x25, C_SETVOL = 0x26, C_CANCEL = 0x29, C_PAIRED = 0x2a, C_FORGET = 0x2b,
	C_MODE = 0x30 };
/* replies and events */
enum { R_ACK = 0x00, R_KEY = 0x01, R_LINK = 0x02, R_FOUND = 0x03, R_INQ_END = 0x04, R_NAME = 0x05, R_VERSION = 0x06,
	R_READY = 0x23, R_VOL = 0x25, R_VOL_CHANGED = 0x26, R_CANCELLED = 0x29, R_PAIRED = 0x2a };
/* UP and DOWN are the sound; CTRL is the headphones' buttons and volume and says nothing about the sound */
enum { L_UP, L_DOWN, L_CTRL_UP, L_CTRL_DOWN, L_FAILED, L_TRYING };

#ifdef SIM
#define HITEXT
#else
#define HITEXT __attribute__((section(".hirodata.text"), noinline)) /* the upper memory still has room for code */
#endif
#define NEAR __attribute__((no_reorder)) /* the variables that are used most lie in front, where short instructions reach them: 370 bytes less */
struct bt_dev bt_devs[BT_MAX] XTRA;
int bt_cur = -1, bt_vol;
NEAR uint32_t bt_rev;
NEAR uint16_t bt_mark;
volatile uint32_t bt_stat[8]; /* rx bytes, frames, bad, acks, timeouts, last op, last link state (its second byte << 16), tx frames */

static struct cmd { uint8_t len, op, d[8]; } q[8];
NEAR static uint8_t qr, qw, waiting, tries, dead, resets;
NEAR static uint8_t ready, want_scan, quit, held, ctrl, ask_vol, cut;
NEAR static uint8_t autoconn; /* once the module has said whom it knows, on to the one used last */
NEAR static uint8_t alone; /* the user ended the connection: a module that starts afresh must not bring it back */
NEAR static uint8_t evs[8], er, ew, key;
static uint8_t back[6]; /* the headphones that are connected, or that the sound is waiting for; 0 = not known yet */
static int8_t want = -1;
NEAR static int16_t vol_pending = -1, rxn;
NEAR static uint32_t sent_t, state_t, vol_t, rx_t, retry_t, asked_t, ctrl_t, up_t, quit_t, boot_t;
NEAR int bt_state, bt_ndev, bt_retry, bt_abs, bt_away;
static uint8_t rx[80] LOWBSS;
/* seconds to wait before each try to get lost headphones back */
static const uint8_t pause_s[BT_TRIES] = { 2, 5, 15, 30, 30, 60, 60, 60, 60, 60, 60, 60 };
#define RETRY_MS 15000 /* one such try; the original system also allows 15 s */

/* last messages both ways, for reading over USB: time << 12 | kind << 8 | op
 * (kind 0 received, 1 sent, 2 acknowledged, 3 = second byte of the link message before it) */
volatile uint32_t bt_log[48];
NEAR static unsigned logn;
void bt_note(int sent, int op) { bt_log[logn++ % 48] = clock_ms() << 12 | (uint32_t)sent << 8 | (uint32_t)op; }

uint16_t bt_short(uint32_t sum) { return (uint16_t)(sum & 0xfff ? sum & 0xfff : 1); }
uint16_t bt_sum(const uint8_t *a)
{
	uint32_t h = sum_until(a, 6);
	return bt_short(h ^ h >> 14 ^ h >> 28);
}

static void set_state(int s)
{
	bt_state = s;
	state_t = clock_ms();
	bt_rev++;
}

static void post(int e)
{
	if (e == BTE_VOLUME && er != ew && evs[(ew - 1) & 7] == e)
		return;
	if ((uint8_t)(ew - er) == 8) /* nobody listened: the newest matter */
		er++;
	evs[ew++ & 7] = (uint8_t)e;
}

static void push(int op, const uint8_t *d, int n)
{
	for (uint8_t i = (uint8_t)(qr + waiting); i != qw; i++) /* already waiting its turn */
		if (q[i & 7].op == op && q[i & 7].len == n && (!n || !memcmp(q[i & 7].d, d, (size_t)n)))
			return;
	if ((uint8_t)(qw - qr) == 8)
		return;
	struct cmd *c = &q[qw & 7];
	c->op = (uint8_t)op;
	c->len = (uint8_t)n;
	if (n)
		memcpy(c->d, d, (size_t)n);
	qw++;
}

static void push1(int op, int v)
{
	uint8_t b = (uint8_t)v;
	push(op, &b, 1);
}

static void transmit(const struct cmd *c)
{
	uint8_t b[16], sum = 0;
	int n = 0;
	b[n++] = 0xaa;
	b[n++] = 0;
	b[n++] = (uint8_t)(c->len + 1);
	b[n++] = c->op;
	memcpy(b + n, c->d, c->len);
	n += c->len;
	for (int i = 1; i < n; i++)
		sum = (uint8_t)(sum + b[i]);
	b[n++] = (uint8_t)-sum;
	bt_hw_tx(b, n);
	bt_note(1, c->op);
	bt_stat[7]++;
	sent_t = clock_ms();
	waiting = 1;
}

/* the module answered this command */
static void done(int op)
{
	if (waiting && op == q[qr & 7].op) {
		waiting = tries = dead = resets = 0;
		qr++;
	}
}

static int find(const uint8_t *a)
{
	for (int i = 0; i < bt_ndev; i++)
		if (!memcmp(bt_devs[i].addr, a, 6))
			return i;
	return -1;
}

static void set_name(struct bt_dev *d, const uint8_t *s, int n)
{
	if (n > (int)sizeof(d->name) - 1) {
		n = sizeof(d->name) - 1;
		while (n > 0 && (s[n] & 0xc0) == 0x80) /* not in the middle of a letter */
			n--;
	}
	while (n > 0 && (!s[n - 1] || s[n - 1] == ' '))
		n--;
	if (n <= 0 || !s[0])
		return;
	memcpy(d->name, s, (size_t)n);
	d->name[n] = 0;
	for (int i = 0; i < n; i++)
		if ((uint8_t)d->name[i] < ' ')
			d->name[i] = ' ';
}

/* Adds or updates a device. When the list is full an unpaired one makes room for a paired one. */
static int add(const uint8_t *a, const uint8_t *name, int n, int paired)
{
	int i = find(a);
	if (i < 0) {
		if (bt_ndev < BT_MAX) {
			i = bt_ndev++;
		} else {
			for (i = BT_MAX - 1; i >= 0 && (bt_devs[i].paired || i == bt_cur || i == want); i--)
				;
			if (!paired || i < 0)
				return -1;
		}
		memset(&bt_devs[i], 0, sizeof(bt_devs[i]));
		memcpy(bt_devs[i].addr, a, 6); /* no name yet */
	}
	if (paired)
		bt_devs[i].paired = 1;
	set_name(&bt_devs[i], name, n);
	bt_rev++;
	return i;
}

const char *bt_name(int i) { return bt_devs[i].name[0] ? bt_devs[i].name : "Bluetooth device"; }

const char *bt_awaited(void)
{
	int i = find(back);
	return i < 0 ? "Headphones" : bt_name(i);
}

/* a paired device always gets a place: with ten others known, the last one makes room */
static int place(const uint8_t *a)
{
	int i = add(a, 0, 0, 1);
	if (i < 0) {
		bt_devs[BT_MAX - 1].paired = 0;
		i = add(a, 0, 0, 1);
	}
	return i < 0 ? BT_MAX - 1 : i;
}

static void start_connect(int i)
{
	want = -1;
	bt_cur = i;
	ctrl = quit = 0;
	held = bt_state == BT_SCANNING; /* the module connects only once its search has ended */
	if (!held)
		push(C_CONNECT, bt_devs[i].addr, 6);
	set_state(BT_CONNECTING);
}

static void start_scan(void)
{
	static const uint8_t p[3] = { 15, 12, 3 }; /* as in the original system: duration and result limits */
	int k = 0; /* drop old finds, keep paired ones */
	want_scan = 0;
	for (int i = 0; i < bt_ndev; i++)
		if (bt_devs[i].paired)
			bt_devs[k++] = bt_devs[i];
	bt_ndev = k;
	push(C_INQ, p, 3);
	set_state(BT_SCANNING);
}

static void drop(int i)
{
	memmove(&bt_devs[i], &bt_devs[i + 1], (size_t)(bt_ndev - i - 1) * sizeof(bt_devs[0]));
	bt_ndev--;
}

/* The connection, or the try for one, has ended. */
static void gone(void)
{
	int was = bt_state, next = want >= 0 || want_scan;
	if (quit && bt_cur >= 0 && !bt_devs[bt_cur].paired && want != bt_cur) { /* forgotten while it was connected */
		drop(bt_cur);
		want = (int8_t)(want - (want > bt_cur)); /* the one chosen meanwhile has moved up */
	}
	bt_cur = -1;
	bt_abs = key = ctrl = held = ask_vol = 0;
	vol_pending = -1;
	set_state(BT_IDLE);
	if (was == BT_CONNECTED) {
		if (want >= 0 || (next && !quit)) {
			bt_away = BTA_MOVED;
			if (want >= 0)
				memcpy(back, bt_devs[want].addr, 6);
			post(BTE_MOVED);
		} else if (quit) {
			bt_away = BTA_NONE;
			post(BTE_OFF);
		} else {
			bt_away = BTA_LOST;
			bt_retry = 1;
			retry_t = clock_ms();
			post(BTE_LOST);
		}
	} else if (!next && !quit) {
		if (!bt_retry) {
			post(BTE_FAILED);
		} else if (++bt_retry > BT_TRIES) {
			bt_retry = 0;
			post(BTE_GIVEUP);
		} else {
			retry_t = clock_ms();
		}
	}
	quit = 0;
}

static void link_up(const uint8_t *a)
{
	if (quit_t && clock_ms() - quit_t < 5000) { /* it came through just as the user called it off */
		push1(C_DISCONNECT, 0);
		ctrl = 0;
		if (bt_state == BT_CONNECTING && !quit) {
			bt_cur = -1;
			set_state(BT_IDLE);
		}
		return;
	}
	if (bt_state == BT_SCANNING)
		push1(C_INQ_STOP, 0);
	bt_cur = place(a);
	memcpy(back, a, 6);
	bt_mark = bt_sum(a);
	bt_abs = held = want_scan = autoconn = alone = 0;
	want = -1;
	ask_vol = 1;
	up_t = clock_ms();
	set_state(BT_CONNECTED);
	post(bt_away ? BTE_BACK : BTE_CONNECTED);
	bt_away = bt_retry = 0;
}

static void link_event(int s, const uint8_t *a)
{
	int other = bt_state == BT_CONNECTED && bt_cur >= 0 && memcmp(bt_devs[bt_cur].addr, a, 6);
	/* The buttons of another one tell that it took over, too, once those of the one before have gone: then the messages
	 * about the sound were missed. */
	if (s == L_UP ? other || bt_state != BT_CONNECTED : s == L_CTRL_UP && other && !ctrl) {
		if (other)
			gone();
		link_up(a);
	}
	if (s == L_CTRL_UP) {
		if (bt_state == BT_CONNECTED) {
			ask_vol = 0;
			push(C_GETVOL, 0, 0);
		} else if (bt_state == BT_IDLE && !quit_t) { /* the sound normally follows at once */
			bt_cur = place(a);
			set_state(BT_CONNECTING);
		}
		ctrl = 1;
		ctrl_t = clock_ms();
	} else if (s == L_CTRL_DOWN) {
		ctrl = 0; /* the sound is not to be expected any more */
	} else if (s == L_DOWN) {
		int i = find(a);
		done(C_DISCONNECT);
		if ((bt_state == BT_CONNECTED || (bt_state == BT_CONNECTING && !held)) && (i < 0 || bt_cur < 0 || i == bt_cur))
			gone();
	} else if (s == L_FAILED && bt_state == BT_CONNECTING && !held) {
		done(C_CONNECT);
		gone();
	} else if (s == L_TRYING) {
		done(C_CONNECT);
		if (bt_state == BT_IDLE && (find(a) >= 0 || clock_ms() - boot_t < 500)) { /* a known device is calling us; at first their list is still on its way */
			bt_cur = place(a);
			ctrl = 0; /* left from an earlier connection */
			set_state(BT_CONNECTING);
		}
	}
}

/* The module started afresh: whatever it was doing is over, and it must be set up again. */
static void module_restarted(void)
{
	if (bt_state == BT_CONNECTED || bt_state == BT_CONNECTING)
		gone();
	qr = qw = waiting = tries = dead = 0;
	set_state(BT_STARTING);
}

/* Something answers the search: its address, how strong it is, three bytes of class, its name */
static void found(const uint8_t *p, int n)
{
	int major = p[8] & 0x1f;
	if (major != 1 && major != 2) /* leave out computers and phones */
		add(p, p + 10, n - 10, 0);
}

/* The search is over: what had to wait for that is connected now */
static void search_over(void)
{
	if (held && bt_state == BT_CONNECTING) {
		held = 0;
		push(C_CONNECT, bt_devs[bt_cur].addr, 6);
	}
	if (bt_state == BT_SCANNING)
		set_state(BT_IDLE);
}

/* A device says what it is called: n bytes, behind its address in p */
static void named(const uint8_t *p, int n)
{
	int i = find(p);
	if (i >= 0) {
		set_name(&bt_devs[i], p + 6, n);
		bt_rev++;
	}
}

/* So loud are the headphones. Changed: somebody has used their own buttons, if it is not the echo of what was sent */
static void as_loud(int level, int changed)
{
	bt_abs = 1;
	bt_vol = level;
	ask_vol = 0;
	if (changed && clock_ms() - vol_t > 600)
		post(BTE_VOLUME);
}

static void frame(int op, const uint8_t *p, int n)
{
	bt_stat[1]++;
	bt_stat[5] = (uint32_t)op;
	bt_note(op == R_ACK && n ? 2 : 0, op == R_ACK && n ? p[0] : op);
	if (op != R_ACK)
		done(op == R_FOUND ? C_INQ : op == R_VOL || op == R_PAIRED || op == R_CANCELLED || op == R_VERSION ? op : -1);
	switch (op) {
	case R_ACK:
		if (n && waiting && p[0] == q[qr & 7].op) {
			bt_stat[3]++;
			done(p[0]);
		}
		ready = 1;
		break;
	case R_KEY: /* pass-through codes */
		if (n && bt_state == BT_CONNECTED) /* play and pause both switch over, as in the original system */
			key = p[0] == 0x44 || p[0] == 0x46 ? KEY_PLAY : p[0] == 0x4b ? KEY_NEXT : p[0] == 0x4c ? KEY_PREV : key;
		break;
	case R_LINK:
		if (n >= 8) {
			bt_stat[6] = p[0] | 0x100u | (uint32_t)p[1] << 16;
			bt_note(3, p[1]);
			link_event(p[0], p + 2);
		}
		break;
	case R_FOUND:
		if (n >= 10 && bt_state == BT_SCANNING)
			found(p, n);
		break;
	case R_INQ_END: search_over(); break;
	case R_NAME:
		if (n > 6)
			named(p, n - 6);
		break;
	case R_READY:
		if (bt_state > BT_STARTING && clock_ms() - boot_t > 1000)
			module_restarted();
		/* fall through */
	case R_VERSION:
		ready = 1;
		break;
	case R_VOL:
	case R_VOL_CHANGED:
		if (bt_state == BT_CONNECTED && n && p[0] < 0x80)
			as_loud(p[0], op == R_VOL_CHANGED);
		break;
	case R_CANCELLED:
		if (n && !p[0] && bt_state == BT_CONNECTING && (quit || want >= 0 || want_scan))
			gone();
		break;
	case R_PAIRED:
		if (n >= 8 && p[0])
			add(p + 2, p + 8, n - 8, 1);
		break;
	}
}

/* Takes complete messages out of rx. drop: what is there is not going to be completed. */
static HITEXT void parse(int drop)
{
	while (rxn) {
		int len = rxn >= 3 ? rx[1] << 8 | rx[2] : 1;
		if (!drop && rx[0] == 0xaa && len >= 1 && len <= (int)sizeof(rx) - 4) {
			if (rxn < 3 || rxn < len + 4)
				return;
			uint8_t sum = 0;
			for (int i = 1; i < len + 4; i++)
				sum = (uint8_t)(sum + rx[i]);
			if (!sum) {
				frame(rx[3], rx + 4, len - 1);
				rxn = (int16_t)(rxn - (len + 4));
				memmove(rx, rx + len + 4, (size_t)rxn);
				continue;
			}
		}
		/* not a message: go on at the next possible start inside what we have */
		bt_stat[2]++;
		drop = 0;
		int i = 1;
		while (i < rxn && rx[i] != 0xaa)
			i++;
		rxn = (int16_t)(rxn - i);
		memmove(rx, rx + i, (size_t)rxn);
	}
}

static void rx_byte(uint8_t b)
{
	bt_stat[0]++;
	if (!rxn && b != 0xaa)
		return;
	rx[rxn++] = b;
	parse(0);
}

/* bt_hw_off() waits. The sound goes on meanwhile, and who feeds it asks bt_poll() for the headphones (guard.c): so what comes after it is
 * settled before, and nothing is done twice. */
static void give_up(void)
{
	bt_retry = 0;
	set_state(BT_ERROR);
	if (bt_away)
		post(BTE_GIVEUP);
}

/* No sign of life although we asked repeatedly: switch the module off and on again. */
static void power_cycle(void)
{
	module_restarted();
	cut = ++resets <= 3;
	if (!cut)
		give_up();
	bt_hw_off();
	rxn = ready = 0;
}

/* a new round of tries */
static void look_again(void)
{
	static const uint8_t nobody[6];
	bt_retry = 1;
	autoconn |= !memcmp(back, nobody, 6);
}

static void bt_start(void)
{
	static const uint8_t on[2] = { 1, 1 };
	qr = qw = waiting = tries = dead = 0;
	push1(C_VERSION, 2); /* the original system sends these three at every start */
	push(C_MODE, on, 2);
	push1(C_PAIRED, 0xff);
	autoconn |= !bt_away && !alone;
	boot_t = retry_t = clock_ms();
	if (bt_away && !bt_retry)
		look_again();
	set_state(BT_IDLE);
}

static void idle(uint32_t now)
{
	if (want >= 0) {
		start_connect(want);
	} else if (want_scan) {
		start_scan();
	} else if (bt_retry && !autoconn) {
		if (now - retry_t > pause_s[bt_retry - 1] * 1000u && qr == qw) {
			start_connect(place(back));
		}
	} else if (autoconn && now - state_t > 500 && now - sent_t > 200 && qr == qw) { /* the paired list has arrived; a busy player asks late */
		int i = -1, known = 0, one = -1;
		autoconn = 0;
		for (int k = 0; k < bt_ndev; k++)
			if (bt_devs[k].paired) {
				known++;
				one = k;
				if (bt_sum(bt_devs[k].addr) == bt_mark)
					i = k;
			}
		if (i < 0 && known == 1) /* never used with this card, but there is no doubt */
			i = one;
		if (i >= 0) {
			memcpy(back, bt_devs[i].addr, 6);
			start_connect(i);
		} else if (bt_away) { /* there is nobody to wait for */
			bt_retry = 0;
			bt_rev++; /* Home said that it waits */
			post(BTE_GIVEUP);
		}
	}
}

static void receive(void)
{
	int c;
	uint32_t now = clock_ms();
	for (int n = 0; n < 512 && (c = bt_hw_rx()) >= 0; n++) {
		rx_byte((uint8_t)c);
		rx_t = now;
	}
	if (rxn && now - rx_t > 60) /* noise that looked like the start of a long message */
		parse(1);
}

/* A command had no answer in time: it is sent again, and after three times the next one. 1 = the module begins anew */
static int unanswered(void)
{
	waiting = 0;
	bt_stat[4]++;
	if (++tries < 3)
		return 0;
	int op = q[qr++ & 7].op;
	tries = 0;
	dead = (uint8_t)(dead + (op == C_CONNECT || op == C_INQ ? 2 : 1)); /* without these nothing works */
	if (bt_state == BT_STARTING || bt_state == BT_CONNECTED || dead < 2) /* never cut off a song */
		return 0;
	power_cycle();
	return 1;
}

/* ---------- what there is to do in each state, also if the module says nothing ---------- */

static void starting(uint32_t age)
{
	if (ready) {
		bt_start();
	} else if (age > 6000) {
		give_up();
		bt_hw_off();
	} else if (age > 700 && qr == qw) {
		push1(C_VERSION, 0);
	}
}

static void scanning(uint32_t age)
{
	if (age <= 25000)
		return;
	push1(C_INQ_STOP, 0);
	push1(C_DISCONNECT, 0); /* without a word from the module it may be connected, and we do not know */
	set_state(BT_IDLE);
}

static void connecting(uint32_t now, uint32_t age)
{
	if (held && age > 1500) { /* the end of the search was not reported */
		held = 0;
		push(C_CONNECT, bt_devs[bt_cur].addr, 6);
	}
	if (quit || want >= 0 || want_scan) {
		if (now - asked_t > 2000)
			gone();
	} else if (ctrl && now - ctrl_t > 3000 && bt_cur >= 0) { /* only its message can have been missed */
		link_up(bt_devs[bt_cur].addr);
	} else if (age > (bt_retry ? RETRY_MS : 20000u)) {
		push(C_CANCEL, 0, 0);
		push1(C_DISCONNECT, 0); /* the same */
		gone();
	}
}

static void connected(uint32_t now)
{
	if ((quit || want >= 0 || want_scan) && now - asked_t > 3000) {
		gone();
	} else if (ask_vol && now - up_t > 2000) {
		ask_vol = 0;
		push(C_GETVOL, 0, 0);
	} else if (vol_pending >= 0 && qr == qw) { /* only the newest value matters */
		push1(C_SETVOL, vol_pending);
		vol_pending = -1;
	}
}

HITEXT void bt_poll(void)
{
	if (bt_state == BT_OFF || bt_state == BT_ERROR)
		return;
	if (cut) { /* leave it without power for a moment */
		if (clock_ms() - state_t < 300)
			return;
		cut = 0;
		bt_hw_on();
		set_state(BT_STARTING);
	}
	receive();
	uint32_t now = clock_ms();
	if (quit_t && now - quit_t >= 5000)
		quit_t = 0;
	if (waiting && now - sent_t > 400 && unanswered())
		return;
	if (!waiting && qr != qw)
		transmit(&q[qr & 7]);
	uint32_t age = now - state_t;
	switch (bt_state) {
	case BT_STARTING:
		starting(age);
		break;
	case BT_IDLE:
		idle(now);
		break;
	case BT_SCANNING:
		scanning(age);
		break;
	case BT_CONNECTING:
		connecting(now, age);
		break;
	case BT_CONNECTED:
		connected(now);
		break;
	}
}

void bt_power(int on)
{
	if (on == (bt_state != BT_OFF && bt_state != BT_ERROR))
		return;
	int was = bt_state;
	qr = qw = waiting = tries = dead = resets = 0;
	rxn = ready = autoconn = alone = 0;
	bt_abs = key = ctrl = held = ask_vol = want_scan = quit = 0;
	want = -1;
	bt_cur = vol_pending = -1;
	quit_t = 0;
	if (on) {
		bt_ndev = 0;
		cut = 0;
		bt_hw_on();
		set_state(BT_STARTING);
	} else {
		static const struct cmd off = { 0, C_POWEROFF, { 0 } };
		if (was == BT_CONNECTED)
			post(BTE_OFF);
		bt_away = bt_retry = 0;
		set_state(BT_OFF);
		if (!cut) {
			transmit(&off);
			waiting = 0;
			bt_hw_off();
		}
		cut = 0;
	}
}

AT_START void bt_await(void)
{
	bt_power(1);
	bt_away = BTA_LAST;
	look_again();
}

/* Leaves whatever is going on; want, want_scan or quit says what comes after it. */
static void leave(void)
{
	autoconn = 0;
	bt_retry = 0;
	asked_t = clock_ms();
	if (bt_state == BT_CONNECTED) {
		push1(C_DISCONNECT, 0);
	} else if (bt_state == BT_CONNECTING) {
		if (held)
			gone();
		else
			push(C_CANCEL, 0, 0);
	}
}

void bt_scan(void)
{
	if (bt_state < BT_IDLE || bt_state == BT_SCANNING || bt_state == BT_ERROR)
		return;
	want = -1;
	want_scan = 1;
	quit_t = 0;
	bt_rev++;
	leave();
}

void bt_connect(int i)
{
	if (i < 0 || i >= bt_ndev || bt_state < BT_IDLE || bt_state == BT_ERROR)
		return;
	if (i == bt_cur && !quit && want < 0 && !want_scan && !bt_retry) /* there already, or on the way */
		return;
	quit_t = 0;
	if (bt_away)
		memcpy(back, bt_devs[i].addr, 6);
	if (bt_state == BT_SCANNING) {
		autoconn = bt_retry = 0;
		push1(C_INQ_STOP, 0);
		start_connect(i);
	} else {
		want = (int8_t)i;
		want_scan = 0;
		leave();
	}
	bt_rev++;
}

void bt_disconnect(void)
{
	want = -1;
	want_scan = 0;
	bt_away = 0;
	alone = 1;
	if (bt_state == BT_CONNECTED || bt_state == BT_CONNECTING) {
		quit = 1;
		quit_t = clock_ms() ? clock_ms() : 1;
	}
	leave();
	bt_rev++;
}

void bt_stop(void)
{
	if (bt_retry && bt_state == BT_CONNECTING) {
		bt_disconnect();
	} else {
		bt_away = bt_retry = autoconn = 0;
		alone = 1;
		bt_rev++;
	}
}

void bt_reconnect(void)
{
	if (!bt_away || (bt_retry && bt_state == BT_CONNECTING))
		return;
	retry_t = clock_ms() - pause_s[0] * 1000u; /* the first try at once */
	if (bt_state == BT_OFF || bt_state == BT_ERROR)
		bt_power(1);
	else if (bt_state == BT_SCANNING) {
		push1(C_INQ_STOP, 0);
		set_state(BT_IDLE);
		retry_t = clock_ms();
	}
	look_again();
	bt_rev++;
}

void bt_forget(int i)
{
	if (i < 0 || i >= bt_ndev || bt_state < BT_IDLE || bt_state == BT_SCANNING || bt_state == BT_ERROR)
		return;
	if (bt_away && !memcmp(bt_devs[i].addr, back, 6))
		bt_stop();
	want = -1;
	if (i == bt_cur)
		bt_disconnect();
	push(C_FORGET, bt_devs[i].addr, 6);
	if (bt_sum(bt_devs[i].addr) == bt_mark)
		bt_mark = 0;
	if (i != bt_cur) {
		drop(i);
		if (bt_cur > i)
			bt_cur--;
	} else {
		bt_devs[i].paired = 0;
	}
	bt_rev++;
}

void bt_set_volume(int v)
{
	vol_t = clock_ms();
	bt_vol = v < 0 ? 0 : v > 127 ? 127 : v;
	if (bt_abs)
		vol_pending = (int16_t)bt_vol;
}

uint32_t bt_idle_ms(void) { return autoconn ? 0 : clock_ms() - state_t; }
int bt_event(void) { return er == ew ? BTE_NONE : evs[er++ & 7]; }
int bt_key(void) { int k = key; key = 0; return k; }
