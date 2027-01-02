/* What the image has of the typeface for Books, for load() in the simulator: NOCBFNT0.FNT is os/art/book0.art, NOCBCAP0.FNT bookcap0.art, and so on */
#include <stdio.h>
#include <string.h>

/* Returns how many bytes: whole sectors, as tools/image.py makes them. 0 = it is no such file, or there is no room for it */
static uint32_t letter_file(const char *name, void *to, uint32_t room)
{
	int large = !strncmp(name, "NOCBCAP", 7);
	char path[300];
	if (!large && strncmp(name, "NOCBFNT", 7))
		return 0;
	snprintf(path, sizeof(path), ARTDIR "/book%s%c.art", large ? "cap" : "", name[7]);
	FILE *in = fopen(path, "rb");
	if (!in)
		return 0;
	memset(to, 0, room);
	uint32_t n = (uint32_t)fread(to, 1, room, in), more = fgetc(in) != EOF;
	fclose(in);
	return more ? 0 : (n + 511) / 512 * 512;
}
