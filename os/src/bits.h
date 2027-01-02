#ifndef A02_BITS_H
#define A02_BITS_H
/* Numbers of any length out of packed data, first bit first. Up to 7 bytes behind the last one used are read as well. */
#include <stdint.h>

/* the bits from `at` on, 25 of them or more, at the top of a word */
static inline uint32_t peek(const uint8_t *in, uint32_t at)
{
	uint32_t w;
	__builtin_memcpy(&w, in + (at >> 3), 4); /* one instruction, not a call */
	return __builtin_bswap32(w) << (at & 7);
}

static inline uint32_t take(const uint8_t *in, uint32_t *at, int n) /* 0 to 32 bits */
{
	uint32_t v = 0;
	if (n > 16) {
		v = peek(in, *at) >> 16 << (n - 16);
		*at += 16;
		n -= 16;
	}
	v |= peek(in, *at) >> 1 >> (31 - n);
	*at += (uint32_t)n;
	return v;
}

static inline int32_t extend(uint32_t v, int n) { return n ? (int32_t)(v << (32 - n)) >> (32 - n) : 0; }

static inline uint32_t be32(const uint8_t *p) { return (uint32_t)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3]; }
static inline uint32_t le16(const uint8_t *p) { return p[0] | (uint32_t)p[1] << 8; }
static inline uint32_t le32(const uint8_t *p) { return (uint32_t)p[3] << 24 | p[2] << 16 | p[1] << 8 | p[0]; }
#define TEXT4(a, b, c, d) ((uint32_t)(a) | (b) << 8 | (c) << 16 | (uint32_t)(d) << 24) /* as le32() reads it */

#endif
