/* The safety net (net.c): what its parts share. Also read by the assembler. */
#ifndef A02_NET_H
#define A02_NET_H

#ifndef IO
#define IO 0xc0000000 /* the player's registers; a test has them somewhere else */
#endif
#define POWER (IO + 0x10028) /* what has switched the player on, and in its bit 30.. */
#define CABLE 0x40000000     /* ..whether there is power from a cable: all boot programs of the player go by that */

/* Eight words of memory that a restart leaves alone, below those of the step counter (link.ld). The system may lie over them once it
 * runs: they only have to last from one start that comes to nothing to the next. After switching on they hold anything. */
#define COUNT 0x137da0
#define MARK  0x57c0de00 /* above a small number, to tell it from anything */
#define LAST  6          /* so many starts that came to nothing, and the net itself is no longer trusted (net_entry.S) */

#define STACK 0x101800 /* the boot program's own */
#endif
