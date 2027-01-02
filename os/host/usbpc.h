/* The computer's side of the wire to a drive: requests, packets and commands, as a system's drivers send them. The program that includes
 * it has
 *   wire          the computer's clock in microseconds, and spend(us), which lets it go on
 *   address       the number that it has given the player, and high_speed
 *   cut()         called before each packet of a transfer: 1 = the computer does not go on with it. broken: that has happened
 *   CHECK(is, what)
 * and, if something else on the computer asks the player as well,
 *   ONLY_ONE()    there is one control pipe: called before each request, so that whatever else was being asked ends */
#ifndef USBPC_H
#define USBPC_H
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "usbhw.h"

enum { LATE = -10, SHORT = -11 };
static int toggle_to, toggle_from;
static double patience = 3e6;
#ifndef ONLY_ONE
#define ONLY_ONE() ((void)0)
#endif

static int ask(int type, int number, int value, int index, int length, uint8_t *to)
{
	uint8_t p[8] = { (uint8_t)type, (uint8_t)number, (uint8_t)value, (uint8_t)(value >> 8), (uint8_t)index, (uint8_t)(index >> 8), (uint8_t)length,
		(uint8_t)(length >> 8) }, b[64];
	int got = 0, one = 1, in = type & 0x80 && length, r;
	double end = wire + 500000;
	ONLY_ONE();
	spend(3);
	if (uh_setup(address, p) == UH_NONE)
		return UH_NONE;
	while (in) {
		while ((r = uh_in(address, 0, &one, b)) == UH_NAK) {
			if (wire > end)
				return LATE;
			spend(5);
		}
		if (r < 0)
			return r;
		CHECK(got + r <= length, "more than was asked for");
		if (got + r <= length && to)
			memcpy(to + got, b, (size_t)r);
		got += r;
		if (r < 64 || got >= length)
			break;
	}
	while ((r = in ? uh_out(address, 0, &one, b, 0) : uh_in(address, 0, &one, b)) == UH_NAK) {
		if (wire > end)
			return LATE;
		spend(5);
	}
	return r < 0 ? r : got;
}

static int halted; /* the last one ended with a halt */
static __attribute__((unused)) uint32_t so_far; /* for cut(): the bytes of this transfer that have gone */

/* How many bytes went through; negative: halted at once, nobody there, too late */
static int bulk_out(const uint8_t *p, uint32_t n)
{
	uint32_t size = high_speed ? 512 : 64, done = 0;
	double t = wire;
	do {
		uint32_t k = n - done < size ? n - done : size;
		int was = toggle_to, r;
		so_far = done;
		if (cut())
			return LATE;
		r = uh_out(address, 2, &toggle_to, p + done, (int)k);
		if (r == UH_NAK) {
			toggle_to = was;
			spend(high_speed ? 2 : 10);
			if (wire - t > patience)
				return LATE;
			continue;
		}
		spend(high_speed ? 2 + k * .0186 : 5 + k * .9);
		if (r < 0)
			return r;
		if (!(rand() % 50)) { /* it has not heard the answer, and sends the same again */
			for (toggle_to = was, t = wire; uh_out(address, 2, &toggle_to, p + done, (int)k) == UH_NAK;) {
				spend(2);
				if (wire - t > patience)
					return LATE;
			}
		}
		done += k;
		t = wire;
	} while (done < n);
	return (int)done;
}

static int bulk_in(uint8_t *p, uint32_t n)
{
	uint8_t b[512];
	uint32_t size = high_speed ? 512 : 64, done = 0;
	double t = wire;
	while (done < n) {
		so_far = done;
		if (cut())
			return LATE;
		int r = uh_in(address, 1, &toggle_from, b);
		if (r == UH_NAK) {
			spend(high_speed ? 2 : 10);
			if (wire - t > patience) {
				uh_enough(1);
				return LATE;
			}
			continue;
		}
		spend(high_speed ? 2 + (r > 0 ? r : 0) * .0186 : 5 + (r > 0 ? r : 0) * .9);
		if (r == UH_AGAIN)
			continue;
		if (r == UH_STALL && done) {
			halted = 1;
			break;
		}
		if (r < 0)
			return r;
		if (done + (uint32_t)r > n) {
			CHECK(0, "more than the computer has room for");
			return SHORT;
		}
		memcpy(p + done, b, (size_t)r);
		done += (uint32_t)r;
		t = wire;
		if ((uint32_t)r < size)
			break;
	}
	return (int)done;
}

static int clear(int endpoint)
{
	int r = ask(2, 1, 0, endpoint, 0, 0);
	*(endpoint == 2 ? &toggle_to : &toggle_from) = 0;
	return r;
}

/* The way back that every system takes when nothing else helps */
static __attribute__((unused)) int own_reset(void)
{
	int r = ask(0x21, 0xff, 0, 0, 0, 0);
	return r < 0 ? r : clear(0x81) | clear(2);
}

/* ---- commands */
enum { GOOD, BAD, DISAGREE, DEAD };
static uint32_t tag = 0x1000, residue, sense;
static int went; /* bytes of its data */

static int status(uint32_t len)
{
	uint8_t b[512];
	uint32_t w[4] = { 0 };
	int r = bulk_in(b, 512);
	if (r == UH_STALL) {
		if (clear(0x81) < 0)
			return DEAD;
		r = bulk_in(b, 512);
	}
	if (r < 0)
		return DEAD;
	memcpy(w, b, 13);
	CHECK(r == 13 && w[0] == 0x53425355 && w[1] == tag, "the status");
	CHECK(w[2] <= len, "the rest");
	if (r != 13 || w[0] != 0x53425355 || w[1] != tag)
		return DEAD;
	residue = w[2];
	return b[12];
}

static int raw(int unit, const uint8_t *c, int n, int in, uint32_t len, uint8_t *data)
{
	uint8_t b[31] = "USBC";
	uint32_t w[2] = { ++tag, len };
	int r;
	memcpy(b + 4, w, 8);
	b[12] = in ? 0x80 : 0;
	b[13] = (uint8_t)unit;
	b[14] = (uint8_t)n;
	memcpy(b + 15, c, (size_t)n);
	went = halted = 0;
	if ((r = bulk_out(b, 31)) < 0)
		return DEAD;
	if (len) {
		r = in ? bulk_in(data, len) : bulk_out(data, len);
		if (r < 0 && r != UH_STALL)
			return DEAD;
		went = r < 0 ? 0 : r;
		if ((r < 0 || halted) && clear(in ? 0x81 : 2) < 0)
			return DEAD;
	}
	return status(len);
}

/* A command as a system's driver sends it: after a failure it asks why. */
static int command(int unit, const uint8_t *c, int n, int in, uint32_t len, uint8_t *data)
{
	static const uint8_t why[6] = { 3, 0, 0, 0, 18 };
	uint8_t b[18];
	int r = raw(unit, c, n, in, len, data);
	sense = 0;
	if (r == BAD) {
		int n_ = went, s;
		uint32_t rest = residue;
		s = raw(unit, why, 6, 1, 18, b);
		CHECK(s == GOOD || broken, "it says what is wrong");
		sense = s == GOOD ? (uint32_t)b[2] << 8 | b[12] : 0;
		went = n_;
		residue = rest;
		return s == DEAD ? DEAD : BAD;
	}
#ifdef CERTAIN
	if (r == GOOD && (c[0] == 0x35 || ((c[0] == 0x1b || c[0] == 0x1e) && !(c[4] & 1)) || ((c[0] & 0x7f) == 0x2a && c[1] & 8)))
		CERTAIN();
#endif
	return r;
}

static void big(uint8_t *p, uint32_t v) { p[0] = (uint8_t)(v >> 24); p[1] = (uint8_t)(v >> 16); p[2] = (uint8_t)(v >> 8); p[3] = (uint8_t)v; }
static uint32_t gib(const uint8_t *p) { return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3]; }
static int simple(int unit, int op, int c4) { uint8_t c[6] = { (uint8_t)op, 0, 0, 0, (uint8_t)c4 }; return command(unit, c, 6, 0, 0, 0); }

static int block[2] = { 1024, 512 }; /* what each drive has */
static int sure; /* a write is to be in the storage when it is answered */
static int move(int unit, int write, uint32_t at, uint32_t n, uint8_t *data)
{
	uint8_t c[12] = { write ? 0x2a : 0x28, write && sure ? 8 : 0 };
	if (rand() % 16) {
		big(c + 2, at);
		c[7] = (uint8_t)(n >> 8);
		c[8] = (uint8_t)n;
		return command(unit, c, 10, !write, n * (uint32_t)block[unit], data);
	}
	c[0] |= 0x80; /* the longer form */
	big(c + 2, at);
	big(c + 6, n);
	return command(unit, c, 12, !write, n * (uint32_t)block[unit], data);
}

#endif
