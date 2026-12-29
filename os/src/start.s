@ A02-OS entry. Loaded to 0x120000 by actions_dump and entered at 0x120001 (Thumb).
@ Switches to our own stack, enables the FPU, zeroes .bss, calls main(), then returns to the
@ loader (adfus) with main's return value so the host can read a result block.
	.syntax unified
	.arch armv7e-m
	.fpu fpv4-sp-d16
	.thumb
	.section .text._start, "ax", %progbits
	.global _start
	.type _start, %function
_start:
	push	{r4-r7, lr}
	mov	r4, sp
	ldr	r0, =__stack_top
	mov	sp, r0
	push	{r4}
	sub	sp, sp, #4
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
	@ mark the unused stack, to see later how deep it went (crash.c)
	ldr	r0, =__stack_bottom
	ldr	r1, =0x57ac57ac
	mov	r2, sp
0:	cmp	r0, r2
	bhs	1f
	str	r1, [r0], #4
	b	0b
1:	@ zero .bss
	ldr	r0, =__bss_start
	ldr	r1, =__bss_end
	movs	r2, #0
1:	cmp	r0, r1
	bhs	2f
	str	r2, [r0], #4
	b	1b
2:	bl	main
	add	sp, sp, #4
	pop	{r4}
	mov	sp, r4
	pop	{r4-r7, pc}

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
