/* From the first line to Home. */
#include "shell.h"
#include "audio.h"
#include "chime.h"
#include "codec.h"
#include "lcd.h"
#include "load.h"
#include "nand.h"
#include "powermenu.h"
#include "sd.h"
#include "steps.h"
#include "trial.h"
#include "tapes.h"
#include "update.h"
#include "wires.h"

extern const uint16_t boot_colour[][BOOT_COLOURS]; /* style.c, AT_LIGHT */
static FIL boot_img;

/* Without its picture: a ring with the wave of a sound through it */
AT_START static void scene_boot(void)
{
	static const uint8_t wave[] START_TABLE = { 20, 11, 15, 7, 10, 5, 7, 4, 2, 3, 1, 1 }; /* so far up and down, from the middle to both sides */
	g_grad(T->bg, T->bg2);
	g_lit(HEART_X - 32, HEART_Y - 32, 64, 64, 32, T->accent, 1);
	g_rrect(HEART_X - 30, HEART_Y - 30, 60, 60, 30, T->bg);
	g_rect(HEART_X - 52, HEART_Y, 104, 1, T->accent);
	for (int i = 1 - (int)sizeof(wave); i < (int)sizeof(wave); i++) {
		int h = wave[__builtin_abs(i)];
		g_rect(HEART_X + 4 * i, HEART_Y - h, 1 + (h > 9), 2 * h + 1, h > 9 ? T->text : T->accent);
	}
	g_text(&f_bold, HEART_X - g_width(&f_bold, os_name) / 2, 132, os_name, T->text);
}

/* the listener's own lies over it, if there is one */
AT_START static void scene_boot_picture(void)
{
	(have_boot_art ? boot_strip : scene_boot)();
	if (boot_img.obj.fs)
		bmp_strip(&boot_img);
}

/* Where the last table of the storage's driver ends, variables of ours begin (.gap in link.ld), and start.s has cleared them. The boot program
 * has told the driver where its tables are: is one of them behind the place of the last one, 0x204400? For the driver each of them is 1 KB long,
 * also where only the first half says something: over that it makes its check sum, and that much is compared once it is written (nand.c). */
AT_START static int tables_beyond(void)
{
	int beyond = 0;
#ifndef SIM
	static const uint8_t at[] START_TABLE = { 0x21, 0x23, 0x66, 0x69, 0x6c, 0x6f }; /* the logs, one of them, three parts of the map, the image */
	const volatile uint32_t *said = &REG(0x203600);
	for (int i = sizeof(at) - 1; i >= 0; i--)
		beyond |= said[at[i]] - 0x204401 < 0xc00;
#endif
	return beyond;
}

/* After a cut in the middle of copying there is much to put in order, and the maker's picture would stand for seconds: so a line of light grows
 * in it. In the dark nobody waits, and neither does anybody for the first second */
AT_START static void storage_works(uint32_t done, uint32_t all)
{
	enum { LEFT = 24, TOP = 148, WIDE = LCD_W - 2 * LEFT, HIGH = 2, TIP = 10 };
	static uint8_t shown;
	uint16_t line[HIGH * WIDE];
	int to = (int)(WIDE * done / all);
	if (dark || clock_ms() < 1200 || (shown && to < shown) || !lcd_lit())
		return;
	if (!shown) {
		lcd_take();
		style_init();
	}
	shown = (uint8_t)(to + 1);
	for (int i = 0; i < HIGH * WIDE; i++) {
		int behind = to - i % WIDE;
		line[i] = behind < 0 ? g_mix(0, T->accent, 4) : g_mix(T->accent, 0xffff, behind < TIP ? 15 - 15 * behind / TIP : 0);
	}
	lcd_blit(LEFT, TOP, WIDE, HIGH, line);
}

/* On the first start after an installation the boot program has just renewed its second copy of the system, and left a table changed: the built-in
 * storage is usable only after another start. Once, and then not for that reason again. A lost table needs one, too, and with worn blocks among
 * those for the tables another one. Returns whether a trial has noted something where the light would hold its picture. */
AT_START_ONCE static int storage_begins(int repaired, int unseen)
{
	/* what it puts in order at the start it leaves half done if the power goes away, and the original system can't read that */
	nand_try(last_start() ? NAND_READS : trial_writes());
	int notes = trial_on;
	nand_progress = storage_works;
	nand_state = tables_beyond() ? 34 : nand_init(); /* what that says of a table that is out of place */
	nand_progress = 0;
	nand_try(NAND_READS);
	int lost = nand_state == NAND_LOST;
	if (nand_state >= NAND_CHANGED && !trial_on && (lost ? REC->fault[1] < NAND_STARTS : LAST->how != UPDATED && !repaired)) {
		REC->how = lost ? REPAIRED : UPDATED;
		REC->fault[1] |= unseen ? IN_THE_DARK : 0;
		power_restart();
	}
	if (nand_state && update_from()) { /* its programs are read through what refuses here. Those of the installed version are not */
		REC->fault[1] = NAND_STARTS; /* and that need not try the same again */
		power_into(REPAIRED);
	}
	return notes;
}

/* The maker's program shows the same picture: it stays until the light moves through it. Else it comes here, out of the dark. Returns how bright the
 * display is then; *until: when it is time for Home, which is as long as it took before there was the light */
AT_START static int display_begins(uint32_t *until)
{
	int lit = !dark && lcd_lit(), level = lit ? (int)(PWM_DUTY & 0xffff) : set.backlight;
	*until = clock_ms() + 2900;
	if (lit) {
		lcd_take();
	} else {
		backlight_on(0); /* the display is white while it starts */
		lcd_init();
	}
	speed_start();
	style_init();
	if (lit)
		return level;
	boot_more = !dark && player_light() ? boot_colour : 0; /* the storage has done its work for the start: there is room for the light */
	gfx_paint(have_boot_art ? boot_strip : scene_boot, 0, LCD_H);
	*until = clock_ms() + 2200;
	for (int b = 1; !dark && b <= level; b++) { /* fade in */
		backlight_on((uint8_t)b);
		delay(45);
	}
	return level;
}

AT_START_ONCE static void sound_begins(void)
{
	wires_free();
	chip_off_start(); /* the radio's: a restart leaves it on */
	guard_init(); /* speaker gate closed before the DAC/PA power-up */
	audio_init();
}

/* The steps are counted from here on, and the next alarm is worked out: the battery may have been empty, or somebody has set the clock */
AT_START_ONCE static void counting_begins(int rings)
{
	if (app_load(APP_STEPS))
		app->close();
	if ((dark && rings != ALARM_LATE) || trial_on) /* a trial counts every write */
		return;
	if (app_load(APP_ALARMS)) {
		app->close();
	} else if (rings == ALARM_LATE && (REG(CLOCK_BITS) & ALARM_AGAIN)) { /* nobody knows its days: so it rings today */
		lasting(CLOCK_BITS, (REG(CLOCK_BITS) & ~(15u << ALARM_DAY)) | (clock_days(REG(CLOCK_DATE)) & 15) << ALARM_DAY);
		rtc_keep();
		ticking.state |= ALARM_CAME;
	}
}

/* The picture of the start stands, or the light moves through it, while the sound of the start begins; until it is time for Home */
AT_START static void show_start(int installed, int notes, int level, uint32_t until)
{
	static const char theirs[] START_TABLE = "1:/Style/boot.bmp";
	int light = 0, own = 0;
	if (!dark) {
		own = style_picture(&boot_img, theirs);
		light = !notes && player_light();
		boot_more = light ? boot_colour : 0;
		if (light)
			hold_picture(scene_boot_picture);
		else
			gfx_paint(scene_boot_picture, 0, LCD_H);
		if (own)
			f_close(&boot_img);
	}
	picture_over(); /* The memory that it was in is free from here on: for the sound, and for what is AFTER_PICTURE (hw.h). */
	lang_start(); /* the texts of the menus: what Home shows comes later */
	if (!dark)
		chime_start(installed ? SND_INSTALLED : SND_START);
	if (light)
		light_score(installed, until, level, have_boot_art && !own);
	for (; !dark && !light && (int32_t)(clock_ms() - until) < 0; delay(1))
		chime_tick();
	if (!dark)
		backlight_on(set.backlight);
}

/* Without the first page of the own storage nothing could be found there any more, and it is written again and again: how many clusters are free stands in it. Between
 * that page and its tables such a disk has a hundred KB that nobody uses. So the next page holds a copy of the first, and where that cannot be read, the copy is read
 * instead (disk_twin()). How much is free it does not say: then that is counted. */
AT_START_ONCE static int is_first(const uint8_t *b)
{
	static const char kind[] START_TABLE = "FAT32";
	return b[510] == 0x55 && b[511] == 0xaa && !memcmp(b + 82, kind, sizeof(kind) - 1);
}

AT_START_ONCE static int is_empty(const uint32_t *page)
{
	uint32_t all = 0;
	for (int i = 0; i < NAND_PAGE * 128; i++)
		all |= page[i];
	return !all;
}

AT_START static void own_storage(void)
{
	const FATFS *fs = &store_fs[OWN];
	uint8_t *page = (uint8_t *)codec_mem, *copy = page + NAND_PAGE * 512; /* no song plays yet. But a trial may have its notes there, and counts what is saved */
	int ours = !trial_on && !nand_read(NAND_PAGE, 1, copy) && is_first(copy);
	disk_copy = (uint8_t)ours;
	store_mount(OWN);
	if (trial_on || (ours && (nand_read(0, 1, page) || !memcmp(page, copy, 64)))) /* the layout: what lies behind that, some systems change with every use */
		return;
	disk_copy = 0;
	int fits = fs->fs_type == FS_FAT32 && !fs->volbase && fs->fatbase * (fs->ssize / 512) > 2 * NAND_PAGE && can_write(OWN);
	if (!fits || (!ours && !nand_read(NAND_PAGE, NAND_PAGE, page) && !is_empty(codec_mem)) || nand_read(0, NAND_PAGE, page))
		return;
	memset(page + fs->ssize, 0, fs->ssize); /* what is free */
	disk_copy = !nand_write(NAND_PAGE, NAND_PAGE, page);
}

/* From the first line to Home */
AT_START void start(void)
{
	static const char this_one[] START_TABLE = OS_NAME " " VERSION;
	wdt_arm();
	clock_start();
	tele.effort = (uint32_t)(uintptr_t)&effort;
#ifndef SIM
	crash_init(tele.crash);
#endif
	power_init();
	int repaired = LAST->how == REPAIRED, unseen = repaired && LAST->fault[1] & IN_THE_DARK;
	int rings = alarm_start();
	dark = rings || unseen; /* then it starts without a word */
	if (repaired)
		REC->fault[1] = (LAST->fault[1] & 255) + 1;
	int notes = storage_begins(repaired, unseen);
	REC->soak = (uint32_t)(soak = trial_begin());
	load_begins();
	glyphs_start();
	lang_file();
	CMU_DEVCLKEN |= 1; /* the DMA block, for the display, the cards and the sound */
	RMU_CTL |= 1;
	cpu_speed(MHZ_96);
	if (BOOTED->given_up && !trial_on) { /* was it only misread? Then the player restarts, before there is anything to be seen or heard */
		look_for_update(PAGE_MISREAD);
		app_unload();
	}
	uint32_t until;
	int level = display_begins(&until);
	keys_init();
	nand_hurry = keys_down;
	sound_begins();
	own_storage();
	vol = set.vol;
	card_start();
	int asks = dark ? 0 : open_app; /* that comes when the startup sound is over */
	open_app = 0;
	counting_begins(rings);
	if (!asks && !dark && (ticking.state & ALARM_MISSED))
		asks = APP_RING + 1; /* that tells it */
	app_unload(); /* brings the wallpaper */
	if (play_name[0])
		home_sel = H_NOW; /* Play goes on where it stopped */
	apply_volume();
	wake_t = clock_ms();
	battery_look();
	offered = dark || (LAST->how != OFF && LAST->how != REPAIRED); /* the cable may be what has switched it on, or the reason was its storage */
	screen = S_HOME; /* what the light uncovers */
	sel = home_sel;
	int installed = LAST->how == UPDATED || LAST->how == NEW_VERSION;
	show_start(installed, notes, level, until);
	if (set.bt_auto)
		bt_await();
	if (asks) {
		open_app = asks;
		return;
	}
	go_home();
	if (unseen)
		lcd_sleep(1);
	if (rings == ALARM_LATE && !trial_on && !(ticking.state & ALARM_CAME)) /* and no other one is to ring now */
		power_sleep(1);
	if (installed)
		show_toast(this_one);
	if (!dark) { /* it may lie in a folder, and to look there takes a moment: now there is something to be seen */
		look_for_update(PAGE_LOOK);
		app_unload();
	}
}
