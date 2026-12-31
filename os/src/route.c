/* See route.h. No hardware access here. */
#include "route.h"

static int class_of(uint32_t raw)
{
	raw &= 0x3ff;
	return raw >= ROUTE_JACK_THR ? RC_EMPTY : raw >= ROUTE_PHONES_MIN ? RC_PHONES : RC_OTHER;
}

int route_sample(struct route *r, uint32_t raw, uint32_t ms)
{
	int c = class_of(raw);
	if (c != r->cls) {
		r->cls = (uint8_t)c;
		r->run = 0;
		r->since = ms;
	}
	if (r->run < 0xffff)
		r->run++;
	r->firm = c != RC_OTHER && r->run >= ROUTE_SAMPLES && ms - r->since >= ROUTE_MS;
	int was = r->jack, now = c == RC_EMPTY ? JACK_EMPTY : JACK_PHONES;
	if (!r->firm || now == was)
		return ROUTE_EV_NONE;
	r->jack = (uint8_t)now;
	r->armed = 0;
	if (was == JACK_UNKNOWN)
		return ROUTE_EV_NONE; /* how it was found, not a change */
	return now == JACK_PHONES ? ROUTE_EV_INSERTED : ROUTE_EV_REMOVED;
}

int route_gate(const struct route *r)
{
	return r->armed && r->jack == JACK_EMPTY;
}

int route_arm(struct route *r)
{
	if (r->jack == JACK_EMPTY && r->cls == RC_EMPTY && r->firm)
		r->armed = 1;
	return r->armed;
}

int route_audible(const struct route *r)
{
	return r->jack == JACK_PHONES || route_gate(r);
}
