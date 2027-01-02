/* What is always there of the clock: the time, a look whether something is to ring, and a timer and a stopwatch that go on
 * whatever is on the screen. All that is to be seen and heard of them is a program of its own (clockapp.c).
 *
 * The clock runs by itself, also while the player is off, and its alarm can switch the player on (power.c). It knows one time, that
 * of the next alarm. All of them are in a file of their own (alarms.h), so the settings (keep.c) know nothing of them. */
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

/* CLOCK_BITS, as Alarms lays them out (alarms.h). The time in the registers is that of the minute before the alarm. Two of its seconds and the last
 * bit here say how loud it is to be, in eight steps. */
#define ALARM_LAID  1  /* it does. Earlier versions had two bits each for the days, the sound and how loud it is, and never this one */
#define ALARM_KNOWN 2  /* a time was chosen here, and not in the original system. Whether the alarm is on says the same bit of CLOCK_CTL, which counts only then */
#define ALARM_DAY   2  /* from this one on four bits of the day on which that minute lies, as clock_days() counts: enough for the next two weeks */
#define ALARM_AGAIN 64 /* it is not for one day only */

/* What an earlier version has kept of its one alarm: the Clock's file has it, after so many bytes, and in the bit above CLOCK_BITS whether it is on */
#define CLOCK_FILE "/A02OS.CLK"
#define KEPT_ALARM 4
#define KEPT_BITS  6
#define KEPT_ON    0x200

/* The file of the alarms. Its first sector is a table (alarms.h), and behind that each song that was chosen has one. Whoever gives a song another name
 * or place changes it there as well (namejob.c) */
#define ALARM_FILE "/A02OS.ALM"
struct track { char dir[256], name[256]; };
_Static_assert(sizeof(struct track) == 512, "a sector each");

#define CLOCK_12H   1 /* set.clock (settings.h) */
#define CLOCK_HANDS 2
/* With Sunday, or Monday: the rest of clock_days() by 7. In English it goes with the clock, as outside America both are different. */
#define WEEK_BEGINS (SUNDAYS_IN >> set.language & 1 && (set.language || set.clock & CLOCK_12H) ? 6 : 0)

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
const char *clock_half(int minute);  /* "am", "pm", or "" with 24 hours. A time of the day never stands without it, but where the reason is said */
void clock_full(char *b, int minute); /* the two together: "19:05" or "7:05 pm" */

/* In how many minutes the next one rings, as the registers say it; -1 = none does */
static inline int alarm_wait(void)
{
	uint32_t bits = REG(CLOCK_BITS), days = ((bits >> ALARM_DAY) - clock_days(REG(CLOCK_DATE))) & 15;
	int now = clock_now(), wait = (int)days * 1440 + minute_of(REG(CLOCK_ALARM)) + 1 - now;
	return now < 0 || !(REG(CLOCK_CTL) & bits & ALARM_KNOWN) || days == 15 || wait < 0 ? -1 : wait;
}

/* The bell in the title line (ui_status()): from a day before one rings until it does. It changes only in clock_tick(), which draws that line then */
extern uint8_t alarm_near;          /* so wide it is, 0 = there is none */
int alarm_bell(void);               /* looks whether it has to be there. 1 = that is new */
extern int alarm_seen;              /* the minute of the last look. Whoever sets the clock sets this, too */
enum { RING_ALARM = 1, RING_TIMER = 2, RINGS = 3, NEW_MINUTE = 4, NOT_TODAY = 8, RING_SOON = 16 /* within this minute */ };
int alarm_look(void);               /* to be called often: what is to ring, and what else there is, as a sum of these */
int alarm_start(void);              /* the first look. The player goes off again if only an alarm of a day to come started it. 1 = it is to start in the dark.. */
#define ALARM_LATE 2                /* ..and so it is for one of a day that has been: the next one is worked out, and if it does not ring now, the player goes off again */
void alarm_arm(void);               /* an alarm that has come is answered, the next one may come. None but one that was set here */

/* While it rings every key goes to what rings (ringapp.c). This is what comes after it: */
extern uint8_t ringing;
extern uint8_t was_heard; /* 1 = what played before it could be heard. Else its headphones are gone, and it does not go on without them */
enum { THEN_APP = 31 /* a program, + 1 */, THEN_SOUND = 32 /* a song or the radio */, THEN_RECORD = 64, RINGING = 128 };
extern int playing;                /* a song is loaded */
void app_song(int on);             /* the last song plays beside a program, or whatever plays stops */

#endif
