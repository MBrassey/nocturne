#ifndef A02_SD_H
#define A02_SD_H
#include <stdint.h>

/* The microSD card (sd.c). A sector has 512 bytes, and `count` is a number of sectors. */
extern uint32_t sd_sectors; /* so many it has; 0 = there is no card, or not the one any more that was started last */
extern uint32_t sd_id; /* tells one card from another */
extern uint8_t sd_locked; /* it says itself that it does not want to be written to */
/* Both count since the player was switched on. sd_retries: so often something had to be done once more, as with a contact that is not good. sd_errors: so
 * often that did not help, or the card had taken something and could not keep it */
extern uint32_t sd_retries, sd_errors;

/* Starts the card that is in. 0 = it is ready; else the step that failed, and why (enums in sd.c) */
int sd_init(void);
int sd_here(void); /* still the card that was started last? At once; or once more, if its supply was away for a moment: see again() */
/* 0 = done: what was read is right, and what was written is in the card. Else no try has helped (why: sd.c), and `buf` may have anything in it */
int sd_read(uint32_t lba, uint32_t count, void *buf);
int sd_write(uint32_t lba, uint32_t count, const void *buf);
/* For who goes on with the sectors behind these soon: the transfer stays open, and the card does not have to finish after each piece, which
 * takes it longer than the piece. sd_end() ends that, and so does all else here. What comes back is as above; but only sd_end() knows whether what was
 * written is in the card, too: 0 = all of it since the last sd_end() */
int sd_flow(uint32_t lba, uint32_t count, void *buf, int write);
int sd_end(void);

#endif
