/* The few functions of the C library that are needed. */
#include <stddef.h>
#include <stdint.h>

/* The processor reads and writes words at any address. The compiler must not know these loops for what they are, or it calls
 * the function they are in: -fno-tree-loop-distribute-patterns in the Makefile. */
typedef uint32_t __attribute__((aligned(1), may_alias)) word;

void *memcpy(void *d, const void *s, size_t n)
{
	uint8_t *to = d;
	const uint8_t *from = s;
	for (; n >= 4; n -= 4, to += 4, from += 4)
		*(word *)to = *(const word *)from;
	while (n--)
		*to++ = *from++;
	return d;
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
