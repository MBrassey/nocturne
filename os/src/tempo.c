/* 12 ms of the song pass as they are. Then it goes on at another place: further on to be faster, a little back to be slower. Of
 * all the places around the right one it takes the one that sounds most like what would have followed, and fades over to it: so
 * one wave of a voice comes after the other, and the pitch stays. How far that was off the right place is made up for the next
 * time, so that the speed is exact in the end. Both channels move together. */
#include <string.h>
#include "tempo.h"

static struct {
	int16_t *past;
	int u;    /* The unit of all lengths here: 3 ms. A piece has 8, two halves. */
	int n;    /* samples behind the first PIECE */
	int left; /* so many at the end are still to be played */
	int late; /* how far on the song should be by now */
	int step; /* of the piece: a half, where it goes on after that, the other half, where after that */
} t;

void tempo_begin(int16_t *room)
{
	t.past = room;
	t.u = 0;
}

void tempo_feed(int n, uint32_t hz)
{
	int u = hz > 40 * PIECE ? PIECE / 8 : (int)(hz / 320);
	if (u != t.u) {
		t.u = u;
		t.left = t.late = t.step = 0;
	}
	t.n = n;
	t.left += n;
}

/* Of the places up to `to` samples after `b` the one where 2 units sound most like those at `a`: first roughly, then exactly.
 * noinline: smaller */
__attribute__((noinline)) static int alike(const int16_t *a, const int16_t *b, int to)
{
	int step = 1 + (t.u >> 6), skip = t.u >> 3 | 1, i = step, best = 0; /* skip is odd: both channels count */
	for (;;) {
		uint32_t least = ~0u;
		for (; i < to; i += step) {
			uint32_t sum = 0;
			for (int k = 0; k < 4 * t.u && sum < least; k += skip) {
				int d = a[k] - b[2 * i + k];
				sum += (uint32_t)(d < 0 ? -d : d);
			}
			if (sum < least) {
				least = sum;
				best = i;
			}
		}
		if (step == 1)
			return best;
		i = best - step + 1;
		to = best + step;
		step = 1;
	}
}

int tempo_piece(int16_t *to, int speed, int over)
{
	int u = t.u;
	for (;;) {
		int16_t *at = to + 4 * u * t.step, *end = t.past + 2 * (PIECE + t.n);
		int turn = t.step & 1, want = turn ? t.late + 5 * u / 2 : 4 * u; /* as far as it looks beyond the right place */
		if (want > PIECE) /* at twice the speed. No more than that is kept, so it looks less far then */
			want = PIECE;
		if (t.left < want) {
#ifdef SIM
			if (t.left > PIECE)
				__builtin_trap();
#endif
			if (!over) {
				memmove(t.past, t.past + 2 * t.n, PIECE * 4);
				t.n = 0;
				return 0;
			}
			t.late = 0; /* the last ones come as they are. If a song follows after all, it begins at its own place */
		}
		if (!turn) {
			int n = t.left < want ? t.left : want;
			memcpy(at, end - 2 * t.left, (size_t)n * 4);
			t.left -= n;
			if (n < want) { /* that was all */
				n += 2 * u * t.step;
				t.step = 0;
				return n;
			}
			t.late += u * (speed < 5 ? speed : -1);
		} else if (t.left >= want && (t.late > 5 * u / 2 || t.late < -4 * u)) {
			/* It begins to look so far before the right place. When the song goes back, there is not more of it in memory; and where
			 * it is now has to be out of the question. At least one sample is left: the last one of a song comes as it is. */
			int back = t.late < 0, most = back ? u : 5 * u / 2, less = t.late + 5 * u / 2 + 1 - t.left;
			int i = most - alike(at, end - 2 * (t.left - t.late + 2 * u + most), (5 - back) * u - 2 - (less > 0 ? less : 0));
			t.left += i - t.late;
			t.late = i;
			const int16_t *next = end - 2 * (t.left + 2 * u);
			for (i = 0; i < 4 * u; i++)
				at[i] = (int16_t)(at[i] + (next[i] - at[i]) * (i >> 1) / (2 * u));
		}
		t.step = (t.step + 1) & 3;
		if (!t.step)
			return 8 * u;
	}
}
