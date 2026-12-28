/* SysTick as a free-running cycle counter (interrupt off). */
#include "hw.h"
#define SYST_CSR REG(0xe000e010)
#define SYST_RVR REG(0xe000e014)
#define SYST_CVR REG(0xe000e018)
uint32_t cycles(void)
{
	static uint32_t total, last;
	if ((SYST_CSR & 5) != 5) {
		SYST_RVR = 0xffffff;
		SYST_CVR = 0;
		SYST_CSR = 5; /* processor clock, enabled, no interrupt */
		last = SYST_CVR & 0xffffff;
	}
	uint32_t now = SYST_CVR & 0xffffff;
	total += (last - now) & 0xffffff;
	last = now;
	return total;
}
