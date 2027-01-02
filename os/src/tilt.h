/* How things sit around the display: which direction of the motion sensor points where, and where the USB socket is. This is the only place that knows it.
 *
 * 1, 2, 3 stand for the three numbers of the sensor in their order (steps.h, pace.raw; 4096 = 1 g), and a minus for the other way round. The first is to be
 * above 0 when the right edge of the display is the lowest, the second when its lower edge is, and the third when it lies on its back.
 * How to measure that on a player: docs/dev/liquid.md. */
#ifndef A02_TILT_H
#define A02_TILT_H
#include <stdint.h>

/* Right, down, back. Measured on an A02T: on its back the third number is 4138, upright the second 3677. The axes of such a sensor are a right-handed system, and
 * it says where up is: so on its right side the first one is below 0. Liquid runs down in all of these */
static const int8_t tilt_order[3] = { -1, 2, 3 };

static inline int tilt(const int16_t raw[3], int which)
{
	int from = tilt_order[which], sign = from < 0 ? -1 : 1;
	return sign * raw[sign * from - 1];
}

/* The middle of the socket at the edge of the display, in pixels, and which way it is from there into the picture: the lower edge, on the left */
enum { SOCKET_X = 24, SOCKET_Y = 160, SOCKET_RIGHT = 0, SOCKET_DOWN = -1 };
enum { JACK_X = 104, JACK_Y = 160 }; /* and that of the headphones: the same edge, on the right */
#endif
