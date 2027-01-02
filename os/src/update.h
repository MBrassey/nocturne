/* A newer version of the system beside the installed one (docs/dev/start.md, "Updates").
 *
 * The installed version lies in the firmware image, and no update ever touches it. An update is a file (tools/mkupdate.py) that is
 * copied as it is to a place between the image and the disk. It is built like the image: this head, a list of files in the sectors
 * 1 to 15 as load.c knows it, and the files. The boot loader (os/boot/stub.c) starts the newest one, and believes its head. So whoever writes
 * one makes the heads of all that it overwrites invalid first, reads back what it has written, writes the new head last, and leaves
 * START_WHOLE for the next start.
 *
 * Players keep the boot loader they were installed with. What is said here may be added to, but not changed. */
#ifndef A02_UPDATE_H
#define A02_UPDATE_H
#include <stdint.h>

#define UPDATE_MAGIC  "NOCTURNE"
#define UPDATE_FORMAT 1
#define UPDATE_PLAYER "A02"
#define UPDATE_STEP   4096 /* sectors, 2 MB: from the end of the image on, a place may begin every so many. A larger update takes several */
#define UPDATE_PLACES 8    /* so many there are, up to the disk; and this system writes only to the last ones: the original one has files of its own in front */
#define UPDATE_OURS   2
struct update {
	char magic[8];
	uint16_t format;       /* of all this. A boot loader starts no other than its own */
	uint16_t _pad;
	char player[4];        /* the players it is for */
	uint32_t version;      /* 0.10.2 = 0x000a02 */
	uint32_t sectors;      /* in all */
	uint32_t crc;          /* of all sectors behind this one: CRC-32, as in zip files */
	uint32_t installed;    /* on the player: the sum of the list of files in the image, as the image's own head has it. So another
	                        * installation over USB makes an update void. In the file: 0 */
	char name[16];         /* the version in letters */
	char news[3][64];      /* what is new, for the question on the player */
	uint32_t list;         /* CRC-32 of the list of files alone, sectors 1 to 15 */
	uint8_t _free[264];    /* 0 */
	uint32_t check;        /* CRC-32 of all before */
};
_Static_assert(sizeof(struct update) == 512, "one sector");

/* What the boot loader tells the system that it starts. It stays there until the next start. */
struct booted {
	uint32_t from;         /* the first sector of the update that runs, as the storage's driver counts them; 0: the installed version runs */
	uint32_t not_from;     /* the complement of that. Not so: the system was started over USB, and nobody has told anything. Then `from` is 0, too (start.s) */
	uint32_t installed;    /* the version in the firmware image.. */
	uint32_t given_up;     /* ..and that of a newer update that does not run: damaged, or started three times but never for a minute. 0: none */
	uint32_t asked;        /* 1: a note has asked for the installed version (power_into(), and the installer) */
	uint32_t looked;       /* how the look for updates went: so many places seen, or LOOK_ */
};
enum { LOOK_NONE,          /* none was wanted: `asked`, or a button was held */
       LOOK_UNSETTLED = 256, /* the storage has a table that waits to be written: another start, and it is in order */
       LOOK_UNKNOWN,       /* not the player's boot record that the loader knows, or no head of the image */
       LOOK_HANGS };       /* three did not come to an end */
#ifdef SIM
extern struct booted sim_booted;
#define BOOTED (&sim_booted)
#else
#define BOOTED ((volatile struct booted *)0x137d80) /* behind all that link.ld places, in front of the notes of the safety net */
#endif

/* The first sector of the update that runs; 0 = it is the installed version. */
static inline uint32_t update_from(void) { return BOOTED->from; }

/* What became of the starts before, in memory that survives a restart. The boot loader counts them, and the system clears it after a minute
 * (power.c). Until then every start adds to one of three numbers, or gives up a version: so there is always an end to it. Only one that the system
 * ends for a reason of its own does not count: it turns STARTS_PLANNED over in the second word, and the loader takes that start back. */
#ifdef SIM
extern uint32_t sim_starts[4];
#define STARTS sim_starts
#else
#define STARTS          ((volatile uint32_t *)0x137ff0)
#endif
#define STARTS_MARK     0x57c17200u /* the second word is the first one's complement, but for these bits.. */
#define STARTS_PLANNED  1u          /* ..and this one */
#define START_UPDATE    0x01u       /* starts of the newest update.. */
#define START_INSTALLED 0x04u       /* ..and of the installed version */
#define START_LOOK      0x10u       /* looks at the updates that did not come to an end */
#define START_WHOLE     0x40u       /* an update was written. If this or anything else but START_LAST stands here, the loader reads all of an update before it starts it.
                                     * That is 1.8 s for 3 MB, too long for every day: then the head, the list and the parts that it loads have to be right */
#define STARTS_MOST     3u          /* of each */
#define START_LAST      0x80u       /* the last one was that of an update */
#define STARTS_BELOW    8           /* and above these bits: the version of the last update given up. Only older ones count */

/* Behind the counts, and it survives a restart, too: the note that asks the loader for another system, with its complement (power_into() in power.c).
 * Anything else there is none, and the loader leaves it as it is. So this is also where the system notes that it has restarted for a version that the
 * loader could not read (misread() in updateapp.c). */
#define STARTS_NOTE     2
#define LOOKS_AGAIN     0x57c0b009u

#endif
