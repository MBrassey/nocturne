/* What the Clock makes of every day from 2000 to 2099, for clock_test.py: the date and its number, which tells the weekday */
#include "../os/src/clockapp.c"
#include <stdio.h>

int main(void)
{
	for (int y = 0; y < 100; y++)
		for (int m = 1; m <= 12; m++)
			for (int d = 1; d <= days_in(m - 1, y); d++)
				printf("%d-%02d-%02d %u\n", 2000 + y, m, d, clock_days(DATE(y, m, d)));
	return 0;
}
