/* Sounds that change as wildly as they can, and the same ones everywhere: for tests that run on the computer and on an emulated Cortex-M4.
 * The test itself is test(), and WHAT says what it is about. */
#pragma once
#include <stdint.h>
#include <string.h>
#ifdef __arm__
#include "arm.h"
#define APART __attribute__((aligned(4), section(".xtra"))) /* not where the stack is */
#else
#include <stdio.h>
#include <stdlib.h>
#define APART __attribute__((aligned(4)))
static int failed;
static void check(int ok, const char *what)
{
	printf("%s%s\n", ok ? "ok    " : "FAIL  ", what);
	failed += !ok;
}
#endif

static uint32_t any(uint32_t n) /* below n */
{
	static uint32_t r = 1;
	r ^= r << 13;
	r ^= r >> 17;
	r ^= r << 5;
	return r % n;
}

/* A round wave, without a sine: whole numbers are the same everywhere */
static int swing(uint32_t turn)
{
	int x = (int16_t)(turn >> 16), y = x < 0 ? -x : x;
	return x * (32768 - y) >> 13;
}

/* One of eight sounds, for up to an eighth of a second each */
static int16_t sound(void)
{
	static uint32_t left, kind, loud, step, step2, at, at2;
	if (!left--) {
		left = any(3000);
		kind = any(8);
		loud = 1u << any(16);
		step = any(1u << 31);
		step2 = any(1u << 31);
	}
	at += step;
	at2 += step2;
	int v = kind == 1 ? swing(at) : kind == 2 ? (swing(at) + swing(at2)) / 2 : kind == 3 ? (int)any(65536) - 32768 : kind == 4 ? at >> 31 ? 32767 : -32768 :
		kind == 5 ? !any(500) * 32767 : kind == 6 ? any(2) ? 32767 : -32768 : kind == 7 ? 32767 : 0;
	return (int16_t)(v * (int)loud >> 15);
}

static void test(void);
#ifdef __arm__
void main(void)
{
	REG(0xe000ed88) |= 0xf << 20; /* numbers with a point */
	__asm__ volatile("dsb\n isb");
	test();
	end(WHAT);
}
#else
int main(void)
{
	test();
	return failed != 0;
}
#endif
