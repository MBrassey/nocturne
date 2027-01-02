@ The way into Nocturne, when all of its parts are in the memory. See parts.c.
	.syntax unified
	.arch armv7e-m
	.thumb

	.section .text.enter_a02os, "ax", %progbits
	.global enter_a02os
	.type enter_a02os, %function
enter_a02os:
	cpsid	i
	ldr	r0, =0xe000e180		@ NVIC ICER0..7 / ICPR0..7: nothing can interrupt Nocturne
	mvn	r1, #0
	movs	r2, #8
2:	str	r1, [r0], #4
	subs	r2, r2, #1
	bne	2b
	ldr	r0, =0xe000e280
	movs	r2, #8
3:	str	r1, [r0], #4
	subs	r2, r2, #1
	bne	3b
	ldr	r0, =0xe000ed08		@ vector table back to the boot ROM's (BREC's is gone)
	movs	r1, #0
	str	r1, [r0]
	ldr	r0, =0xe000e010		@ SysTick off
	str	r1, [r0]
	ldr	r0, =0xc003001c		@ watchdog on, about 5 s (as wdt_arm in hw.h): a failed start restarts
	ldr	r1, [r0]
	bic	r1, r1, #0x2e
	orr	r1, r1, #0x1b
	str	r1, [r0]
	ldr	r0, =fallback_start	@ copy the fallback to 0x11fe00 (not used before main() runs)
	ldr	r1, =0x11fe00
	ldr	r2, =fallback_end
4:	ldr	r3, [r0], #4
	str	r3, [r1], #4
	cmp	r0, r2
	blo	4b
	dsb
	isb
	ldr	r0, =0x11ff00
	mov	sp, r0
	ldr	lr, =0x11fe01		@ if main() ever returns: USB recovery
	ldr	r0, =0x120001
	bx	r0
	.ltorg

	.balign 4
fallback_start:				@ position-independent: ADFU magic + watchdog reset
	movw	r0, #0x0000
	movt	r0, #0x0013
	movw	r1, #0xadf0
	movt	r1, #0xadf0
	str	r1, [r0]
	movw	r0, #0x001c
	movt	r0, #0xc003
	movs	r1, #0x5f
	str	r1, [r0]
5:	b	5b
	.balign 4
fallback_end:
