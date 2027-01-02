/* The few functions of the C library that are needed. */
#include <stddef.h>
#include <stdint.h>

/* The processor reads and writes words at any address. The compiler must not know these loops for what they are, or it calls
 * the function they are in: -fno-tree-loop-distribute-patterns in the Makefile. */
typedef uint32_t __attribute__((aligned(1), may_alias)) word;

/* In assembler: eight words at a time if both addresses are multiples of four, which makes 360 cycles for a sector; one by one they are 830. Then words,
 * then bytes. */
__attribute__((naked, used)) void *memcpy(void *d __attribute__((unused)), const void *s __attribute__((unused)), size_t n __attribute__((unused)))
{
	__asm__ volatile(
		"orr	r3, r0, r1\n"
		"	mov	ip, r0\n" /* d is what it returns */
		"	lsls	r3, r3, #30\n"
		"	bne	2f\n"
		"	subs	r2, #32\n"
		"	blo	1f\n"
		"	push	{r4-r10}\n"
		"0:	ldmia	r1!, {r3-r10}\n"
		"	stmia	ip!, {r3-r10}\n"
		"	subs	r2, #32\n"
		"	bhs	0b\n"
		"	pop	{r4-r10}\n"
		"1:	adds	r2, #32\n"
		"2:	subs	r2, #4\n"
		"	blo	4f\n"
		"3:	ldr	r3, [r1], #4\n"
		"	str	r3, [ip], #4\n"
		"	subs	r2, #4\n"
		"	bhs	3b\n"
		"4:	adds	r2, #4\n"
		"	beq	6f\n"
		"5:	ldrb	r3, [r1], #1\n"
		"	strb	r3, [ip], #1\n"
		"	subs	r2, #1\n"
		"	bne	5b\n"
		"6:	bx	lr");
}

void *memmove(void *d, const void *s, size_t n)
{
	uint8_t *to = d;
	const uint8_t *from = s;
	if (to <= from)
		return memcpy(d, s, n);
	for (; n & 3; n--)
		to[n - 1] = from[n - 1];
	for (; n; n -= 4)
		*(word *)(to + n - 4) = *(const word *)(from + n - 4);
	return d;
}

void *memset(void *d, int c, size_t n)
{
	uint8_t *to = d;
	uint32_t w = (uint8_t)c * 0x01010101u;
	for (; n >= 4; n -= 4, to += 4)
		*(word *)to = w;
	while (n--)
		*to++ = (uint8_t)c;
	return d;
}

int memcmp(const void *a, const void *b, size_t n)
{
	const uint8_t *x = a, *y = b;
	for (; n; n--, x++, y++)
		if (*x != *y)
			return *x - *y;
	return 0;
}

size_t strlen(const char *s)
{
	size_t n = 0;
	while (s[n])
		n++;
	return n;
}

char *strchr(const char *s, int c)
{
	for (; *s; s++)
		if (*s == (char)c)
			return (char *)s;
	return c ? NULL : (char *)s;
}

char *strrchr(const char *s, int c)
{
	const char *last = NULL;
	for (; *s; s++)
		if (*s == (char)c)
			last = s;
	return (char *)last;
}

int strcmp(const char *a, const char *b)
{
	while (*a && *a == *b)
		a++, b++;
	return (unsigned char)*a - (unsigned char)*b;
}

char *strcpy(char *d, const char *s)
{
	char *r = d;
	while ((*d++ = *s++))
		;
	return r;
}

char *strncpy(char *d, const char *s, size_t n)
{
	size_t i = 0;
	for (; i < n && s[i]; i++)
		d[i] = s[i];
	for (; i < n; i++)
		d[i] = 0;
	return d;
}
