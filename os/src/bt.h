/* Bluetooth audio: control link to the on-board transmitter module (UART0, 115200 8N1).
 * The module runs the whole radio stack; its sound input is the player's own DAC output. */
#ifndef BT_H
#define BT_H
#include <stdint.h>

enum { BT_OFF, BT_STARTING, BT_IDLE, BT_SCANNING, BT_CONNECTING, BT_CONNECTED, BT_ERROR };
/* CONNECTED: a first connection; BACK: the one we were waiting for; FAILED: the asked one did not work;
 * LOST: dropped by itself, trying again; GIVEUP: no more tries; OFF: ended on request; MOVED: ended to
 * search or to use another device; VOLUME: changed on the headphones */
enum { BTE_NONE, BTE_CONNECTED, BTE_BACK, BTE_FAILED, BTE_LOST, BTE_GIVEUP, BTE_OFF, BTE_MOVED, BTE_VOLUME };
/* LOST: they went away by themselves; MOVED: to search, or for others; LAST: they were in use when the player was switched
 * off, or are not looked for any more: nothing waits for them, but whoever plays is asked where */
enum { BTA_NONE, BTA_LOST, BTA_MOVED, BTA_LAST };
#define BT_MAX 10
#define BT_TRIES 12 /* about ten minutes */

struct bt_dev { uint8_t addr[6], paired; char name[33]; };
extern struct bt_dev bt_devs[BT_MAX];
extern int bt_ndev, bt_state, bt_cur; /* bt_cur: device being used, -1 = none */
extern uint32_t bt_rev;               /* changes whenever something worth redrawing changed */
extern uint16_t bt_mark;              /* bt_sum() of the last device used, 0 = none; reconnects when switched on */
extern int bt_abs;                    /* 1 = the headphones have their own volume control */
extern int bt_vol;                    /* their volume, 0..127 */
extern int bt_away;                   /* BTA_*: headphones that are to come (back): until then nothing sounds unasked */
extern int bt_retry;                  /* reconnecting by itself: number of the try, 0 = not */
extern volatile uint32_t bt_stat[8];  /* link diagnostics, read over USB */

uint16_t bt_sum(const uint8_t *addr); /* 12 bits, not 0: enough to know it again among those paired */
uint16_t bt_short(uint32_t sum);      /* those of a longer one */
void bt_power(int on);
void bt_await(void);         /* switches it on and looks for the device used last, as for one that was lost */
void bt_poll(void);          /* call often; never blocks for more than ~1 ms */
void bt_scan(void);          /* ends a connection first: the module only searches when it is free */
void bt_connect(int i);      /* also switches over from another device */
void bt_disconnect(void);
void bt_reconnect(void);     /* a new round of tries for the headphones that went away */
void bt_stop(void);          /* stop waiting for them */
const char *bt_awaited(void); /* their name */
void bt_forget(int i);
void bt_set_volume(int v);   /* 0..127, only does something when bt_abs */
uint32_t bt_idle_ms(void);   /* time since bt_state last changed; 0 until the module has said whom it knows */
int bt_event(void);          /* BTE_*, each reported once, oldest first */
int bt_key(void);            /* KEY_* pressed on the headphones, or 0 */
void bt_raw(uint32_t w0, uint32_t w1); /* diagnostics: len|op|payload bytes */

/* serial port, or its stand-in in the simulator */
void bt_hw_on(void);
void bt_hw_off(void);
void bt_hw_tx(const uint8_t *p, int n);
int bt_hw_rx(void);          /* next byte or -1 */
void bt_note(int kind, int op); /* message log */
#endif
