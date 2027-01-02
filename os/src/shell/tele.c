/* What a computer can read over USB while the player runs (struct tele), and what it can ask for that way. */
#include "shell.h"
#include "audio.h"
#include "nand.h"
#include "sd.h"
#include "usbdev.h"

#ifdef SIM
#define RESULT
#else
#define RESULT __attribute__((section(".bss.result"), aligned(4)))
#endif
volatile struct tele tele RESULT;

void tele_update(void)
{
	tele.magic = 0x4e4f4354;
	tele.beat++;
	tele.ladder = REG(0xc0010064) & 0x3ff;
	tele.gpio1 = GPIO_IN(PIN_VOLDN);
	tele.pmukey = REG(0xc001002c);
	tele.screen = (uint32_t)(np_open || opening ? 100 : screen);
	tele.sel = (uint32_t)sel;
	tele.nent = (uint32_t)nent;
	tele.mount = (uint32_t)(stores | nand_state << 8 | nand_writable() << (16 + OWN) | !sd_locked << (16 + CARD)); /* from bit 16 on: can they be written? */
	tele.sectors = sd_sectors;
	tele.card = sd_id;
	tele.underruns = audio_underruns;
	tele.battery = battery_raw();
	tele.usb = (uint32_t)usb_powered() | (uint32_t)usb_wish << 8;
	tele.ms = clock_ms();
	tele.playing = (uint32_t)playing;
	tele.secs = player_secs;
	uint32_t c = tele.cmd;
	if (c) {
		tele.cmd = 0;
		if (c == 0xadf0)
			power_recovery();
		else if (c == 0x5706)
			power_into(ORIGINAL);
		else if (c == 0x50a0 || c == 0x50a1)
			REC->soak = (uint32_t)(soak = c & 1);
		else if (c <= KEY_VOLDN)
			key_inject = c;
	}
}
