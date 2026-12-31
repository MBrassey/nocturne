@ The system starts here: from the boot loader (boot/stub.c), or over USB from the maker's loader (nocturne start). It gets
@ its own stack, the floating point unit, the other two parts of the program and empty variables, and calls main().
	.syntax unified
	.arch armv7e-m
	.fpu fpv4-sp-d16
	.thumb
	.equ	MORE_MARK, 0x45524f4d
	.section .more_head, "a", %progbits
	.word	MORE_MARK
	.section .text._start, "ax", %progbits
	.global _start
	.type _start, %function
_start:
	b.w	first

	.section .start, "ax", %progbits	@ where the decoders go later (AT_START in hw.h)
	.type first, %function
first:
	ldr	r0, =__stack_top
	mov	sp, r0
	@ enable CP10/CP11 (FPU)
	ldr	r0, =0xe000ed88
	ldr	r1, [r0]
	orr	r1, r1, #(0xf << 20)
	str	r1, [r0]
	dsb
	isb
	@ the boot program's storage functions lie where the stack goes: move them (nand.c)
	ldr	r0, =0x113900
	ldr	r1, =0x205000
	ldr	r2, [r0]
	ldr	r3, =0x7a024991
	cmp	r2, r3
	bne	1f
	ldr	r3, =0x1163d0
0:	ldr	r2, [r0], #4
	str	r2, [r1], #4
	cmp	r0, r3
	blo	0b
1:
	@ run from memory: the second and the third part of the system wait elsewhere, as USB cannot reach their places. With
	@ nocturne start the second is where the maker's loader goes, with tools/player.py, which needs that, where the pictures
	@ go; not among the variables, where the ROM has its stack. Otherwise the boot loader has already put both in their places.
	ldr	r5, =0x118000
	ldr	r3, =MORE_MARK
	ldr	r2, [r5]
	cmp	r2, r3
	it	ne
	ldrne	r5, =art_boot
	ldr	r2, [r5]
	cmp	r2, r3
	bne	1f
	ldr	r1, =0xc0040010		@ the memory's two address ranges, as the original boot record sets them
	ldr	r2, =0x200000
	ldr	r3, =0x207fff
	stmia	r1!, {r2, r3}
	ldr	r2, =0x300000
	ldr	r3, =0x307fff
	stmia	r1, {r2, r3}
	dsb
	mov	r0, r5
	ldr	r1, =__more_start
	ldr	r3, =__more_end
0:	ldr	r2, [r0], #4
	str	r2, [r1], #4
	cmp	r1, r3
	blo	0b
	movs	r2, #0			@ only once: the memory outlives a restart
	str	r2, [r5]
	ldr	r0, =__stack_bottom	@ and the third part, which has waited in the memory for the stack
	ldr	r1, =__side_start
	ldr	r3, =__side_end
0:	ldr	r2, [r0], #4
	str	r2, [r1], #4
	cmp	r1, r3
	blo	0b
	dsb
	isb
1:
	@ mark the unused stack, to see later how deep it went (crash.c)
	ldr	r0, =__stack_bottom
	ldr	r1, =0x57ac57ac
	mov	r2, sp
0:	cmp	r0, r2
	bhs	1f
	str	r1, [r0], #4
	b	0b
1:	@ clear the variables
	ldr	r0, =__bss_start
	ldr	r1, =__bss_end
	bl	clear
	ldr	r0, =__xbss_start
	ldr	r1, =__xbss_end
	bl	clear
	ldr	r0, =__extra_start
	ldr	r1, =__extra_end
	bl	clear
	b.w	main			@ and it never comes back

clear:
	movs	r2, #0
0:	cmp	r0, r1
	bhs	1f
	str	r2, [r0], #4
	b	0b
1:	bx	lr
	.ltorg

@ r0:r1 / r2:r3 -> quotient r0:r1, remainder r2:r3, bit by bit unless 32 bits are enough: the
@ library's own is faster, but takes 700 bytes
	.section .text.div, "ax", %progbits
	.global __aeabi_uldivmod
	.type __aeabi_uldivmod, %function
__aeabi_uldivmod:
	push	{r4-r8, lr}
	mov	r4, r2
	mov	r5, r3
	orrs	r6, r1, r3
	bne	1f
	udiv	r6, r0, r4
	mls	r2, r6, r4, r0
	mov	r0, r6
	pop	{r4-r8, pc}
1:	movs	r2, #0
	movs	r3, #0
	movs	r6, #64
2:	adds	r0, r0, r0
	adcs	r1, r1, r1
	adcs	r2, r2, r2
	adcs	r3, r3, r3
	subs	r7, r2, r4
	sbcs	r8, r3, r5
	ittt	cs
	movcs	r2, r7
	movcs	r3, r8
	addcs	r0, r0, #1
	subs	r6, #1
	bne	2b
	pop	{r4-r8, pc}
