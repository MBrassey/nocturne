/* The volume: headphones with a control of their own get it, otherwise the converter. */
#include "shell.h"
#include "audio.h"

SHARED int vol, coarse, fade = 20;
const uint8_t limits[NLIMITS] = { VOLMAX, 25, 20, 15 };

/* Wherever a volume comes from, it gets no further than here with more than the listener's limit. */
void apply_volume(void)
{
	int most = limits[set.limit], own = bt_state == BT_CONNECTED && bt_abs;
	if (set.vol > most)
		set.vol = (uint8_t)most;
	if (own)
		most -= coarse;
	if (vol > most)
		vol = most;
	int dac = vol ? 0x40 + vol * (0xff - 0x40) / VOLMAX : 0;
	if (own) {
		dac = 0xbe;
		bt_set_volume(vol * 127 / VOLMAX);
	}
	audio_volume((uint32_t)(fade < 20 && dac ? 0x40 + (dac - 0x40) * fade / 20 : dac));
}

MORE void own_volume(void) { apply_volume(); }

void volume_as_set(void)
{
	if (bt_state != BT_CONNECTED)
		vol = set.vol;
	apply_volume();
}

/* that of headphones with their own */
int heard_volume(void) { return (bt_vol * VOLMAX + 63) / 127; }

void volume_step(int d)
{
	vol += d;
	vol = vol < 0 ? 0 : vol > VOLMAX ? VOLMAX : vol;
	if (bt_state != BT_CONNECTED)
		set.vol = vol;
	apply_volume();
	show_volume();
}

/* Headphones can be made louder on themselves as well, or come louder than the limit allows: then they are told to go down. */
MORE void bt_limit(void)
{
	static uint32_t t;
	static int again, last;
	uint32_t now = clock_ms();
	if (bt_state != BT_CONNECTED || !bt_abs)
		coarse = again = 0;
	else if (heard_volume() > limits[set.limit]) {
		if (now - t < 700) {
			again |= now - t < 300; /* nobody has pressed anything so soon: they have taken the next step above */
			return;
		}
		if (again && coarse == 5 && bt_vol == last) /* they do not listen */
			return;
		coarse += again && coarse < 5;
		again = 0;
		t = now;
		last = bt_vol;
		apply_volume();
		show_volume();
	}
}

/* This board has volume buttons (their pins rest high): M is free for the song's options. */
int have_vol(void) { return keys_have_vol || (GPIO_IN(PIN_VOLDN) >> (PIN_VOLDN & 31) & 3) == 3; }
