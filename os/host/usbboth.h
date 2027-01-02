/* The player and a computer side by side, for the tests of the drives (usbdisk_test.c, usbcard_test.c): each has a clock of its own, and whoever is
 * behind goes on. The program that includes this has a CHECK() of its own and plays(), all that the player does; both() is called first. */
#ifndef USBBOTH_H
#define USBBOTH_H
#include <stdlib.h>
#include <ucontext.h>
#include "hw.h"

static void pass(double n);

/* On the player these lie in main memory, all of the program's own variables do not. */
uint8_t codec_place[20480], shared_buf[18432], more_buf[9216];
uint32_t codec_mem[4800];
extern uint8_t usb_more[16384];
static int reaches(const void *p, uint32_t n)
{
	const struct { const void *at; size_t size; } main_memory[] = { { codec_place, sizeof(codec_place) }, { codec_mem, sizeof(codec_mem) },
		{ shared_buf, sizeof(shared_buf) }, { usb_more, sizeof(usb_more) } };
	for (int i = 0; i < 4; i++)
		if ((uintptr_t)p - (uintptr_t)main_memory[i].at + n <= main_memory[i].size)
			return 1;
	return 0;
}
#include "usbchip.h"

/* ---- time: that of the player is us, of the computer wire */
static double wire;
static ucontext_t computer, player;
static int inside; /* the player runs */

#define APART 4 /* us that one may be ahead of the other: they take turns less often */
static void pass(double n)
{
	int ms = (int)(us / 1000);
	us += n;
	for (; ms < (int)(us / 1000); ms++)
		uh_frame();
	if (inside && us > wire + APART) {
		inside = 0;
		swapcontext(&player, &computer);
		inside = 1;
	}
}

static void spend(double n)
{
	for (wire += n; us < wire - APART;)
		swapcontext(&computer, &player);
	changes(); /* what the player wrote to a register last has happened, too */
}

static void live(double ms) { while (ms > 0) spend(ms < 1 ? ms * 1000 : 1000), ms--; }

/* The player is on, at a cable */
static void both(void (*plays)(void))
{
	static char stack[1 << 17];
	for (int i = 0; i < 4; i++)
		for (uint32_t k = 0; k < room[i].size; k++)
			memory[i][k] = (uint8_t)rand();
	clock_start();
	cpu_speed(MHZ_96);
	speed_start();
	cable = 1;
	getcontext(&player);
	player.uc_stack.ss_sp = stack;
	player.uc_stack.ss_size = sizeof(stack);
	makecontext(&player, plays, 0);
}

#endif
