#ifndef A02_SD_H
#define A02_SD_H
#include "lcd.h"

extern uint32_t sd_sectors;
extern uint32_t sd_id; /* tells one card from another */
extern uint32_t sd_retries, sd_errors;
extern uint8_t sd_locked; /* it says itself that it does not want to be written to */
int sd_init(void);
int sd_here(void); /* still the card that was started last? At once. */
int sd_read(uint32_t lba, uint32_t count, void *buf);
int sd_write(uint32_t lba, uint32_t count, const void *buf);

#endif
