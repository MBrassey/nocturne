#ifndef A02_NAND_H
#define A02_NAND_H
#include <stdint.h>

/* The player's built-in storage, read only. */
extern uint32_t nand_sectors; /* 0 = not available */
int nand_init(void);          /* 0 = ready; else the check that refused, see nand.c */
#define NAND_CHANGED 40 /* or more: tables with changes not yet written */
extern int nand_state;
uint32_t disk_builtin(void); /* its size if it is the one in use (diskio.c) */
int nand_read(uint32_t lba, uint32_t count, void *buf);

#endif
