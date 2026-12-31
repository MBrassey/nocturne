#ifndef A02_ADC_H
#define A02_ADC_H
#include <stdint.h>

/* The microphone. It is in memory with the recorder. */
int adc_open(uint32_t hz, uint32_t analog_gain /* 0..15 = 14..33 dB */, uint32_t digital_gain /* 0..59 x 0.53 dB */);
/* Two buffers wait at a time: the first two calls return at once, each later one when the first of the two is full, and
 * another can take its place. 0 ok, -1 timeout. */
int adc_queue(void *buf, uint32_t bytes);
int adc_done(void);                       /* would it return at once? */
void adc_close(void);

#endif
