/* One that never ends is stopped, and `then` can say so. The time is the processor's: the computer may be slow, or busy with other things. */
#include <dlfcn.h>
#include <signal.h>
#include <stdlib.h>
#include <sys/time.h>
#include <time.h>
static inline void limit(int seconds, void (*then)(int))
{
	signal(SIGPROF, then);
	setitimer(ITIMER_PROF, &(struct itimerval){ .it_value.tv_sec = seconds }, 0);
}

/* What the sanitizers find ends the program, but a test may not look at that. So both write it into a file that tools/test.sh looks for.
 * Each has a function for this, of the same name; the option log_path in the environment reaches only one of the two. */
__attribute__((constructor)) static void report_to(void)
{
	const char *file = getenv("FOUND");
	void *in[] = { dlopen(0, RTLD_LAZY), dlopen("libubsan.so.1", RTLD_LAZY | RTLD_NOLOAD) };
	for (int i = 0; file && i < 2; i++) {
		void (*set)(const char *) = (void (*)(const char *))dlsym(in[i], "__sanitizer_set_report_path");
		if (set)
			set(file);
	}
}

/* How much to do: some seconds, or with an x behind it so many files, which are the same on every computer */
static inline int go_on(const char *amount, unsigned long done)
{
	static time_t begun;
	char *x;
	unsigned long n = strtoul(amount, &x, 10);
	if (*x == 'x') return done < n;
	if (!begun) begun = time(0);
	return (unsigned long)(time(0) - begun) < n;
}
