#ifndef A02_LCD_H
#define A02_LCD_H
#include "hw.h"
void delay(uint32_t units);
void lcd_init(void);
void lcd_blit(int x, int y, int w, int h, const uint16_t *p);
void lcd_sleep(int asleep); /* the panel, while the light is out; backlight_on() wakes it */
void backlight_on(uint8_t level);
void lcd_window(int x0, int y0, int x1, int y1);
extern uint8_t lcd_sends; /* the display has the data pins that the built-in storage needs as well: that may not be used now */
void lcd_lock(void);
void lcd_unlock(void);
uint32_t px(uint16_t c);
#endif
