/* For pictures that come row by row, with red, green and blue: shared by covermore.c and coverpng.c. */
#include "coverget.h"
#define turned art.turned
#include "coverdraw.h"

#define DOWN now.w
#define MOST_ACROSS (2 * SMALL)
#include "rgb_small.h"

/* 0 = this cannot be shown */
static int lay_out(void)
{
	uint32_t least = wide < high ? wide : high, most = wide < high ? high : wide;
	if (!least || most > 65535 || most / least > 99)
		return 0;
	scale = ((uint32_t)now.w << 16) / least + 1;
	org_x = ((int)(wide * scale >> 16) - now.w) / 2;
	org_y = ((int)(high * scale >> 16) - now.w) / 2;
	memset(ADDING, 0, sizeof(*ADDING));
	y = 0;
	return 1;
}
