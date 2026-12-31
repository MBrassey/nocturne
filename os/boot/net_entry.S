@ The safety net (net.c): what the player's own boot program is led to instead of its next part, and the ways from there to C and back.
#include "net.h"
#ifdef QUIET
#define NO_NUMBER onward
#define VERSION 0x80000001
#else
#define NO_NUMBER 1f
#define VERSION 1
#endif
	.syntax unified
	.arch	armv7e-m
	.thumb

@ What tools/bootlogo.py reads and fills in. It finds all these places in the player's own boot program by itself.
@ The name, its place (0x110700, 0x1e00 in the boot record) and the meaning of the word behind it are the same in every version, for ever:
@ the installer knows by them what is on a player, and the system whether it was started with a net.
	.section .head, "ax", %progbits
	.ascii	"Nocturne net"
	.word	VERSION			@ its highest bit is set in the quiet net, and only there
	.word	first + 1		@ this address goes into the boot program instead of..
	.global	record
record:	.word	0			@ ..this one: where its main part begins
	.word	0, 0			@ the word that leads to the program for the startup picture, and what it says
	.word	0, 0			@ the word that leads to the boot loader, and what it says
	.word	0			@ the instruction that keeps interrupts out

@ ---- The first instructions of every start ----
@
@ They are the only ones that stand between a mistake in the rest of the net and a player that nobody can reach: the player always takes
@ the first copy of its boot program that has a right check sum, whatever becomes of it then. So they count every start, and after six in
@ a row that came to nothing they lead straight to USB recovery.
@
@ They rely on one thing: r0 = the boot ROM's USB recovery, as the boot ROM hands it on. No other register, flag or memory is taken for
@ granted. They change r2, r3 and r12, in which the boot program expects nothing here, and use no stack.
@
@ With QUIET (net_quiet.bin) no number means more: the boot program goes on as if there was no net. So the net can be tried from the
@ storage of a player, and takes part in a start only if a computer has left a number in memory. Without power that is gone. The two
@ branches are long ones in both, so that all the rest lies at the same places (tools/test_net.py).
	.section .first, "ax", %progbits
	.balign	4
	.global	first
	.type	first, %function
first:
	ldr	r2, =COUNT		@ r2 = where the number of such starts is kept, in memory that a restart leaves alone
	ldr	r3, [r2]		@ r3 = the number with its mark
	ldr	r12, [r2, #4]		@ r12 = the same with every bit turned round, if we have written it
	mvn	r12, r12		@ r12 = turned back
	cmp	r3, r12			@ do both say the same?
	bne.w	NO_NUMBER		@ no: the player has just been switched on, and its memory holds anything. None so far
	ldr	r12, =MARK		@ r12 = the mark
	subs	r3, r3, r12		@ r3 = the number alone, or something far too large if there is no mark
	cmp	r3, #LAST		@ compared with the most that it can be
	bhi.w	NO_NUMBER		@ more: that is no number of ours. None so far
	blo	2f			@ less: on with it
	ldr	r12, =POWER		@ exactly that many. r12 = the register that tells of the cable
	ldr	r12, [r12]		@ r12 = what it says
	tst	r12, #CABLE		@ is there power from a cable?
	beq	3f			@ no: then there is no USB recovery. The number stays as it is, and on it goes
	movs	r3, #0			@ r3 = 0
	str	r3, [r2]		@ the number is forgotten, for the start after USB recovery is to be a normal one
	str	r3, [r2, #4]		@ and so is its other half: two zeros do not fit together
	bx	r0			@ to USB recovery, which never comes back
1:	movs	r3, #0			@ r3 = none so far
2:	adds	r3, r3, #1		@ r3 = with this one, which has come to nothing yet
	ldr	r12, =MARK		@ r12 = the mark
	add	r3, r3, r12		@ r3 = the number with its mark
	str	r3, [r2]		@ kept
	mvn	r3, r3			@ r3 = the same with every bit turned round
	str	r3, [r2, #4]		@ kept, too. If the power goes away between these two, they do not fit: none
3:	b	to_begin		@ on to the rest of the net
	.ltorg

@ ---- To C, and back to the boot program with its registers as they were ----
	.section .text.glue, "ax", %progbits
	.type	to_begin, %function
to_begin:
	push	{r0-r12, lr}
	mov	r0, sp			@ begin() may put something else in the place of r0
	bl	begin
	pop	{r0-r12, lr}
onward:
	ldr	r2, =record
	ldr	r2, [r2]		@ as the boot program's own lines would have left it
	bx	r2

	.global	to_loader
	.type	to_loader, %function
to_loader:				@ the boot program takes this for the boot loader
	sub	sp, #8
	push	{r0-r12, lr}
	bl	arrived			@ returns where that is
	str	r0, [sp, #56]
	pop	{r0-r12, lr}
	ldr	pc, [sp], #8

@ ---- Interrupts: with the place where they came in between ----
	.global	on_tick, on_fault
	.type	on_tick, %function
	.type	on_fault, %function
on_tick:
	mov	r0, sp
	b	tick
on_fault:
	mov	r0, sp
	b	fault
	.ltorg
