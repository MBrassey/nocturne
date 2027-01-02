/* The noise filter of the Recorder without the rest of the system (quiet_test.py): samples of 16 bits, 24,000 in a second, from one file to the other */
#include "quiet.h"
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv)
{
	FILE *in = argc == 3 ? fopen(argv[1], "rb") : 0, *out = in ? fopen(argv[2], "wb") : 0;
	struct quiet *q = malloc(sizeof(*q)); /* by itself, so that the address sanitizer sees its edges */
	int16_t x[QUIET_LINES];
	if (!out || !q)
		return 2;
	quiet_open(q);
	while (fread(x, 2, QUIET_LINES, in) == QUIET_LINES) {
		quiet(q, x);
		if (fwrite(x, 2, QUIET_LINES, out) != QUIET_LINES)
			return 1;
	}
	free(q);
	fclose(in);
	return fclose(out) != 0;
}
