/* Host test of src/bt.c against a model of the Bluetooth module and three headphones. SEED=n: other sessions.
 * Random sessions: somebody connects, disconnects, forgets and searches, headphones go out of reach and come back or call by
 * themselves, the module loses messages, garbles them, falls silent or starts afresh. Once that is over, it has to work again
 * with nothing but another try to connect: nobody should have to switch Bluetooth off and on. */
#include <stdio.h>
#include <stdlib.h>
#include "../src/bt.c"

static uint32_t now_ms = 5000;
volatile uint32_t *sim_reg(uint32_t a) { (void)a; static volatile uint32_t r; return &r; }
uint32_t clock_ms(void) { return now_ms; }
uint32_t cycles(void) { return now_ms * 96000u; }
uint32_t sum_until(const void *from, unsigned n) /* as in settings.c */
{
	uint32_t h = 2166136261u;
	for (const uint8_t *p = from; n--; p++)
		h = (h ^ *p) * 16777619u;
	return h;
}
static int rnd(int n) { return rand() % n; }

static int seed, step_by_step, misled;
static void bad(const char *what)
{
	printf("FAIL session %d at %u ms: %s (state %d away %d retry %d current %d chosen %d of %d)\n", seed, now_ms, what, bt_state, bt_away, bt_retry, bt_cur, want, bt_ndev);
	exit(1);
}
#define LOG(...) do { if (step_by_step) { printf("%u ", now_ms); printf(__VA_ARGS__); } } while (0)

/* ---- the module and the headphones A, B and C */
static const uint8_t addr[3][6] = { { 1, 1, 1, 1, 1, 1 }, { 2, 2, 2, 2, 2, 2 }, { 3, 3, 3, 3, 3, 3 } };
enum { COMES_UP = 100 }; /* L_UP, and only then does the module have the connection */
static int on, linked, joining, searching, known[3], reach[3]; /* linked, joining: which, or -1 */
static int loses, garbles, mute, slow, last_connect;
static struct { uint32_t at; uint8_t op, n, d[48]; } ev[128]; /* what it will say */
static uint8_t in[65536];
static unsigned ih, it;

static void say(int ms, int op, const void *d, int n)
{
	for (int i = 0; i < 128; i++)
		if (!ev[i].at) {
			ev[i].at = now_ms + 1 + (uint32_t)ms;
			ev[i].op = (uint8_t)op;
			ev[i].n = (uint8_t)n;
			memcpy(ev[i].d, d, (size_t)n);
			return;
		}
}

static void unsay(int op)
{
	for (int i = 0; i < 128; i++)
		if (ev[i].op == op)
			ev[i].at = 0;
}

static void say_link(int ms, int what, int i)
{
	uint8_t d[8] = { (uint8_t)what, (uint8_t)rnd(20) };
	memcpy(d + 2, addr[i], 6);
	say(ms, R_LINK, d, 8);
}

static void begin(void)
{
	linked = joining = -1;
	searching = 0;
	memset(ev, 0, sizeof(ev));
	say(300, R_READY, "", 0);
}

static void link_ends(int ms)
{
	if (linked < 0)
		return;
	unsay(R_LINK);
	say_link(ms, L_DOWN, linked);
	say_link(ms + 13, L_CTRL_DOWN, linked);
}

static int which(const uint8_t *a)
{
	for (int i = 0; i < 3; i++)
		if (!memcmp(a, addr[i], 6))
			return i;
	return -1;
}

void bt_hw_on(void)
{
	on = 1;
	begin();
}

static void module(void);
void bt_hw_off(void) /* it takes its time, in which the sound goes on and asks for the headphones */
{
	static int within;
	int state = bt_state, away = bt_away, retry = bt_retry;
	if (within++)
		bad("switched off while that is going on");
	for (int i = 0; i < 40; i++) {
		now_ms++;
		module();
		bt_poll();
	}
	within--;
	if (bt_state != state || bt_away != away || bt_retry != retry)
		bad("something new from a module that is being switched off");
	begin();
	memset(ev, 0, sizeof(ev));
	on = 0;
	it = ih;
}

int bt_hw_rx(void) { return it == ih ? -1 : in[it++ % sizeof(in)]; }

void bt_hw_tx(const uint8_t *p, int n)
{
	uint8_t op = p[3], sum = 0;
	for (int i = 1; i < n; i++)
		sum = (uint8_t)(sum + p[i]);
	if (sum || p[0] != 0xaa || n != p[2] + 4)
		bad("a damaged command");
	LOG("command %02x\n", op);
	if (op == C_CONNECT && (last_connect = which(p + 4)) < 0)
		bad("connects to nobody");
	if (!on || mute || rnd(100) < loses)
		return;
	say(rnd(5), R_ACK, &op, 1);
	switch (op) {
	case C_INQ:
		if (linked >= 0 || joining >= 0)
			break;
		searching = 1;
		for (int i = 0; i < 3; i++)
			if (reach[i]) {
				uint8_t d[11] = { 0 };
				memcpy(d, addr[i], 6);
				d[8] = 4; /* headphones */
				d[10] = (uint8_t)('A' + i);
				say(200 + rnd(2000), R_FOUND, d, 11);
			}
		say(9000, R_INQ_END, "", 0);
		break;
	case C_INQ_STOP:
		if (searching) {
			searching = 0;
			unsay(R_FOUND);
			unsay(R_INQ_END);
			say(30, R_INQ_END, "", 0);
		}
		break;
	case C_CONNECT:
		if (linked >= 0 || joining >= 0 || searching)
			break;
		joining = last_connect;
		say_link(50 + rnd(100), L_TRYING, joining);
		if (reach[joining])
			say_link(500 + rnd(slow ? 6000 : 2000), COMES_UP, joining);
		else
			say_link(5000 + rnd(3000), L_FAILED, joining);
		break;
	case C_DISCONNECT:
		link_ends(20 + rnd(slow ? 2500 : 300));
		break;
	case C_POWEROFF:
		link_ends(rnd(60));
		break;
	case C_GETVOL:
		say(5, R_VOL, linked >= 0 && rnd(4) ? "\x40" : "\x81", 1);
		break;
	case C_CANCEL:
		if (joining >= 0) {
			joining = -1;
			unsay(R_LINK);
			say(50 + rnd(100), R_CANCELLED, "\0", 1);
		} else {
			say(5, R_CANCELLED, "\1", 1);
		}
		break;
	case C_FORGET:
		if (which(p + 4) >= 0)
			known[which(p + 4)] = 0;
		break;
	case C_PAIRED:
		for (int i = 0; i < 3; i++)
			if (known[i]) {
				uint8_t d[10] = { 1, 0 };
				memcpy(d + 2, addr[i], 6);
				d[8] = (uint8_t)('A' + i);
				say(20 + i, R_PAIRED, d, 10);
			}
		break;
	}
}

static void module(void)
{
	for (int i = 0; i < 128; i++) {
		if (!ev[i].at || (int32_t)(now_ms - ev[i].at) < 0)
			continue;
		uint8_t f[64] = { 0xaa, 0, (uint8_t)(ev[i].n + 1), ev[i].op }, sum = 0;
		int n = 4 + ev[i].n;
		memcpy(f + 4, ev[i].d, ev[i].n);
		ev[i].at = 0;
		if (f[3] == R_LINK && f[4] == COMES_UP) {
			if (joining < 0)
				continue;
			linked = joining;
			joining = -1;
			known[linked] = 1;
			f[4] = L_UP;
			say_link(100 + rnd(100), L_CTRL_UP, linked);
		} else if (f[3] == R_LINK && f[4] == L_FAILED) {
			joining = -1;
		} else if (f[3] == R_LINK && f[4] == L_DOWN) {
			linked = -1;
		} else if (f[3] == R_INQ_END) {
			searching = 0;
		}
		int lost = !on || mute || rnd(100) < loses;
		LOG("%s %02x %02x (state %d, device %d, chosen %d, of %d)\n", lost ? "lost:" : "says", f[3], f[4], bt_state, bt_cur, want, bt_ndev);
		if (lost)
			continue;
		for (int k = 1; k < n; k++)
			sum = (uint8_t)(sum + f[k]);
		f[n++] = (uint8_t)-sum;
		if (rnd(100) < garbles)
			f[rnd(n)] ^= (uint8_t)(1 << rnd(8));
		for (int k = 0; k < n; k++)
			in[ih++ % sizeof(in)] = f[k];
	}
}

/* ---- the player */
static void run(int ms)
{
	for (; ms > 0; ms--) {
		now_ms++;
		module();
		bt_poll();
		if (bt_ndev > BT_MAX || bt_ndev < 0 || want >= bt_ndev || (bt_cur >= bt_ndev && (bt_state == BT_CONNECTING || bt_state == BT_CONNECTED)))
			bad("a device outside the list");
		if (bt_state == BT_CONNECTED && bt_cur < 0)
			bad("connected to nobody");
		if (bt_state == BT_OFF && (bt_away || bt_retry))
			bad("it is off, and still waits for headphones");
		while (bt_event())
			;
		bt_key();
	}
}

static void anew(void)
{
	bt_power(0);
	bt_mark = 0;
	begin();
	memset(ev, 0, sizeof(ev));
	it = ih = 0;
	loses = garbles = mute = slow = 0;
	for (int i = 0; i < 3; i++)
		reach[i] = 1;
}

/* Forgotten while connected, and before that has ended another one is chosen, or the same again. */
static void forget_and_choose(void)
{
	for (int pick = 0; pick < 3; pick++) {
		anew();
		known[0] = known[1] = known[2] = 1;
		bt_power(1);
		run(400);
		alone = 1;
		run(1500);
		if (bt_ndev != 3)
			bad("three paired devices");
		bt_connect(0);
		run(9000);
		if (bt_state != BT_CONNECTED || linked != 0)
			bad("not connected");
		slow = 1;
		bt_forget(0);
		run(10);
		uint8_t chosen[6];
		memcpy(chosen, bt_devs[pick].addr, 6);
		last_connect = -1;
		bt_connect(pick);
		run(9000);
		if (last_connect != which(chosen))
			bad("another device than the chosen one");
	}
}

/* A leaves and B calls, and both messages about the sound get lost: what is left are those about the buttons. */
static void taken_over(void)
{
	anew();
	known[0] = known[1] = 1;
	bt_power(1);
	run(400);
	alone = 1;
	run(1500);
	bt_connect(0);
	run(9000);
	if (bt_state != BT_CONNECTED || linked != 0)
		bad("not connected");
	mute = 1;
	link_ends(1);
	run(8);
	mute = 0;
	run(50);
	joining = 1;
	say_link(1, L_TRYING, 1);
	say_link(300, COMES_UP, 1);
	run(200);
	mute = 1;
	run(150);
	mute = 0;
	run(1000);
	if (linked != 1 || bt_state != BT_CONNECTED || memcmp(bt_devs[bt_cur].addr, addr[1], 6) || bt_mark != bt_sum(addr[1]))
		bad("shows the headphones that have left");
}

static void session(int faults)
{
	anew();
	slow = rnd(2);
	for (int i = 0; i < 3; i++)
		known[i] = rnd(2);
	if (faults) {
		loses = rnd(3) ? 0 : rnd(40);
		garbles = rnd(3) ? 0 : rnd(40);
	}
	LOG("---- session %d: loses %d %%, garbles %d %%, slow %d\n", seed, loses, garbles, slow);
	bt_power(1);
	for (int n = 5 + rnd(40); n; n--) {
		run(rnd(4) ? rnd(700) : rnd(9000));
		int k = rnd(100), i = rnd(3), d = bt_ndev ? rnd(bt_ndev) : -1;
		if (k < 25) {
			if (d >= 0 && (d != bt_cur || bt_state != BT_CONNECTED))
				bt_connect(d);
		} else if (k < 35) {
			if (bt_state == BT_CONNECTED)
				bt_disconnect();
		} else if (k < 42) {
			if (d >= 0 && !held)
				bt_forget(d);
		} else if (k < 50) {
			bt_scan();
		} else if (k < 54) {
			if (bt_away)
				bt_stop();
		} else if (k < 58) {
			if (bt_away && !bt_retry)
				bt_reconnect();
		} else if (k < 68) {
			link_ends(1);
		} else if (k < 78) {
			reach[i] = !reach[i];
			if (!reach[i] && linked == i)
				link_ends(1);
		} else if (k < 82) { /* the headphones call */
			if (linked < 0 && joining < 0 && !searching && on && known[i] && reach[i]) {
				joining = i;
				say_link(1, L_TRYING, i);
				say_link(300, COMES_UP, i);
			}
		} else if (k < 84 && faults) {
			if (on)
				begin();
		} else if (k < 86 && faults) {
			mute = !rnd(3);
		}
	}
	loses = garbles = mute = 0;
	for (int i = 0; i < 3; i++)
		reach[i] = 1;
	LOG("---- all is well from here on\n");
	uint32_t t0 = now_ms;
	run(1000);
	while (now_ms - asked_t < 4000 || quit || want >= 0 || want_scan /* what was asked for last may still be on its way */
		|| bt_state != BT_CONNECTED || linked < 0 || memcmp(bt_devs[bt_cur].addr, addr[linked], 6)) {
		if (bt_state == BT_OFF || bt_state == BT_ERROR) /* the screen offers to switch it on */
			bt_power(1);
		run(200);
		int idle = bt_state == BT_IDLE && !bt_retry && want < 0 && !want_scan && bt_idle_ms() > 800;
		if (idle && !bt_ndev)
			bt_scan();
		else if (idle)
			bt_connect(0);
		else if (bt_state == BT_CONNECTED && now_ms - up_t > 5000 && now_ms - asked_t > 4000) {
			misled += linked >= 0;
			bt_disconnect(); /* nothing to hear, or the name of another one */
		}
		if (now_ms - t0 > 120000)
			bad("it does not connect any more");
	}
	run(3000);
	if (bt_state != BT_CONNECTED)
		bad("connected, and then not any more");
}

int main(int c, char **v)
{
	int first = getenv("SEED") ? atoi(getenv("SEED")) * 1000 : 0, one = c > 1 ? atoi(v[1]) : -1; /* bt_test N [faults]: one session, step by step */
	step_by_step = one >= 0;
	seed = -1;
	if (one < 0) {
		forget_and_choose();
		taken_over();
	}
	for (int faults = 0; faults < 2; faults++)
		for (seed = one < 0 ? first : one; seed < (one < 0 ? first + 300 : one + 1); seed++) {
			if (one >= 0 && faults != (c > 2))
				continue;
			srand((unsigned)seed);
			session(faults);
		}
	/* Three garbled messages in a row can still leave the wrong name on the screen; more than that is a mistake here. */
	printf("bt_test: %d of 600 sessions ended with the name of others\n", misled);
	if (misled > 6)
		bad("too often");
	printf("bt_test: all passed\n");
	return 0;
}
