#ifndef A02_NEWEST_H
#define A02_NEWEST_H
#include "loader.h"

/* Finds the newest update that is in order and belongs to the installed version, which *l describes. Then *l describes that, and its version is
 * returned. 0 = there is none. past: what is noted down of the starts before (update.h). If one was given up, only older ones count, and if there is anything
 * at all, every byte of an update is read. Otherwise it is only the list of its files: each of them has a sum, for whoever loads it. */
uint32_t newest(struct loader *l, uint32_t past);

#endif
