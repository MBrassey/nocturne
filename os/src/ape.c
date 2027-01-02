/* Monkey's Audio: lossless, 8 to 24 bits a sample, one or two channels, as its versions since 3.93 have packed it.
 * The song is cut into frames of a second or more, each of which can be unpacked on its own, but only from its beginning. A sample
 * comes out in three steps: a number from the range coder; then filters of 16 to 256 taps, which learn from each sample and need
 * most of the time; then a small filter that also knows the other channel. BLOCK samples at a time go through all of them. */
#include <string.h>
#include "codec.h"
#include "bits.h"
#include "halve.h"
#include "player.h"
#include "audio.h"

#define BLOCK 192 /* samples: a sixth of a piece */
#define AHEAD 16  /* bytes that one number may take, and some more */
#define FAST __attribute__((optimize("O2")))
#define INLINE static inline __attribute__((always_inline))
#define STORED __asm__ volatile("" : : : "memory") /* or the compiler stores everything twice, as it wants to remember it */

#ifdef __ARM_FEATURE_DSP
#include <arm_acle.h>
#define positive(v) (int32_t)__usat(v, 1)
INLINE int32_t add_byte(int32_t x, uint32_t bytes, const int i)
{
	__asm__("sxtab %0, %0, %1, ror %2" : "+r"(x) : "r"(bytes), "I"(8 * i));
	return x;
}
#else
static int32_t positive(int32_t v) { return v > 0; }
static int32_t add_byte(int32_t x, uint32_t bytes, int i) { return x + (int8_t)(bytes >> 8 * i); }
#endif
INLINE int32_t sign(int32_t v) { return positive(v) | v >> 31; }
INLINE uint32_t pair(int32_t low, int32_t high) { return ((uint32_t)low & 0xffff) | (uint32_t)high << 16; }
INLINE int32_t high(int32_t v) { return (int32_t)((uint32_t)v + 0x8000) >> 16; } /* what is above its low half, taken with a sign */
INLINE int32_t fade(int32_t v) { return (int32_t)((uint32_t)v * 31) >> 5; }

/* ---------- the filters that learn ---------- */

/* What is left of a sample after a filter's guess says in which direction its taps should have been; how far each of them then goes
 * there, the loudness of the sample that it met says: that is its move. plainly() does just that, for the simulator and as the
 * measure for the test (host/ape_test.c). It takes far too long for the player, which would have to fetch and store all taps
 * for each sample. So learn() makes four samples in one go: each pair of taps is fetched once, multiplied with four samples in a
 * row, moved by all four steps together, and stored. Two things make that possible:
 * - Each of the four steps goes the one way or the other, as the signs of the four numbers say, which are known before. So the
 *   moves of four taps are one of 16 sums, all of which are made once, when a group of samples is new: struct past.
 * - For the second to fourth sample the moves of the steps before them come too late. What is missing is a sum over all taps of
 *   moves times samples, 1, 2 or 3 places on: these are kept, and only what enters and leaves them has to be reckoned.
 * The last four taps meet samples of the group itself: they are treated one by one, as they stand. */

struct past { uint32_t x[2], moves[16]; }; /* four samples; the bytes of a sum are for the 1st, 3rd, 2nd and 4th tap */

enum { NEW, OLD, WIDE }; /* since version 3.98; before; new, and the sums do not go round at 32 bits while they are rounded */

struct filter {
	struct { int16_t *tap; uint32_t ahead; const void *way; } loop[2]; /* how learn() enters its two loops */
	struct past *old;       /* 24: the oldest group */
	struct past *ring;      /* 28: the first of `bytes`, which stand there twice, so that as many always lie in a row */
	uint32_t bytes;         /* 32 */
	int16_t *end;           /* 36: the last taps but eight, where the loops end */
	uint32_t scale, half;   /* 40: for the shift, and for rounding */
	uint32_t average;       /* 48: loudness of the samples */
	uint32_t moves;         /* 52: of the newest group in one step, bytes as above */
	uint32_t sum[6];        /* 56: moves times samples 1, 2 and 3 places on; 1 and 2 on for the second step, 1 on for the third */
	uint32_t was[6];        /* 80: parts of these for the group before */
	uint32_t more[3], calm; /* 104: from beyond(), for the second to fourth sample; 0 if there is something */
	uint32_t kind;          /* 120 */
	int16_t *tap;
	uint32_t size, shift;
};

#if !defined __ARM_FEATURE_DSP || defined TEST
struct met { int16_t x, move; }; /* a sample, and what it moves the taps that meet it */

__attribute__((no_sanitize_coverage)) /* no time goes by for sim/turns.h: the player has learn() instead */
static void plainly(struct filter *f, int32_t *r, uint32_t n)
{
	struct met met[256 + BLOCK], *new = met + f->size;
	memcpy(met, f->ring, f->size * sizeof(*met));
	for (uint32_t i = 0; i < n; i++) {
		int by = (r[i] > 0) - (r[i] < 0), move = 0;
		uint32_t sum = f->half;
		for (uint32_t k = 0, age = f->size; age--; k++) {
			int times = age >= 8 ? 1 : f->kind == OLD ? age < 4 ? 4 : 2 : age ? age < 2 ? 4 : 2 : 8;
			sum += (uint32_t)(f->tap[k] * met[i + k].x);
			f->tap[k] = (int16_t)(f->tap[k] + by * times * met[i + k].move);
		}
		int32_t guess = f->kind == WIDE ? (((int32_t)sum >> (f->shift - 1)) + 1) >> 1 : (int32_t)sum >> f->shift;
		int32_t out = r[i] = (int32_t)((uint32_t)r[i] + (uint32_t)guess);
		uint32_t loud = out < 0 ? -(uint32_t)out : (uint32_t)out;
		if (loud)
			move = f->kind == OLD ? 1 : loud > 3 * f->average ? 4 : 3 * loud > 4 * f->average ? 2 : 1;
		f->average += (uint32_t)((int32_t)(loud - f->average) / 16);
		new[i] = (struct met){ (int16_t)(out > 32767 ? 32767 : out < -32768 ? -32768 : out), (int16_t)(out < 0 ? -move : move) };
	}
	memcpy(f->ring, met + n, f->size * sizeof(*met));
}
#endif

#ifdef __ARM_FEATURE_DSP
extern void learn(struct filter *f, int32_t *r, uint32_t groups);
extern const uint8_t turn[], other_turn[];
#define UNIT 76       /* bytes of code for four taps in the first loop, which has 16 of them */
#define OTHER_UNIT 84 /* and in the other, which has 8 */
__asm__(R"(
	.syntax unified
	.text
	.align	2

	.set	OLD, 24		@ struct filter
	.set	RING, 28
	.set	BYTES, 32
	.set	END, 36
	.set	SCALE, 40
	.set	HALF, 44
	.set	AVERAGE, 48
	.set	MOVES, 52
	.set	SUM, 56
	.set	WAS, 80
	.set	MORE, 104
	.set	CALM, 116
	.set	KIND, 120

	.set	F, 16		@ on the stack, behind four sums: the arguments
	.set	R, 20
	.set	GROUPS, 24
	.set	E, 28		@ end
	.set	S, 32		@ scale
	.set	M, 36		@ moves
	.set	L, 40		@ three sums
	.set	Z, 52		@ signs, a zero taken as negative
	.set	FRAME, 60

@ Four taps and four samples. \a, \b and \o are x0|x1, x2|x3 and x2|x1; afterwards \a, \o and \b are the same of the next four.
	.macro	unit a b o k zeros=0 double=0
	ldr.w	r3, [r0, #8 * (\k)]
	ldr.w	r11, [r0, #8 * (\k) + 4]
	ldr.w	r12, [r2, #72 * (\k) + 8]
	smlad	r4, r3, \a, r4
	.if	\zeros
	ldr.w	\a, [lr, #72 * (\k) + 8]
	shadd8	r12, r12, \a
	.endif
	.if	\double
	sadd8	r12, r12, r12
	.endif
	smladx	r5, r3, \o, r5
	smlad	r6, r3, \b, r6
	smlad	r4, r11, \b, r4
	ldr.w	\a, [r1, #72 * (\k) + 72]
	ldr.w	\o, [r1, #72 * (\k) + 76]
	pkhbt	\b, \a, \b
	smladx	r5, r11, \b, r5
	smlad	r6, r11, \a, r6
	smladx	r7, r3, \b, r7
	pkhbt	\b, \o, \a
	smladx	r7, r11, \b, r7
	sxtab16	r3, r3, r12
	sxtab16	r11, r11, r12, ror #8
	str.w	r3, [r0, #8 * (\k)]
	str.w	r11, [r0, #8 * (\k) + 4]
	.endm

	.macro	units n zeros=0
	.set	k, 0
	.rept	\n / 2
	unit	r8, r9, r10, k, \zeros
	unit	r8, r10, r9, k + 1, \zeros
	.set	k, k + 2
	.endr
	add	r0, r0, #8 * \n
	add	r1, r1, #72 * \n
	add	r2, r2, #72 * \n
	.endm

@ r4 to r6: the directions of the first three steps. What these add to the later samples goes to r4 to r7, where all products will be
@ added up. The oldest group leaves the sums, one sample with each step. r1 and r2 get ready for the loop.
	.macro	before
	ldr	r1, [r0, #OLD]
	ldm	r1, {r3, r7, r8, r9}
	ldr.w	r10, [r1, #72]
	ldr.w	r11, [r1, #76]
	shsub8	r8, r8, r9
	sxtb16	r9, r8, ror #8
	sxtb16	r8, r8
	smulbt	r12, r8, r3
	pkhbt	r3, r10, r7
	smultb	lr, r8, r7
	pkhbt	r11, r11, r10
	smuad	r10, r9, r10
	smlatt	r10, r8, r7, r10
	smulbb	r7, r8, r7
	smuadx	r8, r8, r3
	smladx	r11, r9, r11, r8
	smuadx	r3, r9, r3
	ldr.w	r8, [r0, #SUM + 20]
	ldr.w	r9, [r0, #SUM + 16]
	sub	r8, r8, r12
	sub	r8, r8, lr
	sub	r9, r9, r7
	sub	r3, r8, r3
	sub	r10, r9, r10
	ldr	r7, [r0, #SUM + 8]
	ldr.w	lr, [r0, #SUM + 12]
	sub	r11, r7, r11
	sub	lr, lr, r12
	str	r3, [sp, #L]
	str.w	r10, [sp, #L + 4]
	str.w	r11, [sp, #L + 8]
	ldr	r3, [r0, #HALF]
	ldr.w	r10, [r0, #SUM]
	ldr.w	r11, [r0, #SUM + 4]
	mla	r7, r4, r7, r3
	mla	r7, r5, r9, r7
	mla	r7, r6, r8, r7
	mla	r6, r4, r11, r3
	mla	r6, r5, lr, r6
	mla	r5, r4, r10, r3
	mov	r4, r3
	ldr.w	r8, [r1]
	ldr.w	r9, [r1, #4]
	pkhbt	r10, r9, r8
	add	r2, r1, r2, lsl #2
	.endm

	.macro	into reg half v		@ a half of a register gets a value
	.ifc	\half, b
	pkhbt	\reg, \v, \reg
	.else
	pkhbt	\reg, \reg, \v, lsl #16
	.endif
	.endm

@ Sample j with the last four taps, r4 to r7. For each of them: which halves have the sample that it meets, and its move.
	.macro	step kind j x4 m4 h4 x3 m3 h3 x2 m2 h2 x1 m1 h1
	ldr	r2, [r0, #4 * \j]
	ldr	r1, [sp, #4 * \j]
	ldr.w	lr, [sp, #S]
	smlab\h4	r1, r4, \x4, r1
	smlab\h3	r1, r5, \x3, r1
	smlab\h2	r1, r6, \x2, r1
	smlab\h1	r1, r7, \x1, r1
	.if	\kind == 2
	smmlar	r3, r1, lr, r2
	.else
	smmla	r3, r1, lr, r2
	.endif
	str	r3, [r0, #4 * \j]
	usat	r1, #1, r2
	orr	r1, r1, r2, asr #31
	.if	\kind == 1
	lsls	r1, r1, #2
	smla\h4\()b	r4, \m4, r1, r4
	smla\h3\()b	r5, \m3, r1, r5
	smla\h2\()b	r6, \m2, r1, r6
	.else
	lsls	r1, r1, #1
	pkhbt	r2, r1, r1, lsl #17
	lsls	r1, r1, #2
	smla\h4\()b	r4, \m4, r2, r4
	smla\h3\()b	r5, \m3, r2, r5
	smla\h2\()t	r6, \m2, r2, r6
	.endif
	smla\h1\()b	r7, \m1, r1, r7
	eor	r1, r3, r3, asr #31
	sub	r1, r1, r3, asr #31
	ssat	r2, #16, r3
	into	\x4, \h4, r2
	usat	r2, #1, r1
	.if	\kind != 1
	sub	lr, r1, r12
	add	r1, lr, lr, lsl #1
	cmp	r1, r12
	ittt	gt
	movgt	r2, #2
	cmpgt	lr, r12, lsl #1
	movgt	r2, #4
	asrs	r1, r1, #31
	add	lr, lr, r1, lsr #28
	add	r12, r12, lr, asr #4
	.endif
	eor	r2, r2, r3, asr #31
	sub	r2, r2, r3, asr #31
	into	\m4, \h4, r2
	.endm

	.macro	steps kind
	step	\kind, 0, r8, r9, b, r8, r9, t, r10, r11, b, r10, r11, t
	step	\kind, 1, r8, r9, t, r10, r11, b, r10, r11, t, r8, r9, b
	step	\kind, 2, r10, r11, b, r10, r11, t, r8, r9, b, r8, r9, t
	step	\kind, 3, r10, r11, t, r8, r9, b, r8, r9, t, r10, r11, b
	.endm

	.thumb_func
	.type	learn, %function
learn:
	push	{r4-r11, lr}
	sub	sp, sp, #FRAME
	str	r0, [sp, #F]
	str	r1, [sp, #R]
	str	r2, [sp, #GROUPS]
	ldr	r2, [r0, #END]
	ldr	r3, [r0, #SCALE]
	str	r2, [sp, #E]
	str	r3, [sp, #S]

group:
	ldm	r1, {r4-r7}
	lsrs	r2, r7, #31
	lsls	r3, r6, #1
	adcs	r2, r2
	lsls	r3, r5, #1
	adcs	r2, r2
	lsls	r3, r4, #1
	adcs	r2, r2
	ldr	r3, [r0, #CALM]
	cmp	r4, #0
	itttt	ne
	cmpne	r5, #0
	cmpne	r6, #0
	cmpne	r7, #0
	cmpne	r3, #0
	beq.w	zeros
	mov	r8, #1
	orr	r4, r8, r4, asr #31
	orr	r5, r8, r5, asr #31
	orr	r6, r8, r6, asr #31
	before
	ldr	r3, [r0, #4]
	ldr.w	r12, [r0, #8]
	ldr	r0, [r0]
	subs	r1, r1, r3
	subs	r2, r2, r3
	bx	r12

	.thumb_func
turn:
	units	16
	ldr	r3, [sp, #E]
	cmp	r0, r3
	bne.w	turn
	unit	r8, r9, r10, 0, 0, 1

last:	@ the last four taps
	stm	sp, {r4-r7}
	ldr	r4, [r0, #8]
	ldr	r6, [r0, #12]
	ldr	r3, [sp, #F]
	asrs	r5, r4, #16
	asrs	r7, r6, #16
	ldr.w	r11, [r3, #MOVES]
	ldr.w	r12, [r3, #AVERAGE]
	ldr	r1, [r3, #KIND]
	ldr	r0, [sp, #R]
	str.w	r11, [sp, #M]
	sxtb16	r9, r11
	sxtb16	r11, r11, ror #8
	cmp	r1, #1
	bhs.w	others
	steps	0

store:
	ldr.w	lr, [sp, #E]
	pkhbt	r4, r4, r5, lsl #16
	pkhbt	r6, r6, r7, lsl #16
	str.w	r4, [lr, #8]
	str.w	r6, [lr, #12]
	ldr	r0, [sp, #F]
	smulbt	r4, r9, r8
	smultb	r5, r9, r10
	smulbb	r6, r9, r10
	ldr	r1, [r0, #OLD]
	ldr	r2, [r0, #BYTES]
	str.w	r12, [r0, #AVERAGE]
	str.w	r8, [r1]
	str.w	r10, [r1, #4]
	add	r1, r1, r2
	str.w	r8, [r1]
	str.w	r10, [r1, #4]
	uxtb16	r9, r9
	uxtb16	r11, r11
	orr	r11, r9, r11, lsl #8
	str.w	r11, [r0, #MOVES]
	@ the last group enters the sums, twice as it moves the taps twice as far at first, and the one before stays there only once
	ldr.w	r12, [sp, #M]
	ldr	r3, [r1, #-68]
	sxtb16	r7, r12
	sxtb16	r2, r12, ror #8
	pkhbt	r10, r10, r8
	smuad	r9, r2, r8
	smlatt	r9, r7, r3, r9
	pkhbt	r3, r8, r3
	smuadx	r8, r2, r3
	smuadx	r7, r7, r3
	smladx	r7, r2, r10, r7
	ldr	r2, [sp, #L]
	ldr	r3, [sp, #L + 4]
	ldr.w	r10, [sp, #L + 8]
	add	r2, r2, r8, lsl #1
	add	r3, r3, r9, lsl #1
	add	r10, r10, r7, lsl #1
	ldr.w	lr, [r0, #WAS + 12]
	ldr.w	r12, [r0, #WAS + 16]
	str.w	r8, [r0, #WAS + 12]
	str.w	r9, [r0, #WAS + 16]
	sub	r2, r2, lr
	sub	r3, r3, r12
	ldr.w	lr, [r0, #WAS + 20]
	str	r7, [r0, #WAS + 20]
	sub	r10, r10, lr
	ldr	r7, [r0, #WAS]
	ldr.w	r8, [r0, #WAS + 4]
	ldr.w	r9, [r0, #WAS + 8]
	str	r4, [r0, #WAS]
	str	r5, [r0, #WAS + 4]
	str	r6, [r0, #WAS + 8]
	rsb	r7, r7, r4, lsl #1
	add	r7, r7, r2
	rsb	r8, r8, r5, lsl #1
	add	r8, r8, r7
	rsb	r9, r9, r6, lsl #1
	add	r9, r9, r3
	str	r2, [r0, #SUM]
	str	r3, [r0, #SUM + 4]
	str.w	r10, [r0, #SUM + 8]
	str	r7, [r0, #SUM + 12]
	str.w	r9, [r0, #SUM + 16]
	str.w	r8, [r0, #SUM + 20]
	@ the next group will take the place of the one that is the oldest now
	ldr	r2, [r0, #BYTES]
	ldr	r3, [r0, #RING]
	sub	lr, r1, r2
	add	r3, r3, r2
	add	r4, lr, #72
	cmp	r4, r3
	it	eq
	subeq	r4, r4, r2
	str	r4, [r0, #OLD]
	@ the 16 sums of the last group's moves in the four steps, r1 to r4
	sub	r12, r1, #64
	sub	lr, lr, #64
	ldr	r1, [sp, #M]
	uxtb16	r2, r1, ror #8
	uxtb16	r3, r11
	orr	r2, r2, r3, lsl #8
	lsrs	r3, r1, #16
	orr	r3, r3, r2, lsl #16
	lsrs	r4, r2, #16
	orr	r4, r4, r11, lsl #16
	sadd8	r8, r1, r3
	ssub8	r9, r1, r3
	sadd8	r10, r2, r4
	ssub8	r11, r2, r4
	movs	r0, #0
	sadd8	r5, r9, r11
	ssub8	r5, r0, r5
	sadd8	r7, r8, r11
	ssub8	r7, r0, r7
	ssub8	r1, r10, r9
	sadd8	r2, r9, r10
	ssub8	r3, r10, r8
	ssub8	r4, r8, r11
	ssub8	r6, r9, r11
	sadd8	r0, r8, r10
	stmia.w	r12!, {r0-r7}
	stmia.w	lr!, {r0-r7}
	movs	r1, #0
	ssub8	r7, r1, r0
	ssub8	r5, r1, r2
	sadd8	r0, r8, r11
	ssub8	r1, r11, r9
	sadd8	r2, r9, r11
	ssub8	r3, r11, r8
	ssub8	r4, r8, r10
	ssub8	r6, r9, r10
	stmia.w	r12, {r0-r7}
	stmia.w	lr, {r0-r7}
	ldr	r0, [sp, #F]
	ldr	r1, [sp, #R]
	ldr	r2, [sp, #GROUPS]
	adds	r1, r1, #16
	str	r1, [sp, #R]
	subs	r2, r2, #1
	str	r2, [sp, #GROUPS]
	bne.w	group
	add	sp, sp, #FRAME
	pop	{r4-r11, pc}

others:
	bhi.w	3f
	steps	1
	b.w	store
3:	steps	2
	b.w	store

zeros:	@ a step without a direction: half of the way for each of the two there could be; or there is something in more[]
	mov	r3, r2
	cmp	r4, #0
	it	eq
	orreq	r3, r3, #1
	cmp	r5, #0
	it	eq
	orreq	r3, r3, #2
	cmp	r6, #0
	it	eq
	orreq	r3, r3, #4
	cmp	r7, #0
	it	eq
	orreq	r3, r3, #8
	str	r3, [sp, #Z]
	usat	r3, #1, r4
	orr	r4, r3, r4, asr #31
	usat	r3, #1, r5
	orr	r5, r3, r5, asr #31
	usat	r3, #1, r6
	orr	r6, r3, r6, asr #31
	before
	ldr	r3, [r0, #MORE]
	ldr.w	r11, [r0, #MORE + 4]
	ldr.w	r12, [r0, #MORE + 8]
	add	r5, r5, r3
	add	r6, r6, r11
	add	r7, r7, r12
	ldr.w	lr, [sp, #Z]
	add	lr, r1, lr, lsl #2
	ldr	r3, [r0, #16]
	ldr.w	r12, [r0, #20]
	ldr	r0, [r0, #12]
	subs	r1, r1, r3
	subs	r2, r2, r3
	sub	lr, lr, r3
	bx	r12

	.thumb_func
other_turn:
	units	8, 1
	add	lr, lr, #72 * 8
	ldr	r3, [sp, #E]
	cmp	r0, r3
	bne.w	other_turn
	unit	r8, r9, r10, 0, 1, 1
	b.w	last
	.size	learn, . - learn
)");

/* A tap can go beyond its 16 bits, and is at the other end then. learn() has that right for the later groups, but not for the later
 * samples of the same group: there 65536 times a sample is missing. It is rare, so the taps are only looked through before each
 * block, and those that could go so far, as they are close to the end, before each group. */
#define REACH 32 /* how far a tap can go in a group of steps, but the last four */

static void beyond(struct filter *f, uint32_t i, const int32_t *r)
{
	int tap = f->tap[i];
	if (tap <= 32767 - REACH && tap >= REACH - 32768)
		return;
	for (uint32_t j = 0; j < 3; j++) {
		uint32_t at = i + j;
		const struct past *p = f->old + at / 4;
		uint32_t w = at < f->size - 4 ? (uint32_t)__shsub8((int32_t)p->moves[0], (int32_t)p->moves[1]) : f->moves;
		int move = (int8_t)(w >> (at & 1) * 16 >> (at & 2) * 4) * (i < f->size - 8 ? 1 : 2);
		int to = tap + ((r[j] > 0) - (r[j] < 0)) * move;
		tap = (int16_t)to;
		for (uint32_t k = j; k < 3 && to != tap; k++) {
			at = i + k + 1;
			f->more[k] += (uint32_t)(tap - to) * (uint32_t)((const int16_t *)f->old[at / 4].x)[at & 3];
			f->calm = 0;
		}
	}
}
#endif

/* n samples, and up to three more behind them, which do no harm */
FAST static void filter(struct filter *f, int32_t *r, uint32_t n)
{
#ifndef __ARM_FEATURE_DSP
	plainly(f, r, n);
#else
	uint8_t near[256];
	uint32_t large = 0, nears = 0, most = f->size - 4;
	n = (n + 3) / 4;
	for (const uint32_t *p = (const uint32_t *)f->tap, *end = p + most / 2; p < end; p += 2)
		large |= (p[0] ^ p[0] << 1) | (p[1] ^ p[1] << 1);
	if (!(large & 0x80008000)) { /* all are within half of the 16 bits, as nearly always */
		learn(f, r, n);
		return;
	}
	for (uint32_t i = 0; i < most; i++)
		if (f->tap[i] > 32767 - (int)(REACH * n) || f->tap[i] < (int)(REACH * n) - 32768)
			near[nears++] = (uint8_t)i;
	for (; n--; r += 4) {
		for (uint32_t i = 0; i < nears; i++)
			beyond(f, near[i], r);
		learn(f, r, 1);
		memset(f->more, 0, sizeof(f->more));
		f->calm = 1;
	}
#endif
}

/* The taps and what they have met are at `tap` and `ring`, and there is room for one more group before and behind `ring`. */
static void filter_new(struct filter *f, uint32_t size, uint32_t shift, int16_t *tap, struct past *ring)
{
	f->size = size;
	f->shift = shift;
	f->tap = tap;
	f->ring = ring;
#ifdef __ARM_FEATURE_DSP
	uint32_t first = -(size / 4 - 2) % 16;
	f->scale = 1u << (32 - shift);
	f->bytes = size / 4 * sizeof(*ring);
	f->end = tap + size - 8;
	for (int i = 0; i < 2; i++, first %= 8) {
		f->loop[i].tap = tap - 4 * first;
		f->loop[i].ahead = first * sizeof(*ring);
		f->loop[i].way = i ? other_turn + first * OTHER_UNIT : turn + first * UNIT;
	}
#endif
}

static void filter_start(struct filter *f)
{
	memset(f->tap, 0, f->size * sizeof(*f->tap));
	memset(f->ring, 0, f->size / 4 * 2 * sizeof(*f->ring));
	memset(f->sum, 0, sizeof(f->sum) + sizeof(f->was) + sizeof(f->more));
	f->old = f->ring;
	f->average = f->moves = 0;
	f->calm = 1;
}

/* ---------- what is remembered ---------- */

struct side {        /* a channel in the last step */
	int32_t tap[9];  /* for its own last sample and three differences, for the other channel's and four */
	int32_t past[5]; /* the last four differences from one sample to the next, and the last sample */
	int32_t out;     /* the sample as it is played: it still has a part of the one before */
};

/* Versions 5.01 to 8.51 added up 24-bit samples in 64 bits, all others in 32, and the file does not say which. When it makes a
 * difference in a frame, both ways are followed until one of them leads out of the 24 bits, or to the right checksum. */
struct way { struct side side[2]; uint32_t crc; };
enum { SAME, BOTH, ONE, KNOWN }; /* no difference in this frame so far; followed both; one is given up; it is known for good */

struct coder { const uint8_t *in; uint32_t low, range; };

static struct {
	uint32_t table, junk, zero, end; /* in the file: the frames' places, what they are counted from, the first frame, the end */
	uint32_t frames, per, final;     /* how many, samples in each, and in the last one */
	uint32_t places;     /* in the table, for so many of the frames */
	uint32_t version, bits, filters;
	uint32_t most;       /* samples that may be unpacked without being heard */
	uint32_t blocks;     /* that one call may take */
	uint32_t frame, size, done; /* the frame being unpacked: its number, samples (0 = none open), and how many of them are done */
	uint32_t want, got;  /* the block: samples (0 = none open), and how many of its numbers are there */
	uint32_t skip, made; /* samples not to be heard, and those in the piece being filled */
	uint32_t goal, cut;  /* the frame to go to, and what is to be skipped of it */
	int look;            /* the way there is to be read from the table; 2 = without one all stays as it is */
	uint32_t check;      /* the frame's checksum */
	uint32_t channels;   /* in the frame: 0 = silence, 1 = the same on both sides */
	int ways, wide;      /* what is known of the sums; the way that is heard has 64 bits */
	uint32_t mean[2], k[2]; /* how large the numbers are: 16 times their average, and its power of two */
	uint32_t at, next;   /* where song_in[song.at] is, from the first frame on; and the coder, from there on */
	uint32_t from;       /* where the frame begins */
	struct coder c;
	struct way way[2];   /* 32 and 64 bits */
	struct filter filter[2][2];
} a;

static struct more {
	int32_t x[2][BLOCK];   /* the block: first what the range coder gives, then what the filters make of it */
	uint32_t crc[256];
	int16_t tap[2 * (256 + 32)];
	struct past small[2 * 2 * 32 / 4 + 2];
} *const m = (struct more *)codec_more;
_Static_assert(sizeof(struct more) <= CODEC_MORE, "size");
_Static_assert((2 * 2 * 256 / 4 + 2) * sizeof(struct past) <= CODEC_MEM, "size");
static struct past *idle; /* no filter of this song's level needs codec_mem from there on */

/* ---------- numbers ---------- */

/* The bytes of the file come in groups of four, the last one first; turned round they are as they shall be read. The coder is one bit
 * behind the bytes: in is the one that has the next bit as its last one. */
INLINE void refill(struct coder *c) /* so that range is above 1 << 23 */
{
	uint32_t next, n = ((uint32_t)__builtin_clz(c->range - 1) - 1) & 24; /* bits: 0, 8, 16 or 24 */
	__builtin_memcpy(&next, c->in, 4); /* one instruction, not a call */
	c->low = c->low << n | (__builtin_bswap32(next) & 0x1ffffff) >> (25 - n);
	c->range <<= n;
	c->in += n / 8;
}

INLINE uint32_t part(struct coder *c, uint32_t size) /* the range falls into parts of that size: which one it is */
{
	uint32_t n = c->low / size;
	c->low -= n * size;
	c->range = size;
	return n;
}

static uint32_t bits(struct coder *c, uint32_t n)
{
	refill(c);
	return part(c, c->range >> n);
}

/* How often each number of whole steps comes, of 65536: up to version 3.98, and since. All above, up to 63, come once. */
#define COMMON 21
static const uint16_t often[2][COMMON] = {
	{ 14824, 13400, 11124, 8507, 6139, 4177, 2755, 1756, 1104, 677, 415, 248, 150, 89, 54, 31, 19, 11, 7, 4, 2 },
	{ 19578, 16582, 12257, 7906, 4576, 2366, 1170, 536, 261, 119, 65, 31, 19, 10, 6, 3, 3, 2, 1, 1, 1 },
};

/* What is rare stands apart, or the rest would not find enough registers. This is for n steps or more; `range` is one of 65536 parts. */
static __attribute__((noinline)) uint32_t many(struct coder *c, uint32_t n, int new, int *bad)
{
	uint32_t one = c->range, size;
	for (; n < COMMON; n++) {
		size = one * often[new][n];
		if (c->low < size) {
			c->range = size;
			return n;
		}
		c->low -= size;
	}
	n += part(c, one);
	if (n > 63)
		*bad = 1;
	if (n == 63 && new) {
		n = bits(c, 16) << 16;
		n |= bits(c, 16);
	}
	return n;
}

/* More than 16 bits, the lower ones first */
static __attribute__((noinline)) uint32_t more_bits(struct coder *c, uint32_t n)
{
	uint32_t v = bits(c, 16);
	return v | bits(c, n - 16) << 16;
}

INLINE uint32_t steps(struct coder *c, int new, int *bad)
{
	refill(c);
	uint32_t one = c->range >> 16, low = c->low, n = 0, size;
	/* the first ones are nearly all: without a loop */
	if (low < (size = one * often[new][0])) goto found;
	low -= size; n++;
	if (low < (size = one * often[new][1])) goto found;
	low -= size; n++;
	if (low < (size = one * often[new][2])) goto found;
	low -= size; n++;
	if (low < (size = one * often[new][3])) goto found;
	low -= size; n++;
	if (low < (size = one * often[new][4])) goto found;
	low -= size; n++;
	struct coder apart = { c->in, low, one }; /* a copy, as `c` itself has no place in memory */
	n = many(&apart, n, new, bad);
	*c = apart;
	return n;
found:
	c->low = low;
	c->range = size;
	return n;
}

INLINE int32_t number(struct coder *c, uint32_t *average, int *bad) /* since version 3.99 */
{
	uint32_t mean = *average, step = mean >> 5, n = steps(c, 1, bad), v = 0;
	if (c->range <= 1u << 23)
		refill(c);
	if (__builtin_expect(mean - 32 < (1u << 21) - 32, 1)) {
		v = part(c, c->range / step);
	} else if (step) { /* 65536 or more: in two parts */
		uint32_t low = 16 - (uint32_t)__builtin_clz(step);
		v = part(c, c->range / ((step >> low) + 1)) << low;
		if (c->range <= 1u << 23)
			refill(c);
		v += part(c, c->range >> low);
	} else {
		step = 1;
	}
	v += n * step + 1;
	uint32_t half = v >> 1;
	*average = mean + half - ((mean + 16) >> 5);
	return (int32_t)(v & 1 ? -half : half);
}

INLINE int32_t old_number(struct coder *c, uint32_t *average, uint32_t *power, int *bad)
{
	uint32_t mean = *average, k = *power, low = k - 1, n = steps(c, 0, bad), v = 0; /* low: bits beside the steps */
	if (n == 63) {
		struct coder apart = *c;
		low = bits(&apart, 5);
		*c = apart;
		n = 0;
	}
	if (c->range <= 1u << 23)
		refill(c);
	if (__builtin_expect(low <= 16, 1)) {
		v = part(c, c->range >> low);
	} else if (low < 32) {
		struct coder apart = *c;
		v = more_bits(&apart, low);
		*c = apart;
	} else { /* k is 0 */
		low = 0;
	}
	v += (n << low) + 1;
	uint32_t half = v >> 1;
	*average = mean += half - ((mean + 16) >> 5);
	uint32_t size = mean >> (k + 4); /* 1 as long as the power fits */
	if (size != 1)
		*power = size ? k + (k < 24) : k - (k > 0);
	return (int32_t)(v & 1 ? -half : half);
}

/* Numbers from x on, up to `end` or as long as they begin before `limit`. Returns where they end. */
FAST static int32_t *numbers(struct coder *coder, const uint8_t *limit, int32_t *x, const int32_t *end, int *bad)
{
	struct coder c = *coder;
	uint32_t mean = a.mean[0], mean2 = a.mean[1], k = a.k[0], k2 = a.k[1], two = a.channels > 1;
	if (a.version >= 3990 && two) {
		for (; x < end && c.in < limit; x++) {
			x[0] = number(&c, &mean, bad);
			x[BLOCK] = number(&c, &mean2, bad);
		}
	} else if (a.version >= 3990) {
		for (; x < end && c.in < limit; x++)
			x[0] = number(&c, &mean, bad);
	} else {
		for (; x < end && c.in < limit; x++) {
			x[0] = old_number(&c, &mean, &k, bad);
			if (two)
				x[BLOCK] = old_number(&c, &mean2, &k2, bad);
		}
	}
	a.mean[0] = mean;
	a.mean[1] = mean2;
	a.k[0] = k;
	a.k[1] = k2;
	*coder = c;
	return x;
}

/* The coder is at that byte now. At least one of them stays, or there would be no more calls. */
static void used(uint32_t at)
{
	uint32_t n = (at - 1) & ~3u;
	if (n >= song.fill)
		n = (song.fill - 1) & ~3u;
	song_used(n);
	a.at += n;
	a.next = at - n;
}

/* The numbers of the block: 1 = done, 0 = not all of them are in memory, -1 = damaged */
FAST static int unpack(void)
{
	uint32_t words[64 + 8], over = song.pos >= song.end, end = song.fill, at = a.next;
	int bad = 0;
	end = over ? end + AHEAD : end > 2 * AHEAD ? end - 2 * AHEAD : 0; /* the last numbers may need no more bytes than there are */
	while (a.got < a.want && at < end) {
		uint32_t from = (at - 1) & ~3u, stop = end < from + 256 ? end : from + 256;
		const uint8_t *in = song_in + song.at + from;
		for (uint32_t *to = words, *last = words + (stop - from) / 4 + 8; to < last; in += 4) {
			uint32_t w;
			__builtin_memcpy(&w, in, 4);
			*to++ = __builtin_bswap32(w);
		}
		a.c.in = (const uint8_t *)words + (at - 1 - from);
		a.got = (uint32_t)(numbers(&a.c, (const uint8_t *)words + (stop - 1 - from), m->x[0] + a.got, m->x[0] + a.want, &bad) - m->x[0]);
		if (a.got == a.want && a.done + a.want == a.size)
			refill(&a.c); /* now it is where the next frame begins */
		at = from + (uint32_t)(a.c.in - (const uint8_t *)words) + 1;
	}
	bad |= over && at > song.fill;
	used(at);
	return bad ? -1 : a.got == a.want;
}

/* ---------- the last step ---------- */

/* What the filters have left of a sample is guessed from the last samples of both channels: from the last one and from the
 * differences between those before it. Then each of the taps goes one up or down, as the signs say. The signs of four differences
 * are the digits of one number to the base of 256, the last difference being the last digit: they move on with one instruction, and
 * with three more they are multiplied with another sign, and bytes. */

INLINE uint32_t bytes(uint32_t signs, int32_t by) { return (signs * (uint32_t)by + 0x80808080) ^ 0x80808080; }

struct row { int32_t *at; uint32_t signs; int32_t last; }; /* a channel's last sample, behind the differences; their signs, and its own */

INLINE void row_on(struct row *r, int32_t v, int32_t old)
{
	int32_t *at = r->at, apart = (int32_t)((uint32_t)v - (uint32_t)*at);
	at[0] = apart;
	at[1] = v;
	r->at++;
	r->signs = (r->signs << 8) + (uint32_t)(sign(apart) | old); /* up to version 3.94 nothing had the sign of more than nothing */
	r->last = sign(v) | old;
}

INLINE struct row row(const struct side *s, int32_t *at, int32_t old)
{
	struct row r = { at + 4, 0, sign(s->past[4]) | old };
	for (int i = 0; i < 4; i++)
		r.signs = (r.signs << 8) + (uint32_t)(sign(at[i] = s->past[i]) | old);
	at[4] = s->past[4];
	return r;
}

INLINE int64_t four(int32_t *tap, const int32_t *x, int32_t first, uint32_t signs, int32_t by)
{
	int32_t k = tap[0], l = tap[1], m = tap[2], n = tap[3];
	int64_t sum = (int64_t)k * first + (int64_t)l * x[-1] + (int64_t)m * x[-2] + (int64_t)n * x[-3];
	signs = bytes(signs, by);
	tap[0] = add_byte(k, signs, 0);
	tap[1] = add_byte(l, signs, 1);
	tap[2] = add_byte(m, signs, 2);
	tap[3] = add_byte(n, signs, 3);
	STORED;
	return sum;
}

/* A sample of which r is left. first: which kind of sum fits better where they differ for the first time, 1 = 32 bits, 2 = 64 */
INLINE int32_t sample(struct side *s, const struct row *own, const struct row *other, int32_t r, int wide, int shift, int *first)
{
	int32_t by = sign(r);
	int64_t sum = four(s->tap, own->at, *own->at, (own->signs << 8) + (uint32_t)own->last, by), more = 0;
	if (other) {
		int32_t tap = s->tap[4];
		s->tap[4] = tap + by * other->last;
		more = (int64_t)tap * *other->at + four(s->tap + 5, other->at - 1, other->at[-1], other->signs, by);
	}
	int32_t guess = (int32_t)((uint32_t)sum + (uint32_t)((int32_t)more >> 1)) >> shift, large = (int32_t)((sum + (more >> 1)) >> shift);
	if (guess != large && !*first)
		*first = sign(r) * (int64_t)r * 2 < sign(large - guess) * ((int64_t)large - guess) ? 2 : 1;
	return (int32_t)((uint32_t)r + (uint32_t)(wide ? large : guess));
}

/* The checksum with one byte or two more, which it holds already */
INLINE uint32_t one_byte(uint32_t crc, const uint32_t *table) { return table[crc & 0xff] ^ crc >> 8; }
INLINE uint32_t two_bytes(uint32_t crc, const uint32_t *table) { return one_byte(one_byte(crc, table), table); }

/* n samples of all kinds of files */
FAST static int carefully(struct way *w, int32_t (*to)[BLOCK], uint32_t n, int wide)
{
	int32_t space[2][BLOCK + 5];
	struct side *s = w->side;
	int old = a.version < 3950, first = 0;
	if (a.channels == 2 && !old) {
		struct row y = row(s, space[0], 0), x = row(s + 1, space[1], 0);
		for (uint32_t i = 0; i < n; i++) {
			row_on(&y, to[0][i] = sample(s, &y, &x, m->x[0][i], wide, 10, &first), 0);
			row_on(&x, to[1][i] = sample(s + 1, &x, &y, m->x[1][i], wide, 10, &first), 0);
		}
	} else {
		for (uint32_t c = 0; c < a.channels; c++) {
			struct row y = row(s + c, space[c], old);
			for (uint32_t i = 0; i < n; i++)
				row_on(&y, to[c][i] = sample(s + c, &y, NULL, m->x[c][i], wide, old ? 9 : 10, &first), old);
		}
	}
	for (uint32_t c = 0; c < a.channels; c++)
		memcpy(s[c].past, space[c] + n, sizeof(s[c].past));
	return first;
}

#ifdef __ARM_FEATURE_DSP
/* The same for two channels, and in little more than half the time: with pairs of taps, and pairs of differences that are two places
 * apart. So a pair that was made for one sample is right for the next one as well, with the other two taps. That needs taps and
 * differences of 16 bits. Samples of 16 bits have such nearly always; with 24 bits each number is two, 65536 * high + low. */
#define ROW (BLOCK + 4)
struct quick {
	uint32_t tap[2][5]; /* of a channel: 0 and 2, 1 and 3, 5 and 7, 6 and 8, 4 */
	uint32_t last[2];   /* 40: the samples before the block; with 24 bits low and high */
	uint32_t signs[2];  /* 48: of the differences */
	uint32_t pairs[2][ROW], made[2][ROW], high[2][ROW]; /* 56: the differences, two of them before the block; the samples, one before it */
};
enum { SMALL, DEEP, EXACT }; /* 16 bits; 24 bits; and with sums of 64 bits, Q set if 32 bits had not been enough for one of them */
extern void quick(struct quick *q, const int32_t *r, uint32_t n, uint32_t kind);
_Static_assert(ROW == 196, "the number in the assembler text");
__asm__(R"(
	.syntax	unified
	.text
	.align	2
	.set	ROW, 4 * 196		@ from a channel's pairs, samples or high halves to the other one's
	.set	MADE, 2 * ROW
	.set	HIGH, 4 * ROW
	.set	NUMBERS, 4 * 192	@ and from its numbers
at	.req	r0			@ where the pair of this sample will be
in	.req	r1			@ the number for it
last0	.req	r2
last1	.req	r3
lasts	.req	r4			@ signs of these two
signs0	.req	r5
signs1	.req	r6
x80	.req	r7			@ 0x80808080
by	.req	r8
sum	.req	r9
t	.req	r10
u	.req	r11
x	.req	r12
y	.req	lr

	.macro	sign to of kind
	.if	\kind == 2			@ without touching Q
	rsb	\to, \of, #0
	lsr	\to, \to, #31
	.else
	usat	\to, #1, \of
	.endif
	orr	\to, \to, \of, asr #31
	.endm

	.macro	moved signs to			@ the taps t and u, stored
	mla	y, \signs, by, x80
	eor	y, y, x80
	sxtab16	t, t, y
	sxtab16	u, u, y, ror #8
	str	t, [sp, #\to]
	str	u, [sp, #\to + 4]
	.endm

@ A sample. tap: where the channel's taps are. own, more: its pairs, and the other channel's up to its last sample
	.macro	one kind tap own more number last signs half others_last others_signs others_half
	ldr	sum, [in, #\number]
	ldr	t, [sp, #\tap + 8]
	ldr	u, [sp, #\tap + 12]
	ldr	x, [at, #\more]
	ldr	y, [at, #\more - 4]
	sign	by, sum, \kind
	smuad	sum, t, x
	smlad	sum, u, y, sum
	.if	\kind
	ldr	x, [at, #\more + HIGH]
	ldr	y, [at, #\more + HIGH - 4]
	smuad	x, t, x
	smlad	x, u, y, x
	.endif
	moved	\others_signs, \tap + 8
	ldr	t, [sp, #\tap + 16]
	smlabb	sum, t, \others_last, sum
	.if	\kind
	smlabt	x, t, \others_last, x
	.endif
	smlab\others_half	t, by, lasts, t
	str	t, [sp, #\tap + 16]

	.if	\kind == 2			@ half of the other channel's sum, and then what the own ones add
	add	y, x, sum, asr #16
	ssat	y, #16, y
	asrs	x, x, #1
	asr	sum, sum, #1
	it	cs
	addcs	sum, sum, #0x8000
	ldr	t, [sp, #\tap]
	ldr	u, [sp, #\tap + 4]
	ldr	y, [at, #\own - 4]
	smlad	sum, u, y, sum
	ldr	y, [at, #\own - 8]
	smlatb	sum, t, y, sum
	ldr	y, [at, #\own + HIGH - 4]
	smlad	x, u, y, x
	ldr	y, [at, #\own + HIGH - 8]
	smlatb	x, t, y, x
	smlabt	x, t, \last, x
	.else
	.if	\kind
	add	sum, sum, x, lsl #16
	.endif
	asr	sum, sum, #1
	ldr	t, [sp, #\tap]
	ldr	u, [sp, #\tap + 4]
	ldr	x, [at, #\own - 4]
	ldr	y, [at, #\own - 8]
	smlad	sum, u, x, sum
	smlatb	sum, t, y, sum
	.if	\kind
	ldr	x, [at, #\own + HIGH - 4]
	ldr	y, [at, #\own + HIGH - 8]
	smuad	x, u, x
	smlatb	x, t, y, x
	smlabt	x, t, \last, x
	.endif
	.endif
	smlabb	sum, t, \last, sum
	lsl	\signs, \signs, #8
	.ifc	\half, b
	sxtah	y, \signs, lasts
	.else
	sxtah	y, \signs, lasts, ror #16
	.endif
	moved	y, \tap

	ldr	u, [in, #\number]
	.if	\kind == 2
	asr	sum, sum, #10
	add	sum, sum, x, lsl #6
	ssat	y, #22, sum
	add	u, u, sum
	.else
	.if	\kind
	add	sum, sum, x, lsl #16
	.endif
	add	u, u, sum, asr #10
	.endif
	.if	\kind
	ldr	y, [at, #\own + MADE - 4]
	sub	sum, u, y
	add	y, u, #0x8000
	pkhbt	\last, u, y
	add	y, sum, #0x8000
	asr	y, y, #16
	strh	y, [at, #\own + HIGH]
	strh	y, [at, #\own + HIGH + 10]
	.else
	sub	sum, u, \last
	mov	\last, u
	.endif
	str	u, [at, #\own + MADE]
	strh	sum, [at, #\own]
	strh	sum, [at, #\own + 10]
	sign	t, sum, \kind
	add	\signs, \signs, t
	sign	t, u, \kind
	.ifc	\half, b
	pkhtb	lasts, lasts, t
	.else
	pkhbt	lasts, lasts, t, lsl #16
	.endif
	.endm

	.macro	all kind
1:	one	\kind, 0, 0, ROW - 4, 0, last0, signs0, b, last1, signs1, t
	one	\kind, 20, ROW, 0, NUMBERS, last1, signs1, t, last0, signs0, b
	ldr	t, [sp, #40]
	add	at, at, #4
	add	in, in, #4
	cmp	in, t
	bne.w	1b
	.endm

	.thumb_func
	.type	quick, %function
quick:
	push	{r0, r4-r11, lr}
	add	r2, r1, r2, lsl #2
	push	{r2}
	sub	sp, sp, #40
	cmp	r3, #1
	ldm	r0!, {r3-r12}
	stm	sp, {r3-r12}
	ldm	r0!, {last0, last1, signs0, signs1}
	add	at, at, #8
	mov	x80, #0x80808080
	ldr	x, [at, #MADE - 4]
	ldr	y, [at, #MADE + ROW - 4]
	sign	lasts, x, 2
	sign	t, y, 2
	pkhbt	lasts, lasts, t, lsl #16
	beq.w	2f
	bhi.w	3f
	all	0
done:	ldr	r0, [sp, #44]
	ldm	sp, {r3-r12}
	stm	r0, {r3-r12}
	add	sp, sp, #48
	pop	{r4-r11, pc}
2:	all	1
	b.w	done
3:	all	2
	b.w	done
	.size	quick, . - quick
	.unreq	at
	.unreq	in
	.unreq	last0
	.unreq	last1
	.unreq	lasts
	.unreq	signs0
	.unreq	signs1
	.unreq	x80
	.unreq	by
	.unreq	sum
	.unreq	t
	.unreq	u
	.unreq	x
	.unreq	y
)");

/* n samples as they are played, and their checksum. 0 = one has more bits than it may have, or a difference had no room */
INLINE int played(struct way *w, const uint32_t *made, int16_t *to, uint32_t n, int deep)
{
	int32_t y = w->side[0].out, x = w->side[1].out;
	uint32_t crc = w->crc, bad = 0, both;
	const uint32_t *table = m->crc;
	__asm__("" : "+r"(table)); /* or it is reckoned anew for every byte */
	(void)__ssat(w->side[0].past[4], 15); /* beyond that a difference could need more than 16 bits */
	(void)__ssat(w->side[1].past[4], 15);
	for (const uint32_t *end = made + n; made < end; made++, to += 2) {
		if (!deep) {
			(void)__ssat((int32_t)made[0], 15);
			(void)__ssat((int32_t)made[ROW], 15);
		}
		y = (int32_t)(made[0] + (uint32_t)fade(y));
		x = (int32_t)(made[ROW] + (uint32_t)fade(x));
		uint32_t l = (uint32_t)x - (uint32_t)(y / 2), r = l + (uint32_t)y;
		if (deep) {
			bad |= (l + 0x800000) | (r + 0x800000);
			crc = two_bytes(two_bytes(crc ^ (l & 0xffffff) ^ r << 24, table), table);
			crc = two_bytes(crc ^ r << 8 >> 16, table);
			both = pair(__ssat((int32_t)(l + 128) >> 8, 16), __ssat((int32_t)(r + 128) >> 8, 16));
		} else {
			both = pair(__ssat((int32_t)l, 16), __ssat((int32_t)r, 16));
			crc = two_bytes(two_bytes(crc ^ both, table), table);
		}
		*(uint32_t *)to = both;
	}
	if (deep ? bad >> 24 : (uint32_t)__saturation_occurred())
		return 0;
	w->crc = crc;
	w->side[0].out = y;
	w->side[1].out = x;
	return 1;
}

/* On their own, as together they would not find enough registers. The compiler minds Q only in a function that names it. */
FAST static __attribute__((noinline)) int small(struct way *w, const uint32_t *made, int16_t *to, uint32_t n)
{
	__set_saturation_occurred(0);
	return played(w, made, to, n, 0);
}

FAST static __attribute__((noinline)) int deep(struct way *w, const uint32_t *made, int16_t *to, uint32_t n)
{
	return played(w, made, to, n, 1);
}

/* The block's samples. 0 = it is of another kind, or something had no room, or the file is damaged: nothing is done yet */
FAST static int quickly(int16_t *to, uint32_t n)
{
	static const uint8_t place[9] = { 0, 2, 1, 3, 5, 7, 6, 8, 4 };
	struct quick q;
	struct way *w = &a.way[a.wide];
	uint32_t kind = a.bits == 16 ? SMALL : a.wide || a.ways == SAME ? EXACT : DEEP;
	int limit = (kind == EXACT ? 4096 : 32768) - BLOCK; /* a tap goes one up or down with each sample */
	if (a.bits == 8 || a.channels != 2 || a.version < 3950 || a.ways == BOTH)
		return 0;
	for (int c = 0; c < 2; c++) {
		const int32_t *tap = w->side[c].tap, *past = w->side[c].past;
		q.signs[c] = 0;
		for (int i = 0; i < 9; i++) {
			int32_t v = tap[place[i]];
			if (v >= limit || v < -limit)
				return 0;
			((int16_t *)q.tap[c])[i] = (int16_t)v;
		}
		for (int i = 0; i < 4; i++) {
			int32_t old = past[i], new = i < 2 ? past[i + 2] : 0;
			if (kind == SMALL && old != (int16_t)old)
				return 0;
			q.pairs[c][i] = pair(new, old);
			q.high[c][i] = pair(high(new), high(old));
			q.signs[c] = (q.signs[c] << 8) + (uint32_t)sign(old);
		}
		q.made[c][1] = (uint32_t)past[4];
		q.last[c] = kind == SMALL ? (uint32_t)past[4] : pair(past[4], high(past[4]));
	}
	__set_saturation_occurred(0);
	quick(&q, m->x[0], n, kind);
	if (a.ways == SAME && __saturation_occurred())
		return 0;
	if (!(kind == SMALL ? small : deep)(w, q.made[0] + 2, to, n))
		return 0;
	for (int c = 0; c < 2; c++) {
		int32_t *tap = w->side[c].tap, *past = w->side[c].past;
		for (int i = 0; i < 9; i++)
			tap[place[i]] = ((int16_t *)q.tap[c])[i];
		for (int i = 0; i < 4; i++)
			past[i] = (int32_t)((uint32_t)((int32_t)q.pairs[c][n + i] >> 16) + (kind == SMALL ? 0 : q.high[c][n + i] & 0xffff0000));
		past[4] = (int32_t)q.made[c][n + 1];
	}
	return 1;
}
#else
static int quickly(int16_t *to, uint32_t n) { (void)to; (void)n; return 0; }
#endif

/* n samples as they are played, from v, and their checksum. 0 = one has more bits than it may have */
FAST static int output(struct way *w, int32_t (*v)[BLOCK], int16_t *to, uint32_t n)
{
	uint32_t bad = 0, crc = w->crc, bits = a.bits, half = 1u << (bits - 1), two = a.channels == 2, sides = song.channels;
	uint32_t last = two && a.version >= 3950; /* which channel is the difference, or the only one: it came first up to version 3.94 */
	int32_t x = w->side[last].out, y = w->side[!last].out;
	const int32_t *xs = v[last], *ys = v[!last];
	for (uint32_t i = 0; i < n; i++) {
		x = (int32_t)((uint32_t)xs[i] + (uint32_t)fade(x));
		if (two)
			y = (int32_t)((uint32_t)ys[i] + (uint32_t)fade(y));
		uint32_t l = (uint32_t)x - (uint32_t)(y / 2), r = l + (uint32_t)y;
		for (uint32_t c = 0; c < sides; c++, l = r) {
			bad |= l + half;
			if (bits == 8) {
				crc = one_byte(crc ^ ((l + 128) & 0xff), m->crc);
				*to++ = (int16_t)(l << 8);
				continue;
			}
			crc = two_bytes(crc ^ (l & 0xffff), m->crc);
			if (bits == 24)
				crc = one_byte(crc ^ (l >> 16 & 0xff), m->crc);
			*to++ = (int16_t)(bits == 16 ? (int32_t)l : (int32_t)l >= 0x7fff80 ? 32767 : ((int32_t)l + 128) >> 8);
		}
	}
	w->crc = crc;
	w->side[last].out = x;
	w->side[!last].out = y;
	return !(bad >> (bits - 1) >> 1);
}

/* The block's samples. 0 = damaged */
static int samples(int16_t *to, uint32_t n)
{
	int32_t v[2][BLOCK];
	struct way *w = a.way;
	if (!a.channels) {
		memset(v, 0, sizeof(v));
		return output(w, v, to, n);
	}
	if (a.ways >= ONE) {
		carefully(w + a.wide, v, n, a.wide);
		return output(w + a.wide, v, to, n);
	}
	if (a.ways == SAME)
		w[1] = w[0];
	int better = carefully(w, v, n, 0), good = output(w, v, to, n);
	if (a.ways == SAME) {
		if (!better)
			return good;
		a.wide = better == 2;
		a.ways = BOTH;
	}
	int16_t second[2 * BLOCK];
	carefully(w + 1, v, n, 1);
	if (output(w + 1, v, second, n) != good) { /* only one of them can be right */
		a.wide = !good;
		a.ways = ONE;
		good = 1;
	}
	if (a.wide)
		memcpy(to, second, n * song.channels * sizeof(*to));
	return good;
}

/* ---------- frames ---------- */

static void tell(void) /* the player what time it is: always exact, whatever was missing or skipped */
{
	song.base = 0;
	song.played = ((a.frame * a.per + a.done + a.skip) >> song.halved) - a.made;
}

/* 0 = not all there yet, -1 = the file ends here */
static int frame_open(void)
{
	static const int32_t start[4] = { 360, 317, -109, 98 };
	const uint8_t *in = song_in + song.at;
	uint32_t at = a.next, says = 0;
	if (song.fill < 2 * AHEAD && song.pos < song.end)
		return 0;
	if (song.fill < 2 * AHEAD - 8)
		memset(song_in + song.at + song.fill, 0, AHEAD);
	a.check = 0;
	for (int i = 0; i < 4; i++)
		a.check = a.check << 8 | in[at++ ^ 3];
	if (a.check >> 31)
		for (int i = 0; i < 4; i++)
			says = says << 8 | in[at++ ^ 3];
	if (at + 2 > song.fill)
		return -1;
	a.c = (struct coder){ NULL, in[(at + 1) ^ 3] >> 1, 1u << 7 };
	a.check &= 0x7fffffff;
	a.channels = song.channels == 1 ? !(says & 3) : (says & 3) == 3 ? 0 : says & 4 ? 1 : 2;
	a.from = a.at + a.next;
	used(at + (a.channels ? 2 : 5)); /* without a number the coder ends three bytes on */
	a.size = a.frame + 1 < a.frames ? a.per : a.final;
	if (a.ways != KNOWN)
		a.ways = a.wide = 0;
	memset(a.way, 0, sizeof(a.way));
	for (int i = 0; i < 2; i++) {
		a.mean[i] = 16384;
		a.k[i] = 10;
		for (int k = 0; k < 2; k++)
			memcpy(a.way[k].side[i].tap, start, sizeof(start));
		a.way[i].crc = 0xffffffff;
		for (uint32_t k = 0; k < a.filters; k++) {
			struct filter *f = &a.filter[i][k];
			filter_start(f);
			f->kind = a.version < 3980 ? OLD : NEW;
			f->half = 1u << (f->shift - 1);
		}
	}
	tell();
	return 1;
}

/* Goes on with the next frame: with what follows, or damaged, where the table says */
static void frame_end(int good)
{
	a.goal = ++a.frame;
	a.size = a.done = a.want = a.skip = a.cut = 0;
	a.look = !good && a.frame < a.frames;
	if (a.look) { /* this counts as passed over: by that the player asks for keys now and then, and gives up some time */
		song_used(song.fill);
		song.jump = 1; /* where to, ape_more() finds out */
	}
}

/* Is the frame's checksum right? */
static int frame_good(void)
{
	int good = ~a.way[a.wide].crc >> 1 == a.check;
	if (a.ways == BOTH && !good && ~a.way[!a.wide].crc >> 1 == a.check) {
		a.wide = !a.wide;
		good = 1;
	}
	if (good && a.ways != SAME)
		a.ways = KNOWN;
	return good;
}

/* The next block of the frame: 1 = in the piece, 0 = not all of it there yet, -1 = damaged */
static int block(int16_t *to)
{
	int ok;
	if (!a.want) {
		a.want = a.size - a.done < BLOCK ? a.size - a.done : BLOCK;
		a.got = 0;
	}
	uint32_t n = a.want;
	if (a.channels && (ok = unpack()) <= 0)
		return ok;
	for (uint32_t c = 0; c < a.channels; c++) {
		for (uint32_t i = n; i & 3; i++)
			m->x[c][i] = 0;
		for (struct filter *f = a.filter[c]; f < a.filter[c] + a.filters; f++) {
			if (a.wide) {
				f->kind = WIDE;
				f->half = 0;
			}
			filter(f, m->x[c], n);
		}
	}
	to += a.made * song.channels;
	if (!quickly(to, n) && !samples(to, n))
		return -1;
	uint32_t cut = a.skip < n ? a.skip : n;
	if (cut && cut < n)
		memmove(to, to + cut * song.channels, (n - cut) * song.channels * sizeof(*to));
	a.skip -= cut;
	a.made += halve(to, n - cut);
	a.done += n;
	a.want = 0;
	return 1;
}

static int ape_whole(void) { return !a.look && (song.fill >= 1024 || song.pos >= song.end); }

static int ape_frame(int16_t *to)
{
	int ok = 1;
	for (uint32_t i = 0; i < a.blocks && !a.look && a.made <= PIECE - BLOCK && a.frame < a.frames; i++) {
		if (!a.size && (ok = frame_open()) <= 0)
			break;
		if (!(ok = block(to)))
			break;
		if (ok < 0 || a.done == a.size)
			frame_end(ok > 0 && frame_good());
		ok = 1;
	}
	uint32_t n = a.made, over = ok < 0 || a.frame >= a.frames; /* the end of the song, whatever the file still has */
	if (over) {
		a.frame = a.frames;
		song_used(song.fill);
		song.jump = song.end = song.pos; /* what is being read just now is left out, too */
	} else if (n <= PIECE - BLOCK && !a.look) {
		return ok ? -1 : 0;
	}
	a.made = 0;
	return (int)n;
}

/* ---------- the file ---------- */

/* Goes to the frame a.goal, or the next one of which the table says something sensible */
static int ape_more(void)
{
	uint8_t b[4 * 16];
	UINT br;
	uint32_t at = 0, i = 0, n = a.goal < a.places ? a.places - a.goal : 0, least = a.look == 1 ? a.from : 0; /* never back after damage */
	if (!a.look)
		return 1;
	if (n > 16)
		n = 16;
	if (a.goal) { /* where the first one is, is known */
		if (n && (f_lseek(&song_file, a.table + 4 * a.goal) != FR_OK || f_read(&song_file, b, 4 * n, &br) != FR_OK))
			return 0;
		while (i < n && ((at = le32(b + 4 * i) - (a.zero - a.junk)) <= least || at >= a.end - a.zero))
			i++;
	}
	if (i < n || !a.goal) {
		a.frame = a.goal + i;
		a.skip = i ? 0 : a.cut;
		a.size = a.done = a.want = a.made = 0;
		a.at = at & ~3u;
		a.next = at & 3;
		song.jump = a.zero + a.at;
	} else if (a.look == 1) {
		a.frame = a.frames;
		song.jump = song.end;
	} else {
		song.jump = a.zero + a.at;
	}
	a.look = 0;
	return 1;
}

/* To the very sample, if unpacking the frame up to there does not take too long. Else to where a frame begins: the nearest one that is
 * not the wrong way; and if there is none, it stays where it is. */
static uint32_t ape_find(uint32_t t)
{
	uint32_t want = t * FILE_HZ, now = a.frame * a.per + a.done + a.skip, goal = want / a.per, cut = want % a.per;
	song.end = a.end;
	tell();
	halve_afresh();
	if (cut > a.most) {
		uint32_t from = want - cut, to = from + a.per;
		int nearer = goal + 1 < a.frames && to - want < cut;
		if (want < now ? nearer && to + 2 * FILE_HZ < now : song.samples && (nearer || from <= now))
			goal++;
		cut = 0;
	}
	if (goal < a.frames) {
		a.goal = goal;
		a.cut = cut;
		if (!a.look)
			a.look = 2;
	}
	return a.zero + a.at;
}

/* Title or artist from an old tag: Latin-1, filled up with spaces or zeros */
static void latin(char *to, int cap, const uint8_t *p)
{
	uint8_t text[2 * 30];
	uint32_t k = 0;
	int n = 30;
	while (n && (p[n - 1] == ' ' || !p[n - 1]))
		n--;
	for (int i = 0; i < n; i++) {
		if (p[i] >= 0x80)
			text[k++] = 0xc0 | p[i] >> 6;
		text[k++] = p[i] & (p[i] < 0x80 ? 0x7f : 0xbf);
	}
	tag_text(to, cap, text, k);
}

static int is(const uint8_t *key, const char *name)
{
	for (; *name; name++, key++)
		if ((*key | 32) != *name)
			return 0;
	return !*key;
}

/* The same from n items of an APE tag. What is long, as pictures are, is skipped. */
static void items(uint32_t at, uint32_t end, uint32_t n)
{
	static const char artist[] = "artist"; /* the linker puts bare text constants into the running system */
	uint32_t o = 0, have = 0;
	UINT br;
	for (n = n < 500 ? n : 500; n; n--) {
		if (o + 512 > have && at + have < end) {
			at += o;
			o = 0;
			if (f_lseek(&song_file, at) != FR_OK || f_read(&song_file, song_in, end - at < INBUF ? end - at : INBUF, &br) != FR_OK)
				return;
			have = br;
		}
		const uint8_t *key = song_in + o + 8;
		uint32_t k = o + 8, len;
		while (k < have && song_in[k])
			k++;
		if (++k > have || (len = le32(key - 8)) > end - at - k)
			return;
		uint32_t is_here = len < have - k ? len : have - k;
		if (is(key, "title"))
			tag_text(player_title, sizeof(player_title), song_in + k, is_here);
		else if (is(key, artist))
			tag_text(player_artist, sizeof(player_artist), song_in + k, is_here);
		o = k + len;
	}
}

/* The tags at the end of the file. Returns where they begin. */
static uint32_t tags(uint32_t end)
{
	const uint8_t *id3 = song_in + 32, *ape = song_in + 128; /* where they would be in the last 160 bytes */
	UINT br;
	for (int i = 0; i < 3 && end - a.zero > 160; i++) {
		if (f_lseek(&song_file, end - 160) != FR_OK || f_read(&song_file, song_in, 160, &br) != FR_OK)
			break;
		if (!memcmp(ape, "APETAGEX", 8)) {
			uint32_t len = le32(ape + 12), head = ape[23] & 0x80 ? 32 : 0;
			if (len < 32 || len > end - a.zero - head)
				break;
			end -= len;
			items(end, end + len - 32, le32(ape + 16));
			end -= head;
		} else if (!memcmp(id3, "TAG", 3)) {
			if (!player_title[0])
				latin(player_title, sizeof(player_title), id3 + 3);
			if (!player_artist[0])
				latin(player_artist, sizeof(player_artist), id3 + 33);
			end -= 128;
		} else {
			break;
		}
	}
	return end;
}

/* Memory and constants for the filters of that level, 0 to 3 */
static void filters(uint32_t level)
{
	static const uint16_t taps[4][2] = { { 0, 0 }, { 16, 0 }, { 64, 0 }, { 32, 256 } };
	static const uint8_t shift[4][2] = { { 0, 0 }, { 11, 0 }, { 11, 0 }, { 10, 13 } };
	int16_t *tap = m->tap;
	struct past *ring = (struct past *)codec_mem + 1, *small = m->small + 1;
	for (int c = 0; c < 2; c++)
		for (uint32_t i = 0; i < 2 && taps[level][i]; i++) {
			uint32_t n = taps[level][i];
			struct past **at = n == 32 ? &small : &ring;
			filter_new(&a.filter[c][i], n, shift[level][i], tap, *at);
			tap += n;
			*at += n / 2;
			a.filters = i + 1;
		}
	idle = ring + 1;
}

/* What a header says beside what is in `a` and in `song` */
struct header {
	uint32_t level;     /* 1000 to 4000 */
	uint32_t rest;      /* so many bytes of the original file lie behind the sound */
	uint64_t zero, end; /* where the frames begin, and where they end */
};
#define HEAD 52 /* bytes of its first part */

static uint32_t two(const uint8_t *p) { return p[0] | (uint32_t)p[1] << 8; }

/* Behind a tag, and behind the zeros that some programs leave there. It is in song_in then; 0 = there is none */
static const uint8_t *find_header(void)
{
	uint32_t at, k;
	UINT br;
	tag_id3();
	at = (uint32_t)f_tell(&song_file);
	for (int i = 0; i < 8; i++, at += k) {
		if (f_lseek(&song_file, at) != FR_OK || f_read(&song_file, song_in, INBUF, &br) != FR_OK || br < HEAD)
			return 0;
		for (k = 0; k + HEAD <= br && memcmp(song_in + k, "MAC ", 4); k++)
			;
		if (k + HEAD <= br) {
			a.junk = at + k;
			return song_in + k;
		}
	}
	return 0;
}

/* From version 3.98 on it has a second part */
static int new_header(const uint8_t *h, struct header *is)
{
	uint8_t b[24];
	UINT br;
	is->zero = (uint64_t)a.junk + le32(h + 8);
	if (f_lseek(&song_file, is->zero) != FR_OK || f_read(&song_file, b, 24, &br) != FR_OK || br < 24)
		return 0;
	is->zero += le32(h + 12);
	a.table = (uint32_t)is->zero;
	a.places = le32(h + 16) / 4;
	is->zero += (uint64_t)le32(h + 16) + le32(h + 20);
	if (!le32(h + 28))
		is->end = is->zero + le32(h + 24);
	is->level = two(b);
	a.per = le32(b + 4);
	a.final = le32(b + 8);
	a.frames = le32(b + 12);
	a.bits = two(b + 16);
	song.channels = two(b + 18);
	song.hz = le32(b + 20);
	return 1;
}

static int old_header(const uint8_t *h, struct header *is)
{
	uint32_t flags = h[8], k = flags & 4 ? 36 : 32;
	is->level = two(h + 6);
	song.channels = two(h + 10);
	song.hz = le32(h + 12);
	is->rest = le32(h + 20);
	a.places = a.frames = le32(h + 24);
	a.final = le32(h + 28);
	a.per = a.version >= 3950 ? 294912 : 73728;
	a.bits = flags & 1 ? 8 : flags & 8 ? 24 : 16;
	if (flags & 16) {
		a.places = le32(h + k);
		k += 4;
	}
	is->zero = (uint64_t)a.junk + k + (flags & 32 ? 0 : le32(h + 16));
	a.table = (uint32_t)is->zero;
	is->zero += 4ull * a.places;
	return 1;
}

/* Does all of that go together? */
static int makes_sense(const struct header *is)
{
	return a.version >= 3930 && a.version <= 3990 && is->zero < song.end && is->level % 1000 == 0 && is->level >= 1000 && is->level <= 4000 &&
		song.channels >= 1 && song.channels <= 2 && (a.bits == 8 || a.bits == 16 || a.bits == 24) && audio_divider(song.hz) &&
		a.per && a.per <= 1 << 21 && a.final && a.final <= a.per && a.frames && (a.frames == 1 || a.per >= PIECE) &&
		a.frames <= 0xffffffff / a.per;
}

/* Is the processor fast enough for it? level: 0 to 3 */
static int fast_enough(uint32_t level)
{
	static const uint16_t cost[4] = { 170, 292, 360, 770 }; /* cycles for a channel's sample at each level */
	uint32_t k = cost[level] + (a.bits > 16 ? 58u : 0) + (a.version < 3990 ? 20 : 0) + (a.bits < 16 || song.channels == 1 || a.version < 3950 ? 70 : 0);
	/* 90 % of the processor at the highest speed it may take, with the equalizer, and with halving a high rate */
	if ((k + (song.hz > 64000 ? 98 : 75)) * song.channels > effort.most * 43200000u / song.hz)
		return 0;
	k *= song.channels;
	a.most = 62000000 / k; /* 0.65 s */
	a.blocks = 4000 / k;   /* 8 ms */
	return 1;
}

/* The sound ends where the header says so, else before the tags. 0 = there is none */
static int find_end(const struct header *is)
{
	uint32_t tagged = tags(song.end);
	if (is->end <= song.end)
		song.end = (uint32_t)is->end;
	else if (is->rest < tagged - a.zero)
		song.end = tagged - is->rest;
	if (song.end - a.zero < 4)
		return 0;
	a.end = song.end -= (song.end - a.zero) & 3; /* the bytes of a word come last one first: half of one is of no use */
	return 1;
}

static void crc_table(void)
{
	for (uint32_t i = 0; i < 256; i++) {
		uint32_t c = i;
		for (int j = 0; j < 8; j++)
			c = c >> 1 ^ (c & 1 ? 0xedb88320 : 0);
		m->crc[i] = c;
	}
}

static int ape_open(void)
{
	struct header is = { .end = ~0ull };
	const uint8_t *h;
	memset(&a, 0, sizeof(a));
	song.end = (uint32_t)f_size(&song_file);
	if (!(h = find_header()))
		return 0;
	a.version = two(h + 4);
	if (!(a.version >= 3980 ? new_header(h, &is) : old_header(h, &is)) || !makes_sense(&is) || !fast_enough(is.level / 1000 - 1))
		return 0;
	if (a.places > a.frames)
		a.places = a.frames;
	song.start = a.zero = (uint32_t)is.zero;
	if (!find_end(&is))
		return 0;
	filters(is.level / 1000 - 1);
	crc_table();
	a.ways = a.bits > 16 && a.version >= 3990 ? SAME : KNOWN;
	uint32_t total = (a.frames - 1) * a.per + a.final;
	song.exact = 1;
	player_total_secs = total / song.hz;
	song.kbps = (uint32_t)((uint64_t)(a.end - a.zero) * song.hz / total / 125);
	halve_open();
	return 1;
}

static int ape_spare(struct spare *s)
{
	s[0] = (struct spare){ (uint8_t *)idle, CODEC_MEM - (uint32_t)((uint8_t *)idle - (uint8_t *)codec_mem) };
	s[1] = (struct spare)BEHIND(ape_end, 2800);
	return 2;
}

const struct codec codec_ape = { 5300, ape_open, ape_whole, ape_frame, ape_find, 1, ape_more, ape_spare };
