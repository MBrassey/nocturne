#ifndef A02_RECOVERY_H
#define A02_RECOVERY_H
int recovery_known(void);                              /* the boot ROM is the one this was made for */
void recovery_start(void) __attribute__((noreturn));   /* sound and Bluetooth must be off */
#endif
