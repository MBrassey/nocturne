/* Host test of the button-hold timer (hold.h) and the shuffled order (shuffle.h). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "hold.h"
#include "shuffle.h"

static int fails;
#define CHECK(c, m) do { if (!(c)) { printf("FAIL %s:%d %s\n", __FILE__, __LINE__, m); fails++; } } while (0)
#define LIMIT 768000000u

static void test_hold(void)
{
	/* a few readings never count, whatever the counter holds */
	for (uint32_t i = 0; i < 1000000 && !fails; i++) {
		struct hold h = { 0, 0, 0 };
		uint32_t now = i < 1000 ? i : i < 2000 ? 0u - i : (uint32_t)rand() * 2u + (uint32_t)rand() % 3;
		for (int k = 0; k < 9; k++)
			CHECK(!held_for(&h, 1, now + (uint32_t)k * 85000000u, LIMIT), "fired on a few readings");
	}
	/* random presses across many wraps, with odd readings mixed in, about every millisecond */
	struct hold h = { 0, 0, 0 };
	uint32_t now = 0;
	uint64_t t = 0, since = 0;
	int down = 0, was = 0, fired = 0;
	for (int i = 0; i < 20000000 && !fails; i++) {
		uint32_t d = (uint32_t)rand() % 200000;
		t += d;
		now += d;
		if (t - since > 2000000 && rand() % 15000 == 0)
			down = !down;
		if (down != was)
			since = t;
		was = down;
		int odd = rand() % 200 == 0, r = held_for(&h, down != odd, now, LIMIT);
		fired += r;
		CHECK(!r || (down && t - since + 1000000 >= LIMIT), "fired without a real hold");
		if (r) { /* the player restarts here */
			memset(&h, 0, sizeof(h));
			since = t;
		}
		CHECK(r || odd || !down || t - since < LIMIT + 2000000 || t - since > 0xf0000000u, "a real hold was missed");
	}
	CHECK(fired, "never fired");
}

static void test_shuffle(void)
{
	static uint8_t seen[70000];
	static const uint32_t sizes[] = { 2, 3, 4, 5, 16, 17, 64, 65, 185, 512, 1000, 65535, 65537, 70000 };
	for (unsigned k = 0; k < sizeof(sizes) / sizeof(sizes[0]); k++)
		for (uint32_t seed = 1; seed < 20; seed++) {
			uint32_t n = sizes[k], cur = seed % n;
			memset(seen, 0, sizeof(seen));
			for (uint32_t i = 0; i < n; i++) {
				CHECK(cur < n && !seen[cur], "a song came twice");
				seen[cur] = 1;
				uint32_t next = shuffle_step(seed * 0x1234567, n, cur, 1);
				CHECK(shuffle_step(seed * 0x1234567, n, next, -1) == cur, "back does not retrace");
				cur = next;
				if (fails)
					return;
			}
			CHECK(cur == seed % n, "not a full round");
		}
	CHECK(shuffle_step(5, 0, 0, 1) == 0 && shuffle_step(5, 1, 0, 1) == 0 && shuffle_step(5, 9, 9, 1) == 0, "edge cases");
}

int main(void)
{
	test_hold();
	test_shuffle();
	printf(fails ? "logic_test: %d FAILED\n" : "logic_test: all passed\n", fails);
	return fails != 0;
}
