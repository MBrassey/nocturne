/* See turned.h. Only one of the programs whose pages turn is in memory at a time: so what all of them need is always there. */
#include "turned.h"
#include "wires.h"

enum { UP = 3, LAIN = 4 }; /* pace.held */

void sensor_on(int on)
{
	static const uint8_t to[][2] = { { 0x11, 0x9e }, { 0x11, 0x1c } }; /* as in stepsapp.c: nothing else may ever be written */
	if (!pace.there)
		return;
	pace.there = (uint8_t)(ASLEEP + on);
	pace.lies = 0;
	wires(SENSOR, to[on], 2, 0, 0);
}

int turned(int view)
{
	if (pace.there == ASLEEP)
		sensor_on(1);
	uint32_t all = pace.lies, is = all & 3;
	if (!is || all != (all >> 2 | all << 30)) /* not the same sixteen times in a row */
		return view;
	if (is != UPRIGHT + 1)
		pace.held |= LAIN;
	else if (view == UPRIGHT)
		pace.held = UP;
	return pace.held == (UP | LAIN) ? (int)is - 1 : view;
}

int turned_begin(int view, int goes_on)
{
	if (!goes_on)
		pace.held = pace.lies & UP; /* all of that only if it is held upright: as the page before this one stood */
	return turned(view);
}

void turned_end(void)
{
	if (pace.there == LENT)
		sensor_on(0);
}
