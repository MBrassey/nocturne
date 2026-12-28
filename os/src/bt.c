/* Frame: AA len_hi len_lo op payload.. checksum; len counts op + payload, all bytes after AA sum to 0.
 * The module acknowledges every command with op 0 (payload: the command's op). */
#include <string.h>
#include "bt.h"
#include "keys.h"
#include "lcd.h"

/* commands */
enum { C_INQ = 0x00, C_INQ_STOP = 0x01, C_CONNECT = 0x03, C_DISCONNECT = 0x04, C_VERSION = 0x06,
	C_POWEROFF = 0x24, C_GETVOL = 0x25, C_SETVOL = 0x26, C_CANCEL = 0x29, C_PAIRED = 0x2a, C_FORGET = 0x2b,
	C_MODE = 0x30 };
/* replies and events */
enum { R_ACK = 0x00, R_KEY = 0x01, R_LINK = 0x02, R_FOUND = 0x03, R_INQ_END = 0x04, R_NAME = 0x05, R_VERSION = 0x06,
	R_READY = 0x23, R_VOL = 0x25, R_VOL_CHANGED = 0x26, R_CANCELLED = 0x29, R_PAIRED = 0x2a };
enum { L_UP, L_DOWN, L_CTRL_UP, L_CTRL_DOWN, L_FAILED, L_TRYING };

struct bt_dev bt_devs[BT_MAX];
int bt_ndev, bt_state, bt_cur = -1, bt_abs, bt_vol;
uint32_t bt_rev;
uint8_t bt_last[6];
volatile uint32_t bt_stat[8]; /* rx bytes, frames, bad, acks, timeouts, last op, last link state, tx frames */

static struct cmd { uint8_t len, op, d[8]; } q[8];
static uint8_t qr, qw, waiting, tries;
static uint32_t sent_t, state_t, vol_t;
static int event, key, want = -1, ready, autoconn, vol_pending = -1;
static uint8_t rx[80];
static int rxn;

/* last messages both ways, for reading over USB: time << 12 | sent << 8 | op */
volatile uint32_t bt_log[48];
static unsigned logn;
void bt_note(int sent, int op) { bt_log[logn++ % 48] = clock_ms() << 12 | (uint32_t)sent << 8 | (uint32_t)op; }

static void set_state(int s)
{
	bt_state = s;
	state_t = clock_ms();
	bt_rev++;
}

static void push(int op, const uint8_t *d, int n)
{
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

static int find(const uint8_t *a)
{
	for (int i = 0; i < bt_ndev; i++)
		if (!memcmp(bt_devs[i].addr, a, 6))
			return i;
	return -1;
}

static void set_name(struct bt_dev *d, const uint8_t *s, int n)
{
	if (n > (int)sizeof(d->name) - 1)
		n = sizeof(d->name) - 1;
	while (n > 0 && (!s[n - 1] || s[n - 1] == ' '))
		n--;
	if (n <= 0 || !s[0])
		return;
	memcpy(d->name, s, (size_t)n);
	d->name[n] = 0;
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
		memcpy(bt_devs[i].addr, a, 6);
		strcpy(bt_devs[i].name, "Bluetooth device");
	}
	if (paired)
		bt_devs[i].paired = 1;
	set_name(&bt_devs[i], name, n);
	bt_rev++;
	return i;
}

static void start_connect(int i)
{
	want = -1;
	bt_cur = i;
	push(C_CONNECT, bt_devs[i].addr, 6);
	set_state(BT_CONNECTING);
}

static void link_event(int s, const uint8_t *a)
{
	bt_stat[6] = (uint32_t)s | 0x100;
	if (s == L_UP || s == L_CTRL_UP) {
		if (bt_state != BT_CONNECTED) {
			bt_cur = add(a, 0, 0, 1);
			memcpy(bt_last, a, 6);
			bt_abs = 0;
			want = -1;
			set_state(BT_CONNECTED);
			event = BTE_CONNECTED;
		}
		push(C_GETVOL, 0, 0);
	} else if (s == L_DOWN) {
		if (bt_state == BT_CONNECTED)
			event = BTE_LOST;
		if (bt_state == BT_CONNECTED || bt_state == BT_CONNECTING) {
			bt_cur = -1;
			bt_abs = 0;
			set_state(BT_IDLE);
		}
	} else if (s == L_FAILED && bt_state == BT_CONNECTING) {
		bt_cur = -1;
		event = BTE_FAILED;
		set_state(BT_IDLE);
	} else if (s == L_TRYING && bt_state == BT_IDLE) { /* a known device is calling us */
		bt_cur = find(a);
		set_state(BT_CONNECTING);
	}
}

static void frame(int op, const uint8_t *p, int n)
{
	bt_stat[1]++;
	bt_stat[5] = (uint32_t)op;
	bt_note(op == R_ACK && n ? 2 : 0, op == R_ACK && n ? p[0] : op);
	switch (op) {
	case R_ACK:
		if (n && waiting && p[0] == q[qr & 7].op) {
			bt_stat[3]++;
			waiting = tries = 0;
			qr++;
		}
		ready = 1;
		break;
	case R_KEY: /* pass-through codes */
		key = n < 1 ? 0 : p[0] == 0x44 || p[0] == 0x45 || p[0] == 0x46 ? KEY_PLAY
			: p[0] == 0x4b ? KEY_NEXT : p[0] == 0x4c ? KEY_PREV : 0;
		break;
	case R_LINK:
		if (n >= 8)
			link_event(p[0], p + 2);
		break;
	case R_FOUND: /* addr, signal, 3-byte class, name */
		if (n >= 10 && bt_state == BT_SCANNING) {
			int major = p[8] & 0x1f;
			if (major != 1 && major != 2) /* leave out computers and phones */
				add(p, p + 10, n - 10, 0);
		}
		break;
	case R_INQ_END:
		if (bt_state == BT_SCANNING)
			set_state(BT_IDLE);
		break;
	case R_NAME: {
		int i = n > 6 ? find(p) : -1;
		if (i >= 0) {
			set_name(&bt_devs[i], p + 6, n - 6);
			bt_rev++;
		}
		break;
	}
	case R_VERSION:
	case R_READY:
		ready = 1;
		break;
	case R_VOL:
	case R_VOL_CHANGED:
		if (n && p[0] < 0x80) {
			bt_abs = 1;
			bt_vol = p[0];
			if (op == R_VOL_CHANGED && clock_ms() - vol_t > 600)
				event = BTE_VOLUME;
		}
		break;
	case R_CANCELLED:
		if (n && !p[0] && bt_state == BT_CONNECTING) {
			bt_cur = -1;
			set_state(BT_IDLE);
		}
		break;
	case R_PAIRED:
		if (n >= 8 && p[0])
			add(p + 2, p + 8, n - 8, 1);
		break;
	}
}

static void rx_byte(uint8_t b)
{
	bt_stat[0]++;
	if (!rxn && b != 0xaa)
		return;
	rx[rxn++] = b;
	for (;;) {
		int len = rxn >= 3 ? rx[1] << 8 | rx[2] : 1;
		if (len >= 1 && len <= (int)sizeof(rx) - 4) {
			if (rxn < 3 || rxn < len + 4)
				return;
			uint8_t sum = 0;
			for (int i = 1; i < len + 4; i++)
				sum = (uint8_t)(sum + rx[i]);
			if (!sum) {
				frame(rx[3], rx + 4, len - 1);
				rxn = 0;
				return;
			}
		}
		/* not a frame: resume at the next possible start inside what we have */
		bt_stat[2]++;
		int i = 1;
		while (i < rxn && rx[i] != 0xaa)
			i++;
		rxn -= i;
		memmove(rx, rx + i, (size_t)rxn);
		if (!rxn)
			return;
	}
}

void bt_poll(void)
{
	int c;
	uint32_t now = clock_ms();
	if (bt_state == BT_OFF || bt_state == BT_ERROR)
		return;
	while ((c = bt_hw_rx()) >= 0)
		rx_byte((uint8_t)c);
	now = clock_ms();
	if (waiting && now - sent_t > 400) {
		waiting = 0;
		bt_stat[4]++;
		if (++tries >= 3) { /* give up on this one */
			tries = 0;
			qr++;
		}
	}
	if (!waiting && qr != qw)
		transmit(&q[qr & 7]);
	uint32_t age = now - state_t;
	if (bt_state == BT_STARTING) {
		if (ready) {
			static const uint8_t on[2] = { 1, 1 };
			qr = qw;
			waiting = tries = 0;
			push(C_MODE, on, 2);
			push1(C_PAIRED, 0xff);
			autoconn = 1;
			set_state(BT_IDLE);
		} else if (age > 6000) {
			bt_hw_off();
			set_state(BT_ERROR);
		} else if (age > 700 && qr == qw) {
			push1(C_VERSION, 0);
		}
		return;
	}
	if (bt_state == BT_IDLE) {
		if (want >= 0) {
			start_connect(want);
		} else if (autoconn && age > 500 && qr == qw) { /* the paired list has arrived */
			int i = find(bt_last);
			autoconn = 0;
			if (i >= 0)
				start_connect(i);
		}
	} else if (bt_state == BT_SCANNING && age > 25000) {
		push1(C_INQ_STOP, 0);
		set_state(BT_IDLE);
	} else if (bt_state == BT_CONNECTING && age > 20000) {
		push(C_CANCEL, 0, 0);
		bt_cur = -1;
		event = BTE_FAILED;
		set_state(BT_IDLE);
	}
	if (vol_pending >= 0 && qr == qw && bt_state == BT_CONNECTED) { /* only the newest value matters */
		push1(C_SETVOL, vol_pending);
		vol_pending = -1;
	}
}

void bt_power(int on)
{
	if (on == (bt_state != BT_OFF && bt_state != BT_ERROR))
		return;
	qr = qw = waiting = tries = 0;
	rxn = ready = autoconn = 0;
	want = bt_cur = vol_pending = -1;
	key = bt_abs = 0;
	if (on) {
		bt_ndev = 0;
		bt_hw_on();
		set_state(BT_STARTING);
	} else {
		static const struct cmd off = { 0, C_POWEROFF, { 0 } };
		if (bt_state == BT_CONNECTED)
			event = BTE_LOST;
		transmit(&off);
		waiting = 0;
		bt_hw_off();
		set_state(BT_OFF);
	}
}

void bt_scan(void)
{
	static const uint8_t p[3] = { 15, 12, 3 }; /* as stock: duration and result limits */
	if (bt_state != BT_IDLE)
		return;
	autoconn = 0;
	int k = 0; /* drop old finds, keep paired ones */
	for (int i = 0; i < bt_ndev; i++)
		if (bt_devs[i].paired)
			bt_devs[k++] = bt_devs[i];
	bt_ndev = k;
	push(C_INQ, p, 3);
	set_state(BT_SCANNING);
}

void bt_connect(int i)
{
	if (i < 0 || i >= bt_ndev || (bt_state == BT_CONNECTED && i == bt_cur))
		return;
	autoconn = 0;
	if (bt_state == BT_SCANNING) {
		push1(C_INQ_STOP, 0);
		start_connect(i);
	} else if (bt_state == BT_IDLE) {
		start_connect(i);
	} else if (bt_state == BT_CONNECTED) {
		want = i;
		push1(C_DISCONNECT, 0);
	}
}

void bt_disconnect(void)
{
	want = -1;
	autoconn = 0;
	if (bt_state == BT_CONNECTED)
		push1(C_DISCONNECT, 0);
	else if (bt_state == BT_CONNECTING)
		push(C_CANCEL, 0, 0);
}

void bt_forget(int i)
{
	if (i < 0 || i >= bt_ndev || bt_state == BT_SCANNING || bt_state == BT_CONNECTING)
		return;
	if (i == bt_cur)
		push1(C_DISCONNECT, 0);
	push(C_FORGET, bt_devs[i].addr, 6);
	if (!memcmp(bt_devs[i].addr, bt_last, 6))
		memset(bt_last, 0, 6);
	if (i != bt_cur) {
		memmove(&bt_devs[i], &bt_devs[i + 1], (size_t)(bt_ndev - i - 1) * sizeof(bt_devs[0]));
		bt_ndev--;
		if (bt_cur > i)
			bt_cur--;
	} else {
		bt_devs[i].paired = 0;
	}
	want = -1;
	bt_rev++;
}

void bt_set_volume(int v)
{
	vol_t = clock_ms();
	bt_vol = v < 0 ? 0 : v > 127 ? 127 : v;
	if (bt_abs)
		vol_pending = bt_vol;
}

uint32_t bt_idle_ms(void) { return clock_ms() - state_t; }
int bt_event(void) { int e = event; event = BTE_NONE; return e; }
int bt_key(void) { int k = key; key = 0; return k; }

void bt_raw(uint32_t w0, uint32_t w1)
{
	uint8_t b[8];
	memcpy(b, &w0, 4);
	memcpy(b + 4, &w1, 4);
	if (b[0] <= 6)
		push(b[1], b + 2, b[0]);
}
