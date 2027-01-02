/* The voices of a recording without the rest of the system (voice_test.py): samples of 16 bits, stereo, from one file to the other. voices WHICH HZ EVERY IN
 * OUT, with the numbers of one voice or several as WHICH ("3" or "1,5,2"): then the next one begins EVERY so many samples. It says by how many samples the
 * last one is late */
#include "voice.h"
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv)
{
	FILE *in = argc == 6 ? fopen(argv[4], "rb") : 0, *out = in ? fopen(argv[5], "wb") : 0;
	struct voice *v = malloc(sizeof(*v)); /* by itself, so that the address sanitizer sees its edges */
	static int16_t x[2 * 1152];
	const char *which = argv[1];
	long every, left;
	size_t n, most = 1152;
	if (!out || !v)
		return 2;
	voice_open(v, (uint32_t)atoi(argv[2]));
	left = every = atol(argv[3]);
	voice_choose(v, atoi(which));
	while (most = most == 1152 ? 411 : 1152, n = fread(x, 4, (long)most < left ? most : (size_t)left, in)) {
		voice_piece(v, x, (int)n);
		if (fwrite(x, 4, n, out) != n)
			return 1;
		left -= (long)n;
		if (!left) {
			left = every;
			while (*which && *which != ',')
				which++;
			if (*which)
				voice_choose(v, atoi(++which));
		}
	}
	printf("%d\n", voice_late(v));
	free(v);
	fclose(in);
	return fclose(out) != 0;
}
