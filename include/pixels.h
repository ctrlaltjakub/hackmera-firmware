#ifndef HACKMERA_PIXELS_H
#define HACKMERA_PIXELS_H
#include "camera.h"
#define RGB565(v) ( ((v)>>8 & 0xf800) | ((v)>>5 & 0x7e0) | ((v)>>3 & 31) )
enum {
    SUN=RGB565(0xf7c233), TANGERINE=RGB565(0xe66d19), BERRY=RGB565(0xbd0463),
    INK=RGB565(0x432547), VIOLET=RGB565(0x691d8c), BLUE=RGB565(0x4c89ee),
    MINT=RGB565(0x66ff9d), CREAM=RGB565(0xfff2c4), LILAC=RGB565(0x908cc7)
};
u8 glyph(unsigned ch,int y);
int text_width(const char *text);
void label(u16 *buf,int x,int y,const char *s,u16 color);
void center(u16 *buf,int x,int y,const char *s,u16 color);
void box(u16 *buf,int x,int y,int width,int height,u16 color);
void disk(u16 *buf,int x,int y,int r,u16 color);
#endif
