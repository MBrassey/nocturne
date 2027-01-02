@ The system starts here: from the boot loader (boot/stub.c), or over USB from the maker's loader (nocturne start). It gets
@ its own stack, the floating point unit, the other two parts of the program and empty variables, and calls main().
	.syntax unified
	.arch armv7e-m
	.fpu fpv4-sp-d16
	.thumb
	.equ	MORE_MARK, 0x45524f4d
	.equ	SYSTEM, 0x120000	@ CODE in link.ld
	.section .more_head, "a", %progbits
	.word	MORE_MARK
	.section .text._start, "ax", %progbits
	.global _start
	.type _start, %function
_start:
	b.w	unpack

@ All that only the start needs is packed in the system's file, and the fourth part of the system, too (tools/mkstart.py). The first goes to
@ where the decoders go later (AT_START in hw.h), and the packed bytes are there already, in the upper part of that place. The fourth part comes
@ first, and goes away from there. What gets unpacked then follows closely behind what has been read. These lines are at the very end, and stay.
@ They need no stack yet.
@ First they look whether all of it is as it was built, and so is the first part of the system in front of it, as what gets unpacked also refers to
@ that. The boot loader has only added up the words of the file, and that does not show if two sectors have changed places. If something is wrong
@ the player restarts before anything runs or is written: the boot loader has counted this start, and after three of them comes the original system.
	.section .unpack, "ax", %progbits
	.global packed
packed:
	.word	0			@ where the packed bytes begin; mkstart.py says it..
its_sum:
	.word	0			@ ..and the sum of all in front of this one, from the beginning of the system: FNV-1a, by words
	.type unpack, %function
unpack:
	cpsid	i			@ over USB somebody else's variables lie in one of these places
	mov	r0, #SYSTEM
	adr	r4, its_sum
	ldr	r5, =16777619
	ldr	r3, =2166136261
0:	ldr	r2, [r0], #4
	eors	r3, r2
	muls	r3, r5, r3
	cmp	r0, r4
	blo	0b
	ldr	r2, [r0]
	cmp	r3, r2
	beq	1f
	ldr	r0, =0xc003001c		@ the watchdog, as in power_restart()
	ldr	r1, [r0]
	bic	r1, #0x2e
	orr	r1, #0x11
	str	r1, [r0]
0:	b	0b
1:	ldr	r0, packed		@ r0: what comes next
	ldr	r1, =__fourth_start	@ r1: where to
	ldr	r6, =__fourth_end
	bl	block
	ldr	r1, =__codec_start
	ldr	r6, =__start_end
	bl	block
	dsb
	isb
	b.w	first

block:	mov	r8, lr
	mov	r9, r1
	mov	r2, #0x80000000		@ r2: the bits that wait, the next one on top, and a 1 behind the last one
1:	bl	number			@ bytes as they are: how many, and then they
2:	ldrb	r4, [r0], #1
	strb	r4, [r1], #1
	subs	r3, #1
	bne	2b
	bl	next
	bcs	3f
	bl	number			@ 0: some that were there before, from as far back as the last time. How many
	b	4f
3:	bl	number			@ 1: from elsewhere. How far back, less 1: the upper bits, with 1 more..
	subs	r3, #1
	ldrb	r5, [r0], #1		@ ..and the lower eight
	orr	r5, r5, r3, lsl #8
	mvns	r5, r5			@ r5: so far back, below 0
	bl	number			@ how many, less 1
	adds	r3, #1
4:	ldrb	r4, [r1, r5]
	strb	r4, [r1], #1
	subs	r3, #1
	bne	4b
	bl	next
	bcs	3b			@ behind those a 1 says the same,
	b	1b			@ and a 0 stands for bytes as they are

calls:	subs	r6, #2			@ at last the calls (BL): in there the halfwords to their targets are counted from 0, and not from the call
	mov	r1, r9
5:	ldrh	r2, [r1]		@ 11110 and the upper 11 bits of that..
	ldrh	r3, [r1, #2]		@ ..11111 and the lower ones
	lsrs	r4, r2, #11
	cmp	r4, #0x1e
	bne	6f
	lsrs	r4, r3, #11
	cmp	r4, #0x1f
	bne	6f
	bfi	r3, r2, #11, #11
	sub	r3, r3, r1, lsr #1
	lsrs	r4, r3, #11
	bfi	r2, r4, #0, #11
	strh	r2, [r1], #2
	orr	r3, r3, #0xf800
	strh	r3, [r1]
6:	adds	r1, #2
	cmp	r1, r6
	blo	5b
	bx	r8

number:	mov	r7, lr			@ r3: 1, and then a digit after each 1, until there is a 0
	movs	r3, #1
0:	bl	bit
	it	cc
	bxcc	r7
	bl	bit
	adcs	r3, r3
	b	0b

next:	cmp	r1, r6			@ behind each piece: another one? Then its first bit
	bhs	calls
bit:	lsls	r2, #1			@ into the carry
	bne	0f
	ldrb	r2, [r0], #1
	lsls	r2, #1
	adds	r2, #1
	lsls	r2, #24
0:	bx	lr
	.ltorg

	.section .start, "ax", %progbits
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
	movs	r2, #0			@ only once: the memory outlives a restart. And with it what the boot loader has told another system: BOOTED in update.h
	str	r2, [r5]
	ldr	r0, =0x137d80
	strd	r2, r2, [r0]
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
	ldr	r0, =__gap_start
	ldr	r1, =__gap_end
	bl	clear
	ldr	r0, =__tail_start
	ldr	r1, =__tail_end
	bl	clear
	ldr	r0, =__edge_start
	ldr	r1, =__edge_end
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
