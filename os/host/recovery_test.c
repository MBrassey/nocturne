/* USB recovery without a restart (src/recovery.c) on an emulated Cortex-M4, with a made-up boot ROM. Its routine starts
 * with the same two instructions as the player's, and then waits for ever for a computer. As in the player's, a command is
 * carried out inside the USB interrupt, and a program that the computer has sent starts right after that. */
#include <stdint.h>
void rom_usb(void);
#define USB_INTERRUPT rom_usb
#include "arm.h"
#include "crash.h"
#include "power.h"
#include "recovery.h"

#define COMMAND ((volatile uint8_t *)0x100ae8)
#define STATE   REG(0x100adc)
#define VTOR    REG(0xe000ed08)
#define CSR     REG(0xe000e010)
#define TIMER   (CSR & 1) /* it runs */
#define ENABLE  REG(0xe000e100)
#define DISABLE REG(0xe000e180)
#define TRIGGER REG(0xe000e200)
#define USB     (1u << 12)

static volatile uint32_t starts, prepared, usb_off, commands, late;
static volatile int wanted, cable = 1;
static uint8_t next[31];
static char what; /* n = nobody there, c = a computer, p = the cable is pulled out, l = a computer after the second start,
                   * a = the cable is pulled out after the computer has asked something,
                   * h = a computer again and again, with a timer so fast that it always runs out once more meanwhile */

void rom_first(void) { prepared++; }

/* The ROM's USB interrupt: takes a command and carries it out */
void rom_usb(void)
{
	for (int i = 0; i < 31; i++)
		COMMAND[i] = next[i];
	wanted = COMMAND[15] == 0xcd && (COMMAND[16] & 0x7f) == 0x20;
	commands++;
}

/* The computer sends one */
static void send(uint8_t kind, uint8_t sub)
{
	static const uint8_t head[4] = { 'U', 'S', 'B', 'C' };
	for (int i = 0; i < 31; i++)
		next[i] = i < 4 ? head[i] : 0;
	next[15] = kind;
	next[16] = sub;
	TRIGGER = USB;
	__asm__ volatile("dsb\n isb");
}

/* What the computer has sent, and started: with interrupts of its own, and the timer is not one of them. */
static void stray(void) { late++; CSR = 0; }
static void program(void)
{
	static uint32_t own[64] __attribute__((aligned(256)));
	int gone = !TIMER && VTOR == 0;
	for (int i = 1; i < 64; i++)
		own[i] = i == 3 ? first[3] : (uint32_t)stray;
	VTOR = (uint32_t)own;
	__asm__ volatile("dsb\n isb");
	for (volatile int i = 0; i < 20000; i++)
		;
	VTOR = 0;
	if (!gone || late)
		check(0, "a program from the computer starts without the timer");
}

/* the rest of the ROM's routine */
__attribute__((used, noreturn)) void rom_rest(uint32_t sp)
{
	uint32_t control, primask;
	__asm__ volatile("mrs %0, control\n mrs %1, primask" : "=r"(control), "=r"(primask));
	starts++;
	if (sp != 0x107f00 || control || primask || (REG(0xe000ed04) & 0x1ff))
		check(0, "the routine begins as after a restart");
	usb_off += !(FAKE(0xc0000000) & 0x18000);
	FAKE(0xc0000000) |= 0x18000;
	ENABLE = USB;
	if (what == 'h') {
		send(0xcd, 0x20);
		program();
		if (starts < 100)
			recovery_start();
		check(!late && prepared == 100 && commands == 100, "the timer goes without a last word, 100 times");
		end("recovery_test, in a hurry");
	}
	if (what == 'c' || what == 'a' || (what == 'l' && starts == 2)) {
		for (volatile int i = 0; i < 100000; i++)
			;
		STATE = 0x100;
		for (volatile int i = 0; i < 10000000; i++) /* far longer than it would have waited */
			;
		check(starts == (what == 'l' ? 2 : 1) && TIMER, "with a computer there it is left alone");
		send(0xcc, 0);
		check(commands == 1 && TIMER, "a question of the computer changes nothing");
		if (what == 'a') {
			cable = 0;
			for (;;)
				;
		}
		for (int i = 0; i < 10; i++) /* all at once, as a fast computer does */
			send(0xcd, 0x13);
		send(0xcd, 0x20);
		if (wanted) {
			DISABLE = USB;
			program();
		}
		check(commands == 12 && wanted && !late, "its program starts right after that, and no timer runs any more");
		check(prepared == starts, "each start went through the whole routine");
		end(what == 'c' ? "recovery_test, a computer" : "recovery_test, a computer at the second try");
	}
	for (;;)
		;
}
__asm__(
	".section .rom,\"ax\"\n .syntax unified\n .thumb\n"
	".org 0x2c\n bx lr\n"                                  /* 0x112c */
	".org 0x4c\n .word 0xffeef7ff, 0xfcf4f003\n"           /* 0x114c: bl 0x112c; bl 0x4b3c */
	" mov r0, sp\n ldr r1, =rom_rest\n bx r1\n .ltorg\n"
	".org 0x3a3c\n push {r4, lr}\n ldr r0, =rom_first\n blx r0\n pop {r4, pc}\n .ltorg\n" /* 0x4b3c */
	".previous\n");

int usb_powered(void) { return cable && (what != 'p' || !starts); }
void power_restart(void)
{
	if (what == 'n')
		check(REC->how == NO_COMPUTER && starts == 3 && prepared == 3 && usb_off == 3, "nobody there: USB is started three times, then the player goes back");
	else
		check((what == 'p' || what == 'a') && REC->how == CABLE_OUT && starts == 1, "the cable is pulled out: the player goes back");
	end(what == 'n' ? "recovery_test, nobody" : what == 'a' ? "recovery_test, asked and pulled" : "recovery_test, the cable");
	for (;;)
		;
}

void main(void)
{
	static struct { char *at; uint32_t size; } arg;
	static char line[80];
	arg.at = line;
	arg.size = sizeof(line);
	host(0x15, &arg);
	for (char *p = line; *p; p++)
		if (p == line || p[-1] == ' ')
			what = *p;
	__asm__ volatile("cpsie i\n sub sp, #64");
	FAKE(0xc0030000 + 0x1c) = 0;
	if (what == 'n')
		check(recovery_known(), "the routine is recognised");
	recovery_start();
}
