/* Registers of the ATJ2157, found out from what the original system does with them (see NOTICE.md). */
#ifndef HW_H
#define HW_H

#include <stdint.h>

#ifdef SIM
volatile uint32_t *sim_reg(uint32_t a);
#define REG(a) (*sim_reg(a))
#else
#define REG(a) (*(volatile uint32_t *)(a))
#endif

/* reset / clock management */
#define RMU_CTL         REG(0xc0000000) /* bit0 DMA?, bit13 LCD, bit25 PWM: 1 = out of reset */
#define COREPLL         REG(0xc0000110) /* [6:0] times 6 MHz, bit 7 on; DEVPLL (0xc0000114) is the same */
#define CORE_VOLTAGE    REG(0xc0010000) /* [4:0]: 0x0c is enough up to 144 MHz, 0x10 up to 192 */
#define CMU_BASE        0xc0001000
#define CMU_CTL         REG(CMU_BASE + 0x00)
#define CMU_DEVCLKEN    REG(CMU_BASE + 0x08) /* bit0, bit13 LCD, bit25 PWM */
#define STORAGE_CLOCK   REG(CMU_BASE + 0x10) /* of the built-in storage: [1:0] divided by 1, 2, 4 or 8, [9:8] source: 0 the crystal, 2 COREPLL */
#define CARD_CLOCK      REG(CMU_BASE + 0x14) /* of the microSD card: [3:0] divided by 1 to 16, bit 6: much slower, [9:8] source as above */
#define BY_CRYSTAL      0x10u /* 24 MHz, as the boot programs leave it */
#define CMU_LCDCLK      REG(CMU_BASE + 0x34) /* [3:0] div-1, [9:8] source: 0 the crystal */
#define CMU_PWMCLK      REG(CMU_BASE + 0x60)

/* The DMA's channels, as the original system has given them out. DMA_HEARD is what is recorded or comes from the radio. */
enum { DMA_DISPLAY = 1, DMA_SOUND, DMA_STORAGE, DMA_CARD, DMA_HEARD, DMA_BT_IN = 8, DMA_BT_OUT };
#define CHANNELS_DONE   REG(0xc0070000) /* bit n: channel n has moved everything, n + 16: half of it. A 1 written there clears it */
#define CHANNELS_CALL   REG(0xc0070004) /* the same bits: an interrupt for it */
#define DMA_WORD(n, what) REG(0xc0070100 + 0x100 * (n) + (what))
enum {
	CH_KIND = 0x00,  /* from what to what, and how: each user has the value of the original system. Bit 18: it begins anew by itself */
	CH_GO = 0x04,    /* bit 0: it runs */
	CH_FROM = 0x08,
	CH_FROM_2 = 0x0c,
	CH_TO = 0x10,
	CH_TO_2 = 0x14,
	CH_BYTES = 0x18,
	CH_LEFT = 0x1c   /* so many of them are still to come */
};
#define DMA_RUNS(n)     (DMA_WORD(n, CH_GO) & 1)

/* The sound, out (audio.c) and in (adc.c, radio_hw.c): both share the analog part */
#define SOUND_SUPPLY    REG(PMU_BASE + 0x18)
#define SOUND_RESET     REG(0xc0000004) /* 1 = out of reset: bit 0 in, 2 out */
#define SOUND_PLL       REG(0xc0000118)
#define SOUND_PLL_2     REG(0xc000011c)
#define SOUND_CLOCKS    REG(CMU_BASE + 0x0c) /* bit 0 in, 2 out */
#define RATE_IN         REG(CMU_BASE + 0x80) /* [3:0] which divisor, bit 4 half of that, 6 for 44.1 kHz and its parts */
#define RATE_OUT        REG(CMU_BASE + 0x88) /* the same, and bit 10 */

/* pads / GPIO */
#define PAD_CFG(pin)    REG(0xc01c0004 + 4 * (pin)) /* [4:0] function: 0 GPIO, 2 LCD, 0x10 PWM; 0x40 output, 0x80 input */
#define GPIO_OUT(pin)   REG(0xc01c0200 + 4 * ((pin) >> 5)) /* the level of an output */
#define GPIO_SET(pin)   REG(0xc01c0210 + 4 * ((pin) >> 5)) /* a 1 written here makes it high.. */
#define GPIO_CLEAR(pin) REG(0xc01c0220 + 4 * ((pin) >> 5)) /* ..and here low */
#define GPIO_IN(pin)    REG(0xc01c0230 + 4 * ((pin) >> 5))
#define GPIO_BIT(pin)   (1u << ((pin) & 31))

/* backlight PWM */
#define PWM_CTL         REG(0xc0190400)
#define PWM_PERIOD      REG(0xc0190414)
#define PWM_DUTY        REG(0xc0190418)

/* LCD controller (8080 8-bit bus) */
#define LCDC_CTL        REG(0xc01a0000)
#define LCDC_REG08      REG(0xc01a0008)
#define LCDC_REG0C      REG(0xc01a000c)
#define LCDC_REG10      REG(0xc01a0010)
#define LCDC_FIFO       REG(0xc01a0014)

/* RTC block (unlock key 0xa596 -> 0x5a69); watchdog = RTC+0x1c (GL5110 WD_CTL layout) */
#define RTC_BASE        0xc0030000
#define PMU_BASE        0xc0010000 /* power unit: supplies, switching off and waking (power.c), measuring (keys.c, ui.c) */
#define WD_CTL          REG(RTC_BASE + 0x1c) /* bit0 CLR (feed), bit4 WDEN */

/* Time (clock.c): cycles() are 96 per microsecond, however fast the processor runs. */
void clock_start(void);
uint32_t cycles(void), clock_ms(void);
/* The time `now` for a variable in which 0 means "not at all". Never a later one: what has passed since then would be huge */
static inline uint32_t not_0(uint32_t now) { return (now - 1) | 1; }
#define CYCLES_PER_MS 96000u
enum { MHZ_96 = 2, MHZ_144, MHZ_192 }; /* in steps of 48 */
int cpu_speed(int steps); /* returns what it is then */
uint32_t on_crystal(void); /* 24 MHz until.. */
void clock_back(uint32_t was); /* ..this gets what it returned. While USB is on neither does anything */
#define USB_IS_ON (RMU_CTL & 0x18000)

/* The processor's speed follows from what it has to do (speed.c). In cycles(): its waits since it looked last, which was at `from`; what
 * decoding took, and how long the sound plays that came of it. work: how long it has worked at 96, 144 and 192 MHz since the start, in
 * 4096 cycles() (tools/player.py load). Its speed now, and between which it may choose; how often in a row less would have done; what the
 * sound has needed since the last look. */
enum { RESTING, DECODING };
extern struct effort { uint32_t time[2], sound, from, work[3]; uint8_t speed, least, most, calm, need; } effort;
void stopwatch(int which); /* effort.time[which]: runs from one call to the next */
void speed_start(void), speed_look(void), speed_hurry(void);
int speed_for_usb(int in); /* 0: not yet */
int speed_too_low(void);   /* for the sound; speed_look() changes that */

/* Arm it, about 5 s without a feed: a freeze or crash restarts the player into its own system. */
static inline void wdt_arm(void) { WD_CTL = (WD_CTL & ~0x2eu) | 0x1b; }

/* Every wait loop calls it, at least every 20 ms: what must go on during any other work does so in here (feed.c). */
void wdt_feed(void);
extern void (*feed_also)(void); /* 0, or one more thing: the recorder takes what the microphone hears */

/* where things hang */
#define PIN_LCD_RST     21
#define PIN_LCD_RS      8
#define PIN_LCD_CE      43
#define PIN_LCD_RD      10
#define PIN_LCD_WR      11
#define PIN_BACKLIGHT   22
#define PIN_SPEAKER     23 /* its amplifier: high = on */
#define PIN_VOLDN       55 /* on boards that have these buttons */
#define PIN_VOLUP       56

#define LCD_W 128
#define LCD_H 160

/* Memory that is free once the system runs (link.ld); not cleared at startup. */
#ifdef SIM
#define LOWBSS
#define LOWBSS_AS(name) __attribute__((aligned(4)))
#define XTRA
#define EXTRA __attribute__((section("extra"))) /* apart, for what a program keeps there: it stays when that is closed (sim.c) */
#define AFTER_PICTURE __attribute__((section("after_picture")))
void picture_over(void);
#define LISTS __attribute__((section("lists")))
#define LISTS_END __attribute__((section("lists_end")))
#define BRIEF __attribute__((section("brief")))
#define AT_START
#define AT_START_ONCE
#define START_TABLE
#define AT_LIGHT
#define LIGHT_TABLE
#define AT_AGAIN
#define AGAIN_TABLE
#define AT_TRIAL
#define TRIAL_TABLE
#define AT_FIGURE __attribute__((section("at_figure"), noinline)) /* sim.c looks at each call whether it is there */
#define FIGURE_TABLE
#define FIGURE_VAR
#define AT_RIPPLE __attribute__((section("at_ripple"), noinline)) /* the same */
#define AT_RADIO __attribute__((section("at_radio"), noinline)) /* the same */
#define AT_RARE __attribute__((noinline))
#define WITH_RARE
#define RARE_TABLE
#define AT_LIST
#define AT_SETTINGS
#define SETTINGS_TABLE
#else
#define LOWBSS __attribute__((section(".lowbss"), aligned(4)))
#define LOWBSS_AS(name) __attribute__((section(".lowbss." name), aligned(4))) /* link.ld says where among them */
#define XTRA __attribute__((section(".xtra"), aligned(8))) /* neither; and no controller reaches it */
/* where the maker's USB loader was, cleared at startup */
#define EXTRA __attribute__((section(".extra")))
/* Under the startup picture: from the line picture_over() on, in start() (shell/startup.c). Nobody clears it, so it is for what is read from somewhere. */
#define AFTER_PICTURE __attribute__((section(".after_picture"), aligned(4)))
#define picture_over() ((void)0)
/* What Music has on show. A program has its variables there (app.h), so nobody else may look at it meanwhile. */
#define LISTS __attribute__((section(".lists")))
#define LISTS_END __attribute__((section(".lists.end"))) /* and there the covers: the last one may be needed while a program lies under Now playing.. */
#define BRIEF __attribute__((section(".brief")))       /* ..which has this in the same place: what it needs only as long as one of its functions runs */
/* Code that is only needed until Home is there: it lies where another decoder goes later (codec.h). */
#define AT_START __attribute__((section(".start"), noinline))
#define AT_START_ONCE __attribute__((section(".start"))) /* for one that only one of them calls: it may become part of that, which is shorter */
#define START_TABLE __attribute__((section(".start.table"))) /* and its constants */
/* Behind it, but only once player_start_code() has read both: not there while the player starts, so nothing at the start may call it */
#define AT_AGAIN __attribute__((section(".again"), noinline))
#define AGAIN_TABLE __attribute__((section(".again.table")))
/* What a trial does at its end (trial.h): a file of the firmware image, for the place of the programs. Only after trial_code() in powermenu.c, and with what player_start_code() reads */
#define AT_TRIAL __attribute__((section(".trial"), noinline))
#define TRIAL_TABLE __attribute__((section(".trial.table")))
/* What only the light needs that runs through the startup picture and goes out at the end: a file of the firmware image, for the same place. While the
 * player starts it comes over what the start has done with (__start_late in link.ld). Only after player_light() */
#define AT_LIGHT __attribute__((section(".light"), noinline))
#define LIGHT_TABLE __attribute__((section(".light.table")))
/* What draws the pictures between a short list of Settings and its sentence: a file of the firmware image, too, for the memory in which the storages
 * read ahead (disk_ahead). Only figures() in shell/choices.c knows whether it is there */
#define AT_FIGURE __attribute__((section(".figure"), noinline))
#define FIGURE_TABLE __attribute__((section(".figure.table")))
#define FIGURE_VAR __attribute__((section(".figure.var"))) /* and what it keeps no longer than that */
/* What takes a storage into use, and what makes or deletes files and folders: for the second half of that memory and more. Only between rare_code() and rare_over()
 * in diskio.c; WITH_RARE is for what only such functions call */
#define AT_RARE __attribute__((section(".rare"), noinline))
#define WITH_RARE __attribute__((section(".rare")))
#define RARE_TABLE __attribute__((section(".rare.table")))
/* What draws the rings of light when something is plugged in or out: for the second half of that memory, too. Only after ripple_code() in diskio.c, and it must
 * not call anything that could read a storage: that may bring something else to the same place */
#define AT_RIPPLE __attribute__((section(".ripple"), noinline))
/* What the shell only does while the radio is on: link.ld lays it beside the radio's own code, which is there then. Nothing that is called there may bring a decoder */
#define AT_RADIO __attribute__((noinline))
/* What reads a folder for the list on show, for the memory in which all pictures are made. Only folder_go() in library.c knows when it is there */
#define AT_LIST __attribute__((section(".folder")))
/* What reads and writes the settings, and reads the listener's own theme, for the same memory. Only after settings_code() in settings.c */
#define AT_SETTINGS __attribute__((section(".settings")))
#define SETTINGS_TABLE __attribute__((section(".settings.table")))
#endif
/* Constants that are always there, in a file whose code is not (link.ld) */
#define RESIDENT __attribute__((section(".more.resident")))

#endif
