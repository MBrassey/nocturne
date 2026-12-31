/* What is always there of the clock: the time, a look whether something is to ring, and a timer and a stopwatch that go on
 * whatever is on the screen. All that is to be seen and heard of them is a program of its own (clockapp.c).
 *
 * The clock runs by itself, also while the player is off, and its alarm can switch the player on (power.c). Everything about
 * the alarm is in the clock's own registers, so the settings (settings.c) know nothing of it. The Clock has it in a file as
 * well, for when an empty battery has made the clock forget it. */
#ifndef A02_ALARM_H
#define A02_ALARM_H
#include "hw.h"

/* The registers. They want lasting() and rtc_keep() (power.h). */
#define CLOCK_CTL   (RTC_BASE + 0x00) /* bit 0: the alarm's time has come, 1 clears it; 1: it may come; 4: the clock runs */
#define CLOCK_RUNS  0x20014u          /* 2 and 17: what it counts. Without them it stands still */
#define CLOCK_ALARM (RTC_BASE + 0x08) /* when the alarm comes next, as CLOCK_TIME */
#define CLOCK_TIME  (RTC_BASE + 0x0c) /* hours << 16 | minutes << 8 | seconds */
#define CLOCK_DATE  (RTC_BASE + 0x10)
#define CLOCK_BITS  (RTC_BASE + 0x14) /* eight that the clock has no use for: below */
#define CLOCK_DAY   (RTC_BASE + 0x18) /* the alarm's date; 0: every day */

/* The one place that knows how the date is laid out. The year has two digits; with four of them it is understood, too. */
#define DATE(year, month, day) ((uint32_t)(year) << 16 | (uint32_t)(month) << 8 | (uint32_t)(day))
#define DATE_YEAR(d)  (((d) >> 16 & 0xfff) % 100)
#define DATE_MONTH(d) ((d) >> 8 & 15)
#define DATE_DAY(d)   ((d) & 31)
#define FIRST_YEAR 26 /* a clock that says less was never set, or its battery was empty */

/* CLOCK_BITS: two for each of these. 0 is what they are before anybody chooses. */
#define ALARM_KNOWN 2 /* a time was chosen here. Whether the alarm is on says the same bit of CLOCK_CTL, which counts only then */
#define ALARM_DAYS  2 /* ONE_DAY to WEEKEND */
#define ALARM_SOUND 4
#define ALARM_LOUD  6
enum { ONE_DAY, EVERY_DAY, WEEKDAYS, WEEKEND };
#define ALARM(what) (REG(CLOCK_BITS) >> (what) & 3)

/* The Clock's file has them, too, after so many bytes, and in the bit above them whether the alarm is on */
#define CLOCK_FILE "/A02OS.CLK"
#define KEPT_BITS  6
#define KEPT_ON    0x200

/* A snooze moves the alarm on by steps of three minutes, and the seconds count them: so the time that was chosen is known
 * after any number of them, even if the player was off meanwhile. */
#define SNOOZE_STEP 3
#define SNOOZED(at) (int)(((at) & 63) * SNOOZE_STEP)

#define CLOCK_12H   1 /* set.clock (settings.h) */
#define CLOCK_HANDS 2
#define WEEK_BEGINS (set.clock & CLOCK_12H ? 6 : 0) /* with Sunday, or Monday: the rest of clock_days() by 7 */

/* By clock_ms() */
struct ticking {
	uint32_t timer;    /* rings then; while it is stopped: so much is left */
	uint32_t watch;    /* the stopwatch was started then; while it is stopped: so long it has run */
	uint32_t split;    /* what it showed when its last round ended, in hundredths of a second */
	uint16_t length;   /* of the timer, in seconds */
	uint8_t state;     /* the bits below */
	uint8_t laps;      /* rounds so far. How long each of them was is in a file (clockapp.c) */
};
/* RANG, MISSED: nobody has answered, and nobody knows it yet. BEDSIDE: a page is open that goes with the time. On USB power the screen
 * gets as dark as it can then, but does not go out. BY_ALARM: it has just switched the player on */
enum { TIMER_RUNS = 1, TIMER_STOPPED = 2, WATCH_RUNS = 4, TIMER_RANG = 8, ALARM_CAME = 16, ALARM_MISSED = 32, BEDSIDE = 64,
	BY_ALARM = 128 };
#define NOT_SEEN (TIMER_RUNS | WATCH_RUNS | TIMER_RANG | ALARM_MISSED | BEDSIDE) /* would be lost with a new start: that has to wait */
extern struct ticking ticking;

int clock_now(void);                /* the minute of the day, -1 = the clock is not set */
int minute_of(uint32_t t);          /* the same of such a register */
uint32_t clock_days(uint32_t date); /* a number that grows by one each day; its rest by 7 is 0 on Mondays */
void clock_str(char *b, int minute); /* "19:05" or "7:05"; 0 to 1439 */

extern int alarm_seen;              /* the minute of the last look. Whoever sets the clock sets this, too */
enum { RING_ALARM = 1, RING_TIMER = 2, RINGS = 3, NEW_MINUTE = 4, NOT_TODAY = 8 };
int alarm_look(void);               /* to be called often: what is to ring, and what else there is, as a sum of these */
int alarm_start(void);              /* the first look. The player goes off again if only an alarm that is not for today started it */
void alarm_arm(void);               /* an alarm that has come is answered, the next one may come. None but one that was set here */

/* While it rings (main.c) every key goes to the Clock. This is what comes after it: */
extern uint8_t ringing;
enum { THEN_APP = 15 /* a program, + 1 */, THEN_SOUND = 16 /* a song or the radio */, THEN_RECORD = 32, RINGING = 64 };
extern int playing;                /* a song is loaded */
void app_song(int on);             /* the last song plays beside a program, or whatever plays stops */

#endif
