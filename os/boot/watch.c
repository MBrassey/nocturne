/* The maker's chip check and storage driver wait for the storage chip without a limit, and now and then that never ends.
 * Here a timer runs alongside. When the time is over, or the program crashes, it notes where that was and ends the
 * program, as if it had returned. The loader makes its calls from inside its USB interrupt, so that one has to rank
 * behind the timer. If even the timer gets no chance, nothing feeds the watchdog, and the player restarts. */
#include "hw.h"
#include "watch.h"

#define SYST_CSR REG(0xe000e010)
#define SYST_RVR REG(0xe000e014)
#define SYST_CVR REG(0xe000e018)
#define USB_RANK REG(0xe000e40c) /* interrupt 12, in the lowest byte */
#define VTOR     REG(0xe000ed08)
#define SYST_RANK REG(0xe000ed20) /* in the highest byte */
#define FAULTS   (&REG(0xe000ed28)) /* what went wrong, whether it could be passed on, and where (with 0xe000ed38) */
#define MARK     REG(0x130000)   /* tools/flash.py: after a restart, recovery mode. The storage driver has a buffer there. */
#define TICK     480000u         /* a hundredth of a second: the loader runs at 48 MHz */
enum { CRASH = 3, TIMER = 15 };  /* the processor's own interrupts */

extern const void *watched_call(uint32_t program);
extern void watched_end(void), watched_break(void);
uint32_t watched_sp;
static uint32_t ticks, limit;

__asm__(
	".section .text.watched, \"ax\", %progbits\n .syntax unified\n .thumb\n .align 2\n"
	".global watched_call\n .thumb_func\n .type watched_call, %function\n"
	"watched_call:\n"
	"	push {r4-r11, lr}\n"
	"	sub sp, #4\n"
	"	ldr r1, =watched_sp\n"
	"	str sp, [r1]\n"
	"	blx r0\n"
	"	b 1f\n"
	".global watched_end\n .thumb_func\n .type watched_end, %function\n"
	"watched_end:\n" /* the interrupt returns to here instead of into the program */
	"	movs r0, #0\n"
	"1:	add sp, #4\n"
	"	pop {r4-r11, pc}\n"
	".global watched_break\n .thumb_func\n .type watched_break, %function\n"
	"watched_break:\n"
	"	mov r0, sp\n"
	"	push {r4-r11}\n"
	"	mov r1, sp\n"
	"	mov r2, lr\n"
	"	push {r2, r3}\n"
	"	bl watch_break\n"
	"	pop {r2, r3}\n"
	"	pop {r4-r11}\n"
	"	bx r2\n"
	"	.ltorg\n .previous\n");

static void copy(uint32_t *to, const volatile uint32_t *from, int n)
{
	while (n--)
		*to++ = *from++;
}

/* saved: what the processor put on the stack; kept: r4-r11 */
__attribute__((used)) void watch_break(uint32_t *saved, const uint32_t *kept, uint32_t exc)
{
	uint32_t why;
	__asm__("mrs %0, ipsr" : "=r"(why));
	WD_CTL |= 1;
	if (why == TIMER && ++ticks < limit)
		return;
	SYST_CSR = 0;
	struct report *r = &report;
	for (unsigned i = 0; i < sizeof(*r) / 4; i++)
		((volatile uint32_t *)r)[i] = 0;
	*(uint32_t *)r->what = 0x474e5548; /* "HUNG" */
	r->ticks = ticks;
	r->exc = exc;
	r->sp = (uint32_t)(saved + 8 + (saved[7] >> 9 & 1)); /* it may have left a word free, to keep the stack in step */
	r->fault[0] = why;
	r->fault[1] = FAULTS[0];
	r->fault[2] = FAULTS[1];
	r->fault[3] = FAULTS[4];
	FAULTS[0] = FAULTS[0]; /* writing them back clears them */
	FAULTS[1] = FAULTS[1];
	copy(r->saved, saved, 8);
	copy(r->kept, kept, 8);
	copy(r->storage, &REG(0xc0150000), 24);
	copy(r->dma, &REG(0xc0070400), 8);
	copy(r->pads, &PAD_CFG(0), 48);
	copy(r->pins, &GPIO_IN(0), 2);
	copy(r->clocks, &CMU_CTL, 16);
	uint32_t n = (watched_sp + 64 - r->sp) / 4;
	copy(r->stack, (uint32_t *)r->sp, n < 128 ? (int)n : 128);

	MARK = 0xadf0adf0;

	uint32_t *back = (uint32_t *)watched_sp - 8, psr = saved[7];
	for (int i = 0; i < 6; i++)
		back[i] = 0;
	back[6] = (uint32_t)watched_end & ~1u;
	back[7] = (psr & 0x1ff) | 1u << 24;
	__asm__ volatile("dsb\n msr msp, %0\n bx %1" : : "r"(back), "r"(exc) : "memory"); /* it reads back[] */
	__builtin_unreachable();
}

void watch_ready(void)
{
	USB_RANK = (USB_RANK & ~0xffu) | 0x80;
	SYST_RANK &= 0x00ffffffu;
}

const void *watch_call(uint32_t program, uint32_t hundredths)
{
	static struct { const void *at; uint32_t size; } hung;
	uint32_t *vector = (uint32_t *)VTOR, crash = vector[CRASH], timer = vector[TIMER];
	vector[CRASH] = vector[TIMER] = (uint32_t)watched_break;
	ticks = 0;
	limit = hundredths;
	SYST_RVR = TICK - 1;
	SYST_CVR = 0;
	__asm__ volatile("dsb" : : : "memory");
	SYST_CSR = 7;
	const void *r = watched_call(program | 1);
	SYST_CSR = 0;
	REG(0xe000ed04) = 1u << 25; /* the timer may have run out just now */
	__asm__ volatile("dsb\n isb" : : : "memory");
	vector[CRASH] = crash;
	vector[TIMER] = timer;
	if (r)
		return r;
	hung.at = &report;
	hung.size = sizeof(report);
	return &hung;
}
