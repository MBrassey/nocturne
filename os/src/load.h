/* Parts of the system that are in memory only while they are needed: programs (app.h), decoders (codec.h) and the wallpaper.
 * They are files of the firmware image (tools/image.py), like the system itself, and read the way the boot loader reads that. */
#ifndef A02_LOAD_H
#define A02_LOAD_H
#include <stdint.h>

/* The file is at `to`, and its checksum is right: returns its length. The image's list of files is read there first, as much
 * at a time as there is room (a sector at least). 0 = it is not there or damaged, or the system was started over USB. */
uint32_t load(const char *name, void *to, uint32_t room); /* name: 8 + 3 letters, without the dot */
extern uint32_t load_wall; /* where the wallpaper begins in the image: known once anything was loaded */

#endif
