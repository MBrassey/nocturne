@ The boot loader's entry (0x108000), and the way to the original system. See stub.c.
	.syntax unified
	.arch armv7e-m
	.thumb

	.section .text.entry, "ax", %progbits
	.global _start
	.type _start, %function
_start:					@ called by BREC: blx 0x108001, r0 = *(u32 *)0
	push	{r0-r12, lr}
	ldr	r0, =saved_sp
	str	sp, [r0]
	ldr	r1, =0xe000e010		@ remember SysTick (used here; the original system gets it back)
	ldr	r2, [r1]
	str	r2, [r0, #4]
	ldr	r2, [r1, #4]
	str	r2, [r0, #8]
	bl	stub_main		@ never returns

	.section .tramp, "ax", %progbits	@ 0x109200: never overwritten by the copy of the original
	.global stock_boot
	.type stock_boot, %function
stock_boot:				@ put the original KER_INIT back at 0x108000 and run it
	ldr	r0, =orig_ker_init
	ldr	r1, =0x108000
	ldr	r2, =(0xa00 / 4)
1:	ldr	r3, [r0], #4
	str	r3, [r1], #4
	subs	r2, r2, #1
	bne	1b
	dsb
	isb
	ldr	r0, =saved_sp
	ldr	r1, =0xe000e010		@ SysTick back as BREC left it
	movs	r2, #0
	str	r2, [r1]
	ldr	r2, [r0, #8]
	str	r2, [r1, #4]
	movs	r2, #0
	str	r2, [r1, #8]
	ldr	r2, [r0, #4]
	str	r2, [r1]
	ldr	sp, [r0]
	pop	{r0-r12, lr}		@ exactly as BREC called us
	ldr	r12, =0x108001
	bx	r12

	.ltorg

@ While updates are concerned: a crash is a failed start like one that hangs, and over at once. The table that was there before belongs to the
@ boot program, which stands still then, until the watchdog ends it, or to the safety net (net.c): that one would go to USB recovery before the
@ loader has come to a version that runs. For the installed version that is right, so that one has the table that was there before.
	.section .rodata.on_crash, "a", %progbits
	.balign 128			@ the processor wants it like that
	.global on_crash
on_crash:
	.rept	16
	.word	crashed
	.endr

	.section .text.crashed, "ax", %progbits
	.type crashed, %function
crashed:				@ no stack: that may be what is wrong
	ldr	r0, =0xc003001c		@ the watchdog restarts the player now
	movs	r1, #0x5f
	str	r1, [r0]
1:	b	1b
	.ltorg

	.section .tramp, "ax", %progbits
	.balign 4
	.global saved_sp
saved_sp:
	.word	0		@ +0 BREC's sp, +4 SYST_CSR, +8 SYST_RVR
	.word	0
	.word	0

	.section .orig, "a", %progbits	@ 0x108800: tools/image.py puts the player's own KER_INIT here
	.global orig_ker_init
orig_ker_init:
	.fill	0xa00, 1, 0
