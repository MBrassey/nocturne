/* The instrument of Pulse alone, for pulse_test.py: what the program plays is put together here by chance, and by plan.
 *   instrument random SEED N     N patterns of any numbers there can be, changed while they sound, cut off, struck: nothing may go wrong, and it is silent at last
 *   instrument corners           one shape of each number of corners at each tempo: at which samples its sound begins
 *   instrument wav FILE I SECONDS     the pattern I that is there from the start */
#include <stdio.h>
#include <stdlib.h>
#include "../os/src/synth.c"
#include "../os/src/patterns.h"

uint32_t codec_mem[CODEC_MEM / 4], codec_more[CODEC_MORE / 4];
uint8_t shared_buf[SHARED_BUF], more_buf[MORE_BUF + sizeof(song_wide)], song_in[INBUF + AFTER];
void wdt_feed(void) {}

static uint32_t tables_room[SYNTH_ROOM], dice = 1;
static int any(int n) { dice = dice * 1664525u + 1013904223u; return (int)((dice >> 16) * (uint32_t)n >> 16); }

static int16_t piece[1024];
static int loudest(int frames)
{
	int most = 0;
	synth_piece(piece, frames);
	for (int i = 0; i < 2 * frames; i++)
		most = abs(piece[i]) > most ? abs(piece[i]) : most;
	return most;
}

static struct shape by_chance(void)
{
	return (struct shape){ (uint8_t)any(MOST_CORNERS + 1), (uint8_t)any(VOICES), (uint8_t)any(TUNES), (uint8_t)any(HEIGHTS), (uint8_t)any(LOUDS + 1), (uint8_t)any(ECHOES) };
}

static int by_random(int rounds)
{
	struct pattern p = { 0 };
	int most = 0;
	for (int r = 0; r < rounds; r++) {
		if (!any(4) || !r) {
			for (int s = 0; s < SHAPES; s++)
				p.shape[s] = by_chance();
			p.mood = (uint8_t)any(MOODS);
			p.tempo = (uint8_t)any(TEMPOS_MOST + 1);
		} else {
			p.shape[any(SHAPES)] = by_chance();
		}
		if (!any(3))
			p.tempo = (uint8_t)any(TEMPOS_MOST + 1);
		synth_play(&p);
		if (!synth.runs || !any(6))
			synth_start();
		synth.open = (int16_t)(any(3) ? 0 : any(513) - 256);
		for (int i = any(200); i > 0; i--) {
			int is = loudest(512);
			most = is > most ? is : most;
			if (!any(40))
				synth_strike(any(SHAPES));
			if (!any(150))
				synth.runs ^= 1;
		}
	}
	synth.runs = 0;
	int n = 0;
	while (synth.quiet < 40 && n < 40 * SYNTH_HZ / 512)
		loudest(512), n++;
	printf("most %d of 32768, silent after %d ms, then %d\n", most, n * 512 * 10 / (SYNTH_HZ / 100), loudest(512));
	return 0;
}

static int at_corners(void)
{
	for (int tempo = 0; tempo <= TEMPOS_MOST; tempo += 5)
		for (int n = 1; n <= MOST_CORNERS; n++) {
			struct pattern p = { .shape[1] = { (uint8_t)n, V_HAT, 0, 1, 4, 0 }, .tempo = (uint8_t)tempo };
			if (240 * 1000 / TEMPO(tempo) / n < 250) /* one is not over yet when the next one begins */
				continue;
			synth_open(tables_room);
			synth_play(&p);
			synth_start();
			printf("%d %d:", TEMPO(tempo), n);
			int quiet = 1000, k = 0;
			for (int at = 0; k < 3 * n && at < 100 * SYNTH_HZ; at += 512) {
				synth_piece(piece, 512);
				for (int i = 0; i < 512; i++) {
					int is = piece[2 * i] | piece[2 * i + 1];
					if (is && quiet > 200)
						printf(" %d", at + i), k++;
					quiet = is ? 0 : quiet + 1;
				}
			}
			printf("\n");
		}
	return 0;
}

static int to_file(const char *name, int which, float secs)
{
	uint32_t bytes = (uint32_t)(secs * SYNTH_HZ) / 512 * 2048, h[] = { 0x46464952, bytes + 36, 0x45564157, 0x20746d66, 16, 2 << 16 | 1, SYNTH_HZ, SYNTH_HZ * 4, 16 << 16 | 4, 0x61746164, bytes };
	FILE *f = fopen(name, "wb");
	if (!f)
		return 1;
	synth_play(&patterns[which].is);
	synth_start();
	fwrite(h, 1, sizeof(h), f);
	for (; bytes; bytes -= 2048) {
		synth_piece(piece, 512);
		fwrite(piece, 1, 2048, f);
	}
	return fclose(f);
}

int main(int n, char **v)
{
	synth_open(tables_room);
	if (n > 3 && !strcmp(v[1], "random"))
		return dice = (uint32_t)atoi(v[2]) * 2654435769u | 1, by_random(atoi(v[3]));
	if (n > 4 && !strcmp(v[1], "wav"))
		return to_file(v[2], atoi(v[3]), (float)atof(v[4]));
	return at_corners();
}
